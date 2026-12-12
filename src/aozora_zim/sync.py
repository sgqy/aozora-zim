"""Incremental, cross-checked mirroring of the files the ZIM needs.

Signals that must agree with each other (see docs/incremental.md):

index level
  - 旧館 top page count  <->  旧館 CSV work count
  - 新館 top page count  <->  新館 CSV work count  <->  旧館 CSV work count
  - 旧館 whatsnew newest entries  <->  presence and 公開日 in the CSV
file level
  - CSV file date / revision count  <->  HTTP validators (ETag, Last-Modified)
  - HTTP validators  <->  SHA-256 of the body
  - CSV file date  <->  dates in the file's own colophon (作成 / 修正)
  - person page work list  <->  CSV works of that person
  - card page download table  <->  CSV file name and date

A file is downloaded only when the index says it is new or changed, when it is
missing locally, or when it is picked for rolling revalidation. Every
disagreement is recorded as an event instead of being silently resolved.

A file a snapshot left out (``withheld``, see snapshot.py) is not missing: its
validators are still sent, so the server answers 304 and nothing travels.

Text zips travel by HTTP Range: only the .txt member is transferred, and the
mirror keeps a zip that holds that member alone (see ziprange.py).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import re
import sys
import time
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import aozoratext, ziprange
from .catalog import (
    Catalog,
    FileRef,
    TopInfo,
    WhatsNew,
    colophon_dates,
    colophon_lag,
    parse_card_page,
    parse_catalog,
    parse_person_page,
    parse_top,
    parse_whatsnew,
    read_csv_zip,
)
from .config import CSV_PATH, OLD_BASE, PERSON_PATH, RENEWAL_BASE, WHATSNEW_PATH, user_agent
from .convert import decode
from .fetcher import FetchError, PoliteClient, ServerTrouble
from .mirror import Mirror
from .state import State, now

log = logging.getLogger(__name__)

CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+)")


def content_range(value: str | None) -> tuple[int, int, int] | None:
    """(first byte, last byte, total size) from a Content-Range header."""
    m = CONTENT_RANGE.match(value or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


@dataclass
class SyncOptions:
    work_dir: Path
    min_interval: float = 1.0
    contact: str | None = None
    persons: bool = True
    cards: bool = False
    renewal: bool = True
    revalidate: float = 0.0
    only_persons: set[int] | None = None
    limit: int | None = None
    dry_run: bool = False
    max_minutes: float | None = None  # stop starting new downloads after this; the next run goes on


@dataclass
class Task:
    url: str
    kind: str  # xhtml | textzip | person | card
    priority: int
    reasons: list[str]
    work_id: int | None = None
    person_id: int | None = None
    ref: FileRef | None = None


@dataclass
class IndexView:
    base: str
    top: TopInfo | None = None
    catalog: Catalog | None = None
    csv_info: dict[str, Any] = field(default_factory=dict)
    whatsnew: list[WhatsNew] = field(default_factory=list)


def load_mirrored_catalog(mirror: Mirror, renewal: bool = True) -> tuple[Catalog, dict[str, Any]]:
    """The merged catalog from the CSVs already in the mirror (used by build)."""
    old_zip = mirror.read(OLD_BASE + CSV_PATH)
    if old_zip is None:
        raise FileNotFoundError("no index in the mirror yet: run `aozora-zim sync` first")
    primary = parse_catalog(read_csv_zip(old_zip))
    secondary = None
    if renewal:
        new_zip = mirror.read(RENEWAL_BASE + CSV_PATH)
        if new_zip is not None:
            secondary = parse_catalog(read_csv_zip(new_zip))
    return merge_catalogs(primary, secondary)


def merge_catalogs(primary: Catalog, secondary: Catalog | None) -> tuple[Catalog, dict[str, Any]]:
    """旧館 wins where both list a work; works only the 新館 lists are added from it."""
    if secondary is None:
        return primary, {}
    only_primary = sorted(primary.works.keys() - secondary.works.keys())
    only_secondary = sorted(secondary.works.keys() - primary.works.keys())
    file_mismatch, revision_mismatch = [], []
    for wid in sorted(primary.works.keys() & secondary.works.keys()):
        a, b = primary.works[wid], secondary.works[wid]
        if (a.html.basename, a.text.basename) != (b.html.basename, b.text.basename):
            file_mismatch.append(wid)
        elif a.html.revision != b.html.revision:
            revision_mismatch.append(wid)
    merged = Catalog(works=dict(primary.works), persons=dict(primary.persons))
    for wid in only_secondary:
        w = secondary.works[wid]
        merged.works[wid] = w
        for c in w.credits:
            merged.persons.setdefault(c.person_id, secondary.persons[c.person_id])
    info = {
        "only_primary": only_primary,
        "only_secondary": only_secondary,
        "file_mismatch": file_mismatch,
        "revision_mismatch": revision_mismatch,
    }
    return merged, info


class Syncer:
    def __init__(self, opts: SyncOptions) -> None:
        self.opts = opts
        self.state = State(opts.work_dir / "state.sqlite")
        self.mirror = Mirror(opts.work_dir / "mirror")
        self.client = PoliteClient(user_agent(opts.contact), min_interval=opts.min_interval)
        self.run_id = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
        self.events: Counter[str] = Counter()
        self.checks: list[tuple[str, Any]] = []

    # -- helpers --------------------------------------------------------------
    def event(self, level: str, code: str, **kw: Any) -> None:
        self.events[code] += 1
        self.state.event(self.run_id, level, code, **kw)
        if level != "info":
            print(f"  [{level}] {code} {kw.get('work_id') or ''} {kw.get('detail') or ''}"[:300], file=sys.stderr)

    def _known(self, prev: Any, have: bool) -> bool:
        """Whether the validators of ``prev`` may be sent: the body is here, or a snapshot withheld it."""
        return bool(prev and (have or prev["withheld"]))

    def _rel(self, url: str) -> str:
        return self.mirror.path_for(url).relative_to(self.mirror.root).as_posix()

    def get(self, url: str, kind: str, **fields: Any) -> tuple[int, bytes | None, bool, Any]:
        """Conditional GET. Returns (status, body or mirrored body, content changed, previous row)."""
        prev = self.state.resource(url)
        have = self.mirror.exists(url)
        known = self._known(prev, have)
        fetched = self.client.fetch(
            url,
            etag=prev["etag"] if known else None,
            last_modified=prev["last_modified"] if known else None,
        )
        stamp = now()
        if fetched.status == 304 and known:
            self.state.upsert_resource(url, kind=kind, status=304, validated_at=stamp, **fields)
            return 304, self.mirror.read(url), False, prev
        if fetched.status == 200:
            sha = hashlib.sha256(fetched.content).hexdigest()
            changed = not (prev and prev["sha256"] == sha)
            if changed or not have:
                self.mirror.write(url, fetched.content)
            self.state.upsert_resource(
                url,
                kind=kind,
                local_path=self._rel(url),
                etag=fetched.etag,
                last_modified=fetched.last_modified,
                sha256=sha,
                size=len(fetched.content),
                status=200,
                fetched_at=stamp,
                validated_at=stamp,
                withheld=0,
                **fields,
            )
            return 200, fetched.content, changed, prev
        self.state.upsert_resource(url, kind=kind, status=fetched.status, **fields)
        return fetched.status, self.mirror.read(url), False, prev

    def get_textzip(self, url: str, **fields: Any) -> tuple[int, bytes | None, bool, Any]:
        """Like get() for a text zip, but only the text member travels.

        The first request is conditional and asks for the last 64 KiB. A small zip
        arrives whole. For a larger one that tail holds the central directory, and
        one more request, with If-Range, brings just the text member. The mirror
        gets a zip with that member alone; sha256 is the hash of the text itself,
        and size is the size of the file on the server.
        """
        prev = self.state.resource(url)
        have = self.mirror.exists(url)
        known = self._known(prev, have)
        identity = {"Accept-Encoding": "identity"}
        first = self.client.fetch(
            url,
            etag=prev["etag"] if known else None,
            last_modified=prev["last_modified"] if known else None,
            extra_headers={**identity, "Range": f"bytes=-{ziprange.TAIL}"},
        )
        stamp = now()
        if first.status == 304 and known:
            self.state.upsert_resource(url, kind="textzip", status=304, validated_at=stamp, **fields)
            return 304, self.mirror.read(url), False, prev
        if first.status not in (200, 206):
            self.state.upsert_resource(url, kind="textzip", status=first.status, **fields)
            return first.status, self.mirror.read(url), False, prev

        source = first
        span = content_range(first.content_range) if first.status == 206 else None
        validator = first.etag or first.last_modified

        def fetch_range(a: int, b: int) -> bytes:
            headers = {**identity, "Range": f"bytes={a}-{b}"}
            if validator:
                headers["If-Range"] = validator
            res = self.client.fetch(url, extra_headers=headers)
            got = content_range(res.content_range) if res.status == 206 else None
            if got and got[0] == a:
                return res.content
            if res.status == 200:
                raise ziprange.Changed(res)
            raise FetchError(f"{url}: range {a}-{b} answered with HTTP {res.status}")

        try:
            if span is None or (span[0] == 0 and span[1] + 1 == span[2]):
                name, text = ziprange.member_from_bytes(first.content)
                size = span[2] if span else len(first.content)
            else:
                try:
                    name, text, _ = ziprange.read_member(fetch_range, span[2], span[0], first.content)
                    size = span[2]
                except ziprange.Changed as exc:
                    source = exc.response
                    name, text = ziprange.member_from_bytes(source.content)
                    size = len(source.content)
        except (zipfile.BadZipFile, zlib.error, OSError, EOFError) as exc:
            raise FetchError(f"{url}: no readable text in the zip ({exc})") from exc

        sha = hashlib.sha256(text).hexdigest()
        changed = not (prev and prev["sha256"] == sha)
        slim = ziprange.text_only_zip(name, text)
        if changed or not have:
            self.mirror.write(url, slim)
        self.state.upsert_resource(
            url,
            kind="textzip",
            local_path=self._rel(url),
            etag=source.etag,
            last_modified=source.last_modified,
            sha256=sha,
            size=size,
            status=200,
            fetched_at=stamp,
            validated_at=stamp,
            withheld=0,
            **fields,
        )
        return 200, slim, changed, prev

    def compact_textzips(self) -> dict[str, int]:
        """Keep only the text member of text zips that an older run mirrored whole."""
        files = saved = 0
        for r in self.state.resources("textzip"):
            raw = self.mirror.read(r["url"])
            if raw is None:
                continue
            try:
                name, text = ziprange.member_from_bytes(raw)
            except (zipfile.BadZipFile, zlib.error, EOFError):
                continue
            slim = ziprange.text_only_zip(name, text)
            if slim != raw:
                self.mirror.write(r["url"], slim)
                files += 1
                saved += len(raw) - len(slim)
            sha = hashlib.sha256(text).hexdigest()
            if r["sha256"] != sha:
                self.state.upsert_resource(r["url"], kind="textzip", sha256=sha)
        self.state.commit()
        return {"files": files, "bytes_saved": saved}

    # -- index ------------------------------------------------------------------
    def read_index(self, base: str, whatsnew: bool) -> IndexView:
        view = IndexView(base=base)
        status, body, _, _ = self.get(base, "index")
        if body:
            view.top = parse_top(body.decode("utf-8", "replace"))
        status, body, changed, prev = self.get(base + CSV_PATH, "index")
        if body:
            view.catalog = parse_catalog(read_csv_zip(body))
            row = self.state.resource(base + CSV_PATH)
            view.csv_info = {
                "status": status,
                "changed": changed,
                "last_modified": row["last_modified"] if row else None,
                "sha256": row["sha256"] if row else None,
            }
        if whatsnew:
            status, body, _, _ = self.get(base + WHATSNEW_PATH, "index")
            if body:
                view.whatsnew = parse_whatsnew(body.decode("utf-8", "replace"))
        return view

    def cross_check(self, old: IndexView, new: IndexView | None, info: dict[str, Any]) -> None:
        def check(label: str, value: Any, ok: bool, code: str, detail: Any = None) -> None:
            self.checks.append((label, value if ok else f"{value}  ← 不一致"))
            if not ok:
                self.event("warn", code, detail=detail if detail is not None else value)

        oc = old.catalog
        if oc is None:
            raise RuntimeError("读不到旧馆的 CSV 索引")
        self.checks.append(("旧館 CSV の Last-Modified", old.csv_info.get("last_modified")))
        self.checks.append(("旧館 CSV の内容", "前回から変更あり" if old.csv_info.get("changed") else "前回と同じ"))
        if old.top and old.top.total is not None:
            check("旧館トップの収録作品数 / 旧館 CSV の作品数", f"{old.top.total} / {len(oc.works)}",
                  old.top.total == len(oc.works), "count_mismatch_old")
            pd_count = sum(1 for w in oc.works.values() if not w.copyrighted)
            check("うち著作権なし（トップ / CSV）", f"{old.top.public_domain} / {pd_count}",
                  old.top.public_domain == pd_count, "pd_count_mismatch_old")
        csv_latest = oc.snapshot_date()
        if old.whatsnew:
            head = old.whatsnew[0]
            check("新着情報の最新 / CSV の最新公開日", f"{head.date} / {csv_latest}",
                  head.date <= csv_latest, "whatsnew_ahead_of_csv")
            missing = [e for e in old.whatsnew if e.work_id not in oc.works]
            check("新着情報にあって CSV にない作品", len(missing), not missing, "whatsnew_not_in_csv",
                  [(e.date, e.work_id, e.title) for e in missing])
            wrong_date = [e for e in old.whatsnew if e.work_id in oc.works and oc.works[e.work_id].published != e.date]
            check("新着情報と CSV の公開日の食い違い", len(wrong_date), not wrong_date, "whatsnew_date_mismatch",
                  [(e.work_id, e.date, oc.works[e.work_id].published) for e in wrong_date])
        if new is not None and new.catalog is not None:
            nc = new.catalog
            if new.top and new.top.total is not None:
                check("新館トップの収録作品数 / 新館 CSV の作品数", f"{new.top.total} / {len(nc.works)}",
                      new.top.total == len(nc.works), "count_mismatch_renewal")
            check("旧館 CSV / 新館 CSV の作品数", f"{len(oc.works)} / {len(nc.works)}",
                  len(oc.works) == len(nc.works), "count_mismatch_sites")
            check("旧館だけにある作品", len(info["only_primary"]), not info["only_primary"], "only_in_old",
                  info["only_primary"][:200])
            check("新館だけにある作品（新館から取得）", len(info["only_secondary"]), not info["only_secondary"],
                  "only_in_renewal", info["only_secondary"][:200])
            check("両館でファイル名が異なる作品", len(info["file_mismatch"]), not info["file_mismatch"],
                  "file_mismatch_sites", info["file_mismatch"][:200])
            self.checks.append(("両館で修正回数だけが異なる作品", len(info["revision_mismatch"])))
            self.checks.append(("新館 CSV の最新公開日", nc.snapshot_date()))

    # -- plan ---------------------------------------------------------------------
    def selected_works(self, catalog: Catalog) -> list[int]:
        ids = sorted(catalog.works)
        if self.opts.only_persons:
            ids = [w for w in ids if any(c.person_id in self.opts.only_persons for c in catalog.works[w].credits)]
        return ids

    def plan(self, catalog: Catalog, changed_works: set[int]) -> list[Task]:
        tasks: list[Task] = []
        planned: set[str] = set()
        work_ids = self.selected_works(catalog)
        for wid in work_ids:
            w = catalog.works[wid]
            main = w.main_file()
            if main:
                kind, ref = main
                res = self.state.resource(ref.url)
                reasons = []
                if res is None or res["sha256"] is None:
                    reasons.append("missing")
                elif not self.mirror.exists(ref.url) and not (res["withheld"] and w.copyrighted):
                    reasons.append("missing")  # gone, or withheld while copyrighted and now free
                elif (res["csv_date"], res["csv_revision"]) != (ref.date, ref.revision):
                    reasons.append("index_changed")
                if reasons:
                    tasks.append(Task(ref.url, kind, 0, reasons, work_id=wid, ref=ref))
                    planned.add(ref.url)
            if self.opts.cards and w.card_url:
                res = self.state.resource(w.card_url)
                if res is None or not self.mirror.exists(w.card_url):
                    tasks.append(Task(w.card_url, "card", 2, ["missing"], work_id=wid))
                elif res["csv_date"] != w.updated:
                    tasks.append(Task(w.card_url, "card", 2, ["index_changed"], work_id=wid))
        if self.opts.persons:
            pids = sorted({c.person_id for wid in work_ids for c in catalog.works[wid].credits})
            touched = {c.person_id for wid in changed_works for c in catalog.works[wid].credits} if changed_works else set()
            for pid in pids:
                url = OLD_BASE + PERSON_PATH.format(pid=pid)
                if not self.mirror.exists(url):
                    tasks.append(Task(url, "person", 1, ["missing"], person_id=pid))
                elif pid in touched:
                    tasks.append(Task(url, "person", 1, ["works_changed"], person_id=pid))
        if self.opts.revalidate > 0:
            known = [
                r for r in self.state.resources()
                if r["kind"] in ("xhtml", "textzip") and r["url"] not in planned and r["sha256"]
            ]
            if self.opts.only_persons:
                wanted = set(work_ids)
                known = [r for r in known if r["work_id"] in wanted]
            known.sort(key=lambda r: r["validated_at"] or "")
            count = math.ceil(len(known) * self.opts.revalidate)
            by_url = {}
            for wid in work_ids:
                main = catalog.works[wid].main_file()
                if main:
                    by_url[main[1].url] = (wid, main)
            for r in known[:count]:
                if r["url"] in by_url:
                    wid, (kind, ref) = by_url[r["url"]]
                    tasks.append(Task(r["url"], kind, 3, ["revalidate"], work_id=wid, ref=ref))
        tasks.sort(key=lambda t: (t.priority, t.work_id or 0, t.person_id or 0))
        if self.opts.limit is not None:
            tasks = tasks[: self.opts.limit]
        return tasks

    # -- execute ------------------------------------------------------------------
    def run_task(self, t: Task, catalog: Catalog) -> None:
        if t.kind in ("xhtml", "textzip"):
            assert t.ref is not None
            fields = {"work_id": t.work_id}
            if t.kind == "textzip":
                status, body, changed, prev = self.get_textzip(t.url, **fields)
            else:
                status, body, changed, prev = self.get(t.url, t.kind, **fields)
            had = bool(prev and prev["sha256"])
            if status == 200:
                if had and changed:
                    if "index_changed" in t.reasons:
                        self.event("info", "updated", work_id=t.work_id, url=t.url)
                    else:
                        self.event("warn", "silent_update", work_id=t.work_id, url=t.url,
                                   detail="内容が変わったが CSV の日付・修正回数は同じ")
                elif had and not changed:
                    level = "warn" if "index_changed" in t.reasons else "info"
                    self.event(level, "same_content", work_id=t.work_id, url=t.url,
                               detail={"reasons": t.reasons, "csv": [t.ref.date, t.ref.revision]})
                dates = self._colophon(t.kind, body)
                newest = max(dates) if dates else None
                lag = colophon_lag(t.ref.date, dates)
                if lag is not None:
                    self.event("info", "colophon_date_mismatch", work_id=t.work_id, url=t.url,
                               detail={"csv": t.ref.date, "colophon": newest, "days": lag})
                self.state.upsert_resource(t.url, kind=t.kind, csv_date=t.ref.date, csv_revision=t.ref.revision,
                                           colophon_date=newest)
            elif status == 304:
                if "index_changed" in t.reasons:
                    self.event("warn", "index_changed_not_modified", work_id=t.work_id, url=t.url,
                               detail={"csv": [t.ref.date, t.ref.revision]})
                self.state.upsert_resource(t.url, kind=t.kind, csv_date=t.ref.date, csv_revision=t.ref.revision)
            else:
                self.event("warn", "fetch_failed", work_id=t.work_id, url=t.url, detail=f"HTTP {status}")
        elif t.kind == "person":
            status, body, _, _ = self.get(t.url, "person")
            if status in (200, 304) and body:
                listed = set(parse_person_page(body.decode("utf-8", "replace"))["published_work_ids"])
                ours = {wid for wid, w in catalog.works.items() if any(c.person_id == t.person_id for c in w.credits)}
                if listed and listed != ours:
                    self.event("info", "person_page_mismatch", url=t.url,
                               detail={"person": t.person_id, "only_page": sorted(listed - ours)[:50],
                                       "only_csv": sorted(ours - listed)[:50]})
            elif status not in (200, 304):
                self.event("warn", "fetch_failed", url=t.url, detail=f"HTTP {status}")
        elif t.kind == "card":
            w = catalog.works[t.work_id]
            status, body, _, _ = self.get(t.url, "card", work_id=t.work_id, csv_date=w.updated)
            if status in (200, 304) and body:
                files = parse_card_page(body.decode("utf-8", "replace"))["files"]
                main = w.main_file()
                if main and files:
                    names = {f["href"].rsplit("/", 1)[-1]: f for f in files}
                    hit = names.get(main[1].basename)
                    if hit is None:
                        self.event("warn", "card_file_mismatch", work_id=t.work_id, url=t.url,
                                   detail={"csv": main[1].basename, "card": sorted(names)})
                    elif main[1].date and hit["last"] != main[1].date:
                        self.event("info", "card_date_mismatch", work_id=t.work_id, url=t.url,
                                   detail={"csv": main[1].date, "card": hit["last"]})
            elif status not in (200, 304):
                self.event("warn", "fetch_failed", work_id=t.work_id, url=t.url, detail=f"HTTP {status}")

    @staticmethod
    def _colophon(kind: str, body: bytes | None) -> list[str]:
        if not body:
            return []
        try:
            if kind == "textzip":
                text, _, _ = decode(aozoratext.read_text_zip(body))
            else:
                text, _, _ = decode(body)
        except Exception:  # a broken zip is reported by the build, not here
            return []
        return colophon_dates(text)

    # -- main -----------------------------------------------------------------------
    def run(self) -> dict[str, Any]:
        st = self.state
        st.start_run(self.run_id)
        summary: dict[str, Any] = {"run_id": self.run_id}
        started = time.monotonic()
        try:
            compacted = {"files": 0} if self.opts.dry_run else self.compact_textzips()
            if compacted["files"]:
                summary["compacted"] = compacted
                print(f"镜像中 {compacted['files']} 个文本 zip 只保留了文本，"
                      f"腾出 {compacted['bytes_saved'] / 1e6:.1f} MB", file=sys.stderr)
            print(f"User-Agent: {self.client.user_agent}", file=sys.stderr)
            robots = self.client.robots(OLD_BASE)
            if not robots.can_fetch(self.client.user_agent, OLD_BASE + CSV_PATH):
                raise SystemExit("robots.txt 不允许抓取，已中止")
            delay = robots.crawl_delay(self.client.user_agent)
            if delay:
                self.client.min_interval = max(self.client.min_interval, float(delay))

            print("正在核对索引（旧馆）……", file=sys.stderr)
            old = self.read_index(OLD_BASE, whatsnew=True)
            new = None
            if self.opts.renewal:
                print("正在核对索引（新馆）……", file=sys.stderr)
                try:
                    new = self.read_index(RENEWAL_BASE, whatsnew=False)
                except (FetchError, ValueError, KeyError) as exc:
                    self.event("warn", "renewal_unreadable", detail=repr(exc))
            catalog, info = merge_catalogs(old.catalog, new.catalog if new else None)  # type: ignore[arg-type]
            self.cross_check(old, new, info)

            # Diff the index against the previous run.
            prev_works = st.works()
            first_run = not prev_works
            seen = now()
            changed_works: set[int] = set()
            new_works = 0
            for wid, w in catalog.works.items():
                fp = w.fingerprint()
                prev = prev_works.get(wid)
                if prev is None:
                    new_works += 1
                    changed_works.add(wid)
                    if not first_run:
                        self.event("info", "new_work", work_id=wid, detail=w.title)
                elif prev["fingerprint"] != fp:
                    changed_works.add(wid)
                    before = json.loads(prev["fields"])
                    after = w.diff_fields()
                    keys = sorted(k for k in after if before.get(k) != after[k])
                    self.event("info", "index_changed", work_id=wid, detail=keys)
                st.upsert_work(wid, fp, w.diff_fields(), seen)
            withdrawn = [wid for wid, r in prev_works.items() if wid not in catalog.works and r["status"] == "active"]
            for wid in withdrawn:
                st.mark_withdrawn(wid)
                self.event("warn", "withdrawn", work_id=wid)
            st.set_meta("checks", self.checks)
            st.set_meta("index", {
                "old_csv_last_modified": old.csv_info.get("last_modified"),
                "old_csv_sha256": old.csv_info.get("sha256"),
                "renewal_csv_sha256": new.csv_info.get("sha256") if new else None,
                "old_top": old.top.__dict__ if old.top else None,
                "renewal_top": new.top.__dict__ if new and new.top else None,
                "whatsnew_head": old.whatsnew[0].__dict__ if old.whatsnew else None,
                "checked_at": seen,
            })
            st.commit()
            summary["index"] = {"works": len(catalog.works), "new": new_works, "changed": len(changed_works) - new_works,
                                "withdrawn": len(withdrawn), "first_run": first_run}
            for label, value in self.checks:
                print(f"  {label}: {value}", file=sys.stderr)

            tasks = self.plan(catalog, changed_works if not first_run else set())
            kinds = Counter(t.kind for t in tasks)
            reasons = Counter(r for t in tasks for r in t.reasons)
            summary["planned"] = {"tasks": len(tasks), "kinds": dict(kinds), "reasons": dict(reasons)}
            eta = len(tasks) * max(self.client.min_interval, 0.1) * 1.15
            eta_text = f"{eta / 60:.0f} 分钟" if eta < 7200 else f"{eta / 3600:.1f} 小时"
            print(f"计划抓取 {len(tasks)} 个 {dict(kinds)}（原因 {dict(reasons)}），预计 {eta_text}", file=sys.stderr)
            if self.opts.dry_run:
                summary["dry_run"] = True
                return summary

            done = 0
            t0 = time.monotonic()
            deadline = started + self.opts.max_minutes * 60 if self.opts.max_minutes else None
            for i, task in enumerate(tasks, 1):
                if deadline is not None and time.monotonic() > deadline:
                    left = len(tasks) - i + 1
                    summary["deadline"] = {"minutes": self.opts.max_minutes, "tasks_left": left}
                    print(f"已到时间上限 {self.opts.max_minutes:g} 分钟，剩下 {left} 个留给下次运行。", file=sys.stderr)
                    break
                try:
                    self.run_task(task, catalog)
                except FetchError as exc:
                    self.event("warn", "fetch_failed", work_id=task.work_id, url=task.url, detail=str(exc))
                done = i
                if i % 10 == 0:
                    st.commit()
                if i % 25 == 0 or i == len(tasks):
                    rate = i / max(time.monotonic() - t0, 1e-6)
                    left = (len(tasks) - i) / rate if rate else 0
                    print(f"  [{i}/{len(tasks)}] {rate:.2f} 个/秒，{self.client.bytes / 1e6:.1f} MB，约剩 {left / 60:.0f} 分钟",
                          file=sys.stderr)
            summary["done"] = done
        except ServerTrouble as exc:
            self.event("error", "server_trouble", detail=str(exc))
            summary["stopped"] = str(exc)
        except KeyboardInterrupt:
            summary["interrupted"] = True
            print("已中断。下次运行会从断点继续。", file=sys.stderr)
        finally:
            summary["requests"] = self.client.requests
            summary["bytes"] = self.client.bytes
            summary["http_status"] = dict(self.client.status_counts)
            summary["events"] = dict(self.events)
            summary["seconds"] = round(time.monotonic() - started, 1)
            st.finish_run(self.run_id, summary)
            self.client.close()
            st.close()
        return summary


def sync(opts: SyncOptions) -> dict[str, Any]:
    return Syncer(opts).run()
