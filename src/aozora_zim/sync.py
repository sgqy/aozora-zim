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
validators are still sent, so the server answers 304 and nothing travels. Once
the ZIM needs that file again (the work became free, or is listed again), it is
fetched without validators, like any missing file.

Before a run acts, two guards look at its size: an index that changed more than
INDEX_GUARD allows stops the run and is not stored, and more than BULK_LIMIT
files to download whole need --fresh. A URL that fails waits 1, 2, 4, ... days
before the next try. The action for every state is listed in
docs/incremental.md.

Text zips travel by HTTP Range: only the .txt member is transferred, and the
mirror keeps a zip that holds that member alone (see ziprange.py).
"""

from __future__ import annotations

import csv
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
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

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
from .config import (
    AOZORA_HOSTS,
    BACKOFF_MAX_DAYS,
    BULK_LIMIT,
    CSV_PATH,
    INDEX_GUARD,
    OLD_BASE,
    PERSON_PATH,
    RENEWAL_BASE,
    RENEWAL_EVERY_DAYS,
    WHATSNEW_PATH,
    user_agent,
)
from .convert import decode
from .fetcher import Disallowed, Fetched, FetchError, PoliteClient, Refused, RobotsUnavailable, ServerTrouble
from .mirror import Mirror
from .state import State, now

log = logging.getLogger(__name__)

CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+)")


def content_range(value: str | None) -> tuple[int, int, int] | None:
    """(first byte, last byte, total size) from a Content-Range header."""
    m = CONTENT_RANGE.match(value or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


class BadIndex(RuntimeError):
    """The index (the CSV zip) did not arrive, or is not readable."""


class Unacceptable(RuntimeError):
    """A 200 answer whose body is not the kind of file asked for (an error or parking page)."""


MAIN_TEXT = b'class="main_text"'
Check = Callable[[bytes, "bytes | None"], "str | None"]  # (new body, mirrored body) -> why it is refused


def parse_index(body: bytes | None) -> Catalog:
    """The catalog in an index zip. BadIndex when it is not one."""
    try:
        catalog = parse_catalog(read_csv_zip(body or b""))
    except (zipfile.BadZipFile, StopIteration, UnicodeDecodeError, KeyError, ValueError, csv.Error, zlib.error,
            EOFError) as exc:
        raise BadIndex(f"not a readable index ({exc!r})") from exc
    if not catalog.works:
        raise BadIndex("the index lists no works")
    return catalog


def looks_like_html(body: bytes, mirrored: bytes | None) -> str | None:
    """Why ``body`` cannot be a page of the site, or None.

    Some pages made in 1999 have no <html> tag and start at <HEAD>.
    """
    if re.search(rb"<(?:html|head|title|body)[\s>]", body[:4096], re.I):
        return None
    return "no <html>, <head> or <body> near the start"


def looks_like_work(body: bytes, mirrored: bytes | None) -> str | None:
    """Like looks_like_html; and a work file whose copy here has its main text must keep it."""
    if why := looks_like_html(body, mirrored):
        return why
    if mirrored is not None and MAIN_TEXT in mirrored and MAIN_TEXT not in body:
        return 'no class="main_text", which the copy in the mirror has'
    return None


def today() -> str:
    return dt.datetime.now(dt.timezone.utc).date().isoformat()


def retry_date(failures: int, day: dt.date | None = None) -> str:
    """The first UTC date a URL that failed ``failures`` times in a row may be asked for again."""
    day = day or dt.datetime.now(dt.timezone.utc).date()
    return (day + dt.timedelta(days=min(2 ** min(failures - 1, 16), BACKOFF_MAX_DAYS))).isoformat()


def index_anomaly(counts: dict[str, int], known: int) -> dict[str, tuple[int, int]]:
    """The kinds of change in the index above INDEX_GUARD: {kind: (count, limit)}."""
    out = {}
    for kind, (least, share) in INDEX_GUARD.items():
        limit = max(least, math.floor(known * share))
        if counts.get(kind, 0) > limit:
            out[kind] = (counts[kind], limit)
    return out


@dataclass
class SyncOptions:
    work_dir: Path
    min_interval: float = 1.0
    contact: str | None = None
    persons: bool = True
    cards: bool = False
    xhtml: bool = False  # also the XHTML of works read from their text, to check the text conversion against it
    renewal: bool = True
    revalidate: float = 0.0
    only_persons: set[int] | None = None
    limit: int | None = None
    dry_run: bool = False
    max_minutes: float | None = None  # stop starting new downloads after this; the next run goes on
    fresh: bool = False  # allow more than BULK_LIMIT whole downloads (a first full crawl)
    accept_index: bool = False  # act on an index that changed more than INDEX_GUARD allows


@dataclass
class Task:
    url: str
    kind: str  # xhtml | textzip | person | card
    priority: int
    reasons: list[str]
    work_id: int | None = None
    person_id: int | None = None
    ref: FileRef | None = None
    need_body: bool = False  # the mirror must get the body, so no validators are sent


@dataclass
class IndexView:
    base: str
    top: TopInfo | None = None
    catalog: Catalog | None = None
    csv_info: dict[str, Any] = field(default_factory=dict)
    whatsnew: list[WhatsNew] = field(default_factory=list)
    pending: tuple[str, Fetched, Any, bool] | None = None  # the CSV answer, stored once the run accepts it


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
        self.client = PoliteClient(user_agent(opts.contact), min_interval=opts.min_interval, hosts=AOZORA_HOSTS)
        self.run_id = dt.datetime.now().strftime("%Y%m%dT%H%M%S.%f")  # two runs may start within a second
        self.events: Counter[str] = Counter()
        self.checks: list[tuple[str, Any]] = []
        self.waiting = 0  # planned URLs left out because they failed lately

    # -- helpers --------------------------------------------------------------
    def event(self, level: str, code: str, **kw: Any) -> None:
        self.events[code] += 1
        self.state.event(self.run_id, level, code, **kw)
        if level != "info":
            print(f"  [{level}] {code} {kw.get('work_id') or ''} {kw.get('detail') or ''}"[:300], file=sys.stderr)

    def _known(self, prev: Any, have: bool, need_body: bool = False) -> bool:
        """Whether the validators of ``prev`` may be sent: the body is here, or a snapshot
        withheld it and it is not needed now. A 304 brings no body, so a needed one is
        asked for without validators."""
        return bool(prev and (have or (prev["withheld"] and not need_body)))

    def _note_redirect(self, url: str, fetched: Fetched, work_id: int | None) -> None:
        if fetched.location is not None:
            self.event("warn", "redirect_not_followed", work_id=work_id, url=url, detail=fetched.location)
        elif fetched.redirects:
            self.event("info", "redirected", work_id=work_id, url=url, detail=fetched.url)

    def _rel(self, url: str) -> str:
        return self.mirror.path_for(url).relative_to(self.mirror.root).as_posix()

    def get(self, url: str, kind: str, *, need_body: bool = False, check: Check | None = None,
            **fields: Any) -> tuple[int, bytes | None, bool, Any]:
        """Conditional GET. Returns (status, body or mirrored body, content changed, previous row).

        A 200 whose body fails ``check`` raises Unacceptable, and the mirror keeps its copy.
        """
        prev = self.state.resource(url)
        have = self.mirror.exists(url)
        known = self._known(prev, have, need_body)
        fetched = self.client.fetch(
            url,
            etag=prev["etag"] if known else None,
            last_modified=prev["last_modified"] if known else None,
        )
        self._note_redirect(url, fetched, fields.get("work_id"))
        stamp = now()
        if fetched.status == 304 and known:
            self.state.upsert_resource(url, kind=kind, status=304, validated_at=stamp, failures=0, retry_after=None,
                                       **fields)
            return 304, self.mirror.read(url), False, prev
        if fetched.status == 200:
            if check is not None and (why := check(fetched.content, self.mirror.read(url) if have else None)):
                raise Unacceptable(f"{url}: {why}")
            changed = self._store(url, kind, fetched.content, fetched, prev, have, stamp, fields)
            return 200, fetched.content, changed, prev
        self.state.upsert_resource(url, kind=kind, status=fetched.status, **fields)
        return fetched.status, self.mirror.read(url), False, prev

    def _store(self, url: str, kind: str, content: bytes, fetched: Fetched, prev: Any, have: bool, stamp: str,
               fields: dict[str, Any]) -> bool:
        """Keep a 200 answer: the body in the mirror, its hash and validators in the state. Returns whether it changed."""
        sha = hashlib.sha256(content).hexdigest()
        changed = not (prev and prev["sha256"] == sha)
        if changed or not have:
            self.mirror.write(url, content)
        self.state.upsert_resource(
            url,
            kind=kind,
            local_path=self._rel(url),
            etag=fetched.etag,
            last_modified=fetched.last_modified,
            sha256=sha,
            size=len(content),
            status=200,
            fetched_at=stamp,
            validated_at=stamp,
            withheld=0,
            failures=0,
            retry_after=None,
            **fields,
        )
        return changed

    def get_textzip(self, url: str, *, need_body: bool = False, **fields: Any) -> tuple[int, bytes | None, bool, Any]:
        """Like get() for a text zip, but only the text member travels.

        The first request is conditional and asks for the last 64 KiB. A small zip
        arrives whole. For a larger one that tail holds the central directory, and
        one more request, with If-Range, brings just the text member. The mirror
        gets a zip with that member alone; sha256 is the hash of the text itself,
        and size is the size of the file on the server.
        """
        prev = self.state.resource(url)
        have = self.mirror.exists(url)
        known = self._known(prev, have, need_body)
        identity = {"Accept-Encoding": "identity"}
        first = self.client.fetch(
            url,
            etag=prev["etag"] if known else None,
            last_modified=prev["last_modified"] if known else None,
            extra_headers={**identity, "Range": f"bytes=-{ziprange.TAIL}"},
        )
        self._note_redirect(url, first, fields.get("work_id"))
        stamp = now()
        if first.status == 304 and known:
            self.state.upsert_resource(url, kind="textzip", status=304, validated_at=stamp, failures=0,
                                       retry_after=None, **fields)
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
                member = ziprange.member_from_bytes(first.content)
                size = span[2] if span else len(first.content)
            else:
                try:
                    member = ziprange.read_member(fetch_range, span[2], span[0], first.content)
                    size = span[2]
                except ziprange.Changed as exc:
                    source = exc.response
                    member = ziprange.member_from_bytes(source.content)
                    size = len(source.content)
        # NotImplementedError: a compression method zipfile lacks; RuntimeError: an encrypted member
        except (zipfile.BadZipFile, zlib.error, OSError, EOFError, NotImplementedError, RuntimeError) as exc:
            raise Unacceptable(f"{url}: no readable text in the zip ({exc})") from exc
        name, text = member.name, member.data
        if member.others:  # the site is made by hand: say which member was taken
            self.event("warn", "several_texts_in_zip", work_id=fields.get("work_id"), url=url,
                       detail={"read": name, "others": list(member.others)})
        if member.ends_at is not None:  # written over a longer zip: the text came from the zip that ends first
            self.event("warn", "overwritten_zip", work_id=fields.get("work_id"), url=url,
                       detail={"zip_ends_at": member.ends_at, "file_size": size})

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
            failures=0,
            retry_after=None,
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
                name, text, *_ = ziprange.member_from_bytes(raw)
            except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError):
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
        """The index of one site. The CSV is read and checked here, and kept by store_index
        only once the run accepts it: a broken or implausible index never replaces a good one."""
        view = IndexView(base=base)
        body = self._index_page(base)
        if body:
            view.top = parse_top(body.decode("utf-8", "replace"))
        url = base + CSV_PATH
        prev = self.state.resource(url)
        have = self.mirror.exists(url)
        for conditional in (True, False):
            known = conditional and self._known(prev, have)
            fetched = self.client.fetch(
                url,
                etag=prev["etag"] if known else None,
                last_modified=prev["last_modified"] if known else None,
            )
            self._note_redirect(url, fetched, None)
            if fetched.status == 304 and known:
                body = self.mirror.read(url)
            elif fetched.status == 200:
                body = fetched.content
            else:
                raise BadIndex(f"{url}: HTTP {fetched.status}")
            try:
                view.catalog = parse_index(body)
                break
            except BadIndex:
                if fetched.status == 200:
                    raise
                # the copy in the mirror is unreadable: ask once more, for the whole file
        view.pending = (url, fetched, prev, have)
        sha = hashlib.sha256(body or b"").hexdigest()
        view.csv_info = {
            "status": fetched.status,
            "changed": not (prev and prev["sha256"] == sha),
            "last_modified": (fetched.last_modified if fetched.status == 200 else None)
            or (prev["last_modified"] if prev else None),
            "sha256": sha,
        }
        if whatsnew:
            body = self._index_page(base + WHATSNEW_PATH)
            if body:
                view.whatsnew = parse_whatsnew(body.decode("utf-8", "replace"))
        return view

    def store_index(self, view: IndexView) -> None:
        """Keep the CSV that read_index checked: the run goes ahead with it."""
        if view.pending is None:
            return
        url, fetched, prev, have = view.pending
        stamp = now()
        if fetched.status == 304:
            self.state.upsert_resource(url, kind="index", status=304, validated_at=stamp)
        else:
            self._store(url, "index", fetched.content, fetched, prev, have, stamp, {})
        view.pending = None

    def mirrored_renewal(self) -> IndexView | None:
        """The 新館 index from the mirror, if it was read in the last RENEWAL_EVERY_DAYS days."""
        url = RENEWAL_BASE + CSV_PATH
        row = self.state.resource(url)
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=RENEWAL_EVERY_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
        if row is None or not row["validated_at"] or row["validated_at"] < since:
            return None
        try:
            catalog = parse_index(self.mirror.read(url))
        except BadIndex:
            return None
        return IndexView(base=RENEWAL_BASE, catalog=catalog, csv_info={
            "status": None, "changed": False, "last_modified": row["last_modified"], "sha256": row["sha256"]})

    def _index_page(self, url: str) -> bytes | None:
        """A page used only for cross-checks (top page, 新着情報). None when it cannot be had this time."""
        try:
            status, body, _, _ = self.get(url, "index", check=looks_like_html)
        except (FetchError, Unacceptable, Disallowed) as exc:
            self.event("warn", "index_page_failed", url=url, detail=str(exc))
            return None
        if status not in (200, 304) or not body:
            self.event("warn", "index_page_failed", url=url, detail=f"HTTP {status}")
            return None
        return body

    def cross_check(self, old: IndexView, new: IndexView | None, info: dict[str, Any]) -> None:
        def check(label: str, value: Any, ok: bool, code: str, detail: Any = None) -> None:
            self.checks.append((label, value if ok else f"{value}  <- mismatch"))
            if not ok:
                self.event("warn", code, detail=detail if detail is not None else value)

        oc = old.catalog
        if oc is None:
            raise RuntimeError("no CSV index of the old site")
        self.checks.append(("Old site CSV: Last-Modified", old.csv_info.get("last_modified")))
        self.checks.append(("Old site CSV: content", "changed since the last run" if old.csv_info.get("changed") else "same as the last run"))
        if old.top and old.top.total is not None:
            check("Old site: works on the top page / in the CSV", f"{old.top.total} / {len(oc.works)}",
                  old.top.total == len(oc.works), "count_mismatch_old")
            pd_count = sum(1 for w in oc.works.values() if not w.copyrighted)
            check("  of which out of copyright (top page / CSV)", f"{old.top.public_domain} / {pd_count}",
                  old.top.public_domain == pd_count, "pd_count_mismatch_old")
        csv_latest = oc.snapshot_date()
        if old.whatsnew:
            head = old.whatsnew[0]
            check("Newest entry of 新着情報 / newest release date in the CSV", f"{head.date} / {csv_latest}",
                  head.date <= csv_latest, "whatsnew_ahead_of_csv")
            missing = [e for e in old.whatsnew if e.work_id not in oc.works]
            check("Works in 新着情報 but not in the CSV", len(missing), not missing, "whatsnew_not_in_csv",
                  [(e.date, e.work_id, e.title) for e in missing])
            wrong_date = [e for e in old.whatsnew if e.work_id in oc.works and oc.works[e.work_id].published != e.date]
            check("Works whose release date differs between 新着情報 and the CSV", len(wrong_date), not wrong_date, "whatsnew_date_mismatch",
                  [(e.work_id, e.date, oc.works[e.work_id].published) for e in wrong_date])
        if new is not None and new.catalog is not None:
            nc = new.catalog
            if new.top and new.top.total is not None:
                check("Renewal site: works on the top page / in the CSV", f"{new.top.total} / {len(nc.works)}",
                      new.top.total == len(nc.works), "count_mismatch_renewal")
            check("Works in the CSV of the old site / of the renewal site", f"{len(oc.works)} / {len(nc.works)}",
                  len(oc.works) == len(nc.works), "count_mismatch_sites")
            check("Works only on the old site", len(info["only_primary"]), not info["only_primary"], "only_in_old",
                  info["only_primary"][:200])
            check("Works only on the renewal site (fetched from there)", len(info["only_secondary"]), not info["only_secondary"],
                  "only_in_renewal", info["only_secondary"][:200])
            check("Works whose file name differs between the sites", len(info["file_mismatch"]), not info["file_mismatch"],
                  "file_mismatch_sites", info["file_mismatch"][:200])
            self.checks.append(("Works whose revision count alone differs between the sites", len(info["revision_mismatch"])))
            self.checks.append(("Renewal site CSV: newest release date", nc.snapshot_date()))

    # -- plan ---------------------------------------------------------------------
    def selected_works(self, catalog: Catalog) -> list[int]:
        ids = sorted(catalog.works)
        if self.opts.only_persons:
            ids = [w for w in ids if any(c.person_id in self.opts.only_persons for c in catalog.works[w].credits)]
        return ids

    def plan(self, catalog: Catalog, changed_works: set[int]) -> list[Task]:
        """What to fetch, and why. ``changed_works``: works new or changed in the index this run."""
        tasks: list[Task] = []
        planned: set[str] = set()
        day = today()
        self.waiting = 0
        work_ids = self.selected_works(catalog)

        def waits(res: Any, index_moved: bool) -> bool:
            """A URL that failed lately waits for its retry date, unless the index changed for it."""
            if res is None or index_moved or not res["retry_after"] or res["retry_after"] <= day:
                return False
            self.waiting += 1
            return True

        for wid in work_ids:
            w = catalog.works[wid]
            forms = w.files()  # the text zip, then the XHTML
            for i, (kind, ref) in enumerate(forms):
                if i:
                    # a later form is fetched when the one before it could not be had (the build reads it
                    # instead), or for --xhtml, after everything else
                    before_kind, before = forms[i - 1]
                    bres = self.state.resource(before.url)
                    stand_in = bool(bres and bres["failures"]) and not self.mirror.exists(before.url)
                    if not (stand_in or self.opts.xhtml):
                        continue
                res = self.state.resource(ref.url)
                if res is None or res["sha256"] is None:
                    reason = "missing"
                elif not self.mirror.exists(ref.url) and not (res["withheld"] and w.copyrighted):
                    reason = "missing"  # gone, or withheld while copyrighted and now free
                elif (res["csv_date"], res["csv_revision"]) != (ref.date, ref.revision):
                    reason = "index_changed"
                else:
                    continue
                planned.add(ref.url)
                if waits(res, wid in changed_works):
                    continue
                if i and stand_in:
                    reasons, priority = [reason, f"{before_kind}_unavailable"], 0
                else:
                    reasons, priority = [reason], 4 if i else 0
                tasks.append(Task(ref.url, kind, priority, reasons, work_id=wid, ref=ref,
                                  need_body=reason == "missing"))
            if self.opts.cards and w.card_url:
                res = self.state.resource(w.card_url)
                if res is None or not self.mirror.exists(w.card_url):
                    reason = "missing"
                elif res["csv_date"] != w.updated:
                    reason = "index_changed"
                else:
                    reason = ""
                if reason and not waits(res, wid in changed_works):
                    tasks.append(Task(w.card_url, "card", 2, [reason], work_id=wid, need_body=reason == "missing"))
        if self.opts.persons:
            pids = sorted({c.person_id for wid in work_ids for c in catalog.works[wid].credits})
            touched = {c.person_id for wid in changed_works for c in catalog.works[wid].credits} if changed_works else set()
            for pid in pids:
                url = OLD_BASE + PERSON_PATH.format(pid=pid)
                if not self.mirror.exists(url):
                    reason = "missing"
                elif pid in touched:
                    reason = "works_changed"
                else:
                    continue
                if not waits(self.state.resource(url), pid in touched):
                    tasks.append(Task(url, "person", 1, [reason], person_id=pid, need_body=reason == "missing"))
        if self.opts.revalidate > 0:
            known = [
                r for r in self.state.resources()
                if r["kind"] in ("xhtml", "textzip") and r["url"] not in planned and r["sha256"]
                and not (r["retry_after"] and r["retry_after"] > day)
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
            if t.kind == "textzip" and urlsplit(t.url).path.lower().endswith(".zip"):
                status, body, changed, prev = self.get_textzip(t.url, need_body=t.need_body, **fields)
            else:  # an XHTML file, or a text file in another form (see aozoratext.read_text_file)
                status, body, changed, prev = self.get(t.url, t.kind, need_body=t.need_body,
                                                       check=looks_like_work if t.kind == "xhtml" else None, **fields)
            had = bool(prev and prev["sha256"])
            if status == 200:
                if had and changed:
                    if "index_changed" in t.reasons:
                        self.event("info", "updated", work_id=t.work_id, url=t.url)
                    else:
                        self.event("warn", "silent_update", work_id=t.work_id, url=t.url,
                                   detail="the content changed, but not the date or revision count in the CSV")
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
                self.failed(t, "fetch_failed", f"HTTP {status}")
        elif t.kind == "person":
            status, body, _, _ = self.get(t.url, "person", need_body=t.need_body, check=looks_like_html)
            if status in (200, 304) and body:
                listed = set(parse_person_page(body.decode("utf-8", "replace"))["published_work_ids"])
                ours = {wid for wid, w in catalog.works.items() if any(c.person_id == t.person_id for c in w.credits)}
                if listed and listed != ours:
                    self.event("info", "person_page_mismatch", url=t.url,
                               detail={"person": t.person_id, "only_page": sorted(listed - ours)[:50],
                                       "only_csv": sorted(ours - listed)[:50]})
            elif status not in (200, 304):
                self.failed(t, "fetch_failed", f"HTTP {status}")
        elif t.kind == "card":
            w = catalog.works[t.work_id]
            status, body, _, _ = self.get(t.url, "card", need_body=t.need_body, check=looks_like_html,
                                          work_id=t.work_id, csv_date=w.updated)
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
                self.failed(t, "fetch_failed", f"HTTP {status}")

    def failed(self, t: Task, code: str, detail: str) -> None:
        """Record a task that brought nothing usable. Its URL waits 1, 2, 4, ... days before the next try."""
        row = self.state.resource(t.url)
        failures = (row["failures"] if row else 0) + 1
        until = retry_date(failures)
        ids = {"work_id": t.work_id} if t.work_id is not None else {}
        self.state.upsert_resource(t.url, kind=t.kind, failures=failures, retry_after=until, **ids)
        self.event("warn", code, work_id=t.work_id, url=t.url,
                   detail={"error": detail, "failures": failures, "retry_after": until})

    def stop(self, summary: dict[str, Any], code: str, message: str, detail: Any = None) -> dict[str, Any]:
        """End the run before it fetches anything more, and say why."""
        self.event("error", code, detail=detail if detail is not None else message)
        summary["stopped"] = message
        print(message, file=sys.stderr)
        return summary

    @staticmethod
    def _colophon(kind: str, body: bytes | None) -> list[str]:
        if not body:
            return []
        try:
            if kind == "textzip":
                text, _, _ = decode(aozoratext.read_text_file(body))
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
        old_host = urlsplit(OLD_BASE).hostname
        try:
            compacted = {"files": 0} if self.opts.dry_run else self.compact_textzips()
            if compacted["files"]:
                summary["compacted"] = compacted
                print(f"Kept only the text of {compacted['files']} text zips in the mirror, "
                      f"{compacted['bytes_saved'] / 1e6:.1f} MB freed", file=sys.stderr)
            print(f"User-Agent: {self.client.user_agent}", file=sys.stderr)
            if not self.client.allowed(OLD_BASE + CSV_PATH):  # reads robots.txt first
                return self.stop(summary, "robots_disallowed", "robots.txt does not allow the index: stopped")

            print("Checking the index of the old site...", file=sys.stderr)
            try:
                old = self.read_index(OLD_BASE, whatsnew=True)
            except (BadIndex, FetchError, Disallowed) as exc:
                return self.stop(summary, "index_unavailable", f"cannot read the index of the old site, nothing fetched: {exc}")
            new = None
            if self.opts.renewal and not old.csv_info.get("changed") and (new := self.mirrored_renewal()) is not None:
                print(f"The renewal index was read in the last {RENEWAL_EVERY_DAYS} days and the old one did not change: "
                      "checking against the mirrored copy.", file=sys.stderr)
            elif self.opts.renewal:
                print("Checking the index of the renewal site...", file=sys.stderr)
                try:
                    new = self.read_index(RENEWAL_BASE, whatsnew=False)
                except ServerTrouble as exc:
                    if exc.host == old_host:
                        raise
                    self.event("warn", "renewal_unreadable", detail=str(exc))
                except (BadIndex, FetchError, Disallowed) as exc:
                    self.event("warn", "renewal_unreadable", detail=repr(exc))
            assert old.catalog is not None
            catalog, info = merge_catalogs(old.catalog, new.catalog if new else None)
            self.cross_check(old, new, info)

            # Diff the index against the previous run, and look at the size of the change before acting on it.
            prev_works = st.works()
            active = {wid for wid, r in prev_works.items() if r["status"] == "active"}
            first_run = not prev_works
            fingerprints = {wid: w.fingerprint() for wid, w in catalog.works.items()}
            new_ids = sorted(wid for wid in catalog.works if wid not in prev_works)
            changed_ids = sorted(wid for wid in catalog.works
                                 if wid in prev_works and prev_works[wid]["fingerprint"] != fingerprints[wid])
            withdrawn = sorted(wid for wid in active if wid not in catalog.works)
            # without the 新館 index, works only the 新館 lists would look withdrawn: leave them be this time
            deferred = bool(withdrawn) and new is None and self.opts.renewal
            counts = {"withdrawn": 0 if deferred else len(withdrawn), "changed": len(changed_ids), "new": len(new_ids)}
            over = {} if first_run or self.opts.accept_index else index_anomaly(counts, len(active))
            if over:
                parts = ", ".join(f"{n:,} {k} (limit {limit:,})" for k, (n, limit) in over.items())
                return self.stop(
                    summary, "index_suspicious",
                    f"the index changed too much since the last run: {parts}. It is not taken and nothing is fetched. "
                    "Once you have checked it, run again with --accept-index.",
                    detail={"counts": counts, "withdrawn": withdrawn[:200], "changed": changed_ids[:200],
                            "new": new_ids[:200]},
                )
            self.store_index(old)
            if new is not None:
                self.store_index(new)
            seen = now()
            for wid in new_ids:
                if not first_run:
                    self.event("info", "new_work", work_id=wid, detail=catalog.works[wid].title)
            for wid in changed_ids:
                before = json.loads(prev_works[wid]["fields"])
                after = catalog.works[wid].diff_fields()
                self.event("info", "index_changed", work_id=wid, detail=sorted(k for k in after if before.get(k) != after[k]))
            for wid, w in catalog.works.items():
                st.upsert_work(wid, fingerprints[wid], w.diff_fields(), seen)
            if deferred:
                self.event("info", "withdrawn_deferred", detail=withdrawn[:200])
                withdrawn = []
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
            summary["index"] = {"works": len(catalog.works), "new": len(new_ids), "changed": len(changed_ids),
                                "withdrawn": len(withdrawn), "first_run": first_run}
            for label, value in self.checks:
                print(f"  {label}: {value}", file=sys.stderr)

            tasks = self.plan(catalog, set() if first_run else set(new_ids) | set(changed_ids))
            kinds = Counter(t.kind for t in tasks)
            reasons = Counter(r for t in tasks for r in t.reasons)
            bulk = sum(t.need_body for t in tasks)
            summary["planned"] = {"tasks": len(tasks), "kinds": dict(kinds), "reasons": dict(reasons),
                                  "whole_files": bulk, "waiting": self.waiting}
            eta = len(tasks) * max(self.client.min_interval, 0.1) * 1.15
            eta_text = f"{eta / 60:.0f} min" if eta < 7200 else f"{eta / 3600:.1f} h"
            print(f"Plan: fetch {len(tasks)} {dict(kinds)} (reasons {dict(reasons)}), about {eta_text}", file=sys.stderr)
            if self.waiting:
                print(f"{self.waiting} more URLs failed before and wait for their retry date: not requested now.", file=sys.stderr)
            if bulk > BULK_LIMIT and not (self.opts.fresh or st.get_meta("bulk")):
                return self.stop(
                    summary, "bulk_needs_fresh",
                    f"the plan downloads {bulk:,} files the mirror lacks, more than {BULK_LIMIT:,}. "
                    "If there is a snapshot, run snapshot pull first; for a bulk download (the first full sync), add --fresh.",
                )
            if self.opts.dry_run:
                summary["dry_run"] = True
                return summary
            if bulk > BULK_LIMIT and not st.get_meta("bulk"):
                st.set_meta("bulk", {"since": now(), "files": bulk})  # later runs go on without --fresh
                st.commit()

            done = skipped = 0
            down: set[str] = set()  # hosts other than the 旧館 that stopped answering in this run
            t0 = time.monotonic()
            deadline = started + self.opts.max_minutes * 60 if self.opts.max_minutes else None
            for i, task in enumerate(tasks, 1):
                if deadline is not None and time.monotonic() > deadline:
                    left = len(tasks) - i + 1
                    summary["deadline"] = {"minutes": self.opts.max_minutes, "tasks_left": left}
                    print(f"Time limit of {self.opts.max_minutes:g} min reached: {left} left to the next run.", file=sys.stderr)
                    break
                if urlsplit(task.url).hostname in down:
                    skipped += 1
                    continue
                try:
                    self.run_task(task, catalog)
                except ServerTrouble as exc:
                    if exc.host == old_host:
                        raise
                    down.add(exc.host)  # leave the rest of that host to the next run; the 旧館 goes on
                    skipped += 1
                    self.event("warn", "renewal_unreadable", url=task.url, detail=str(exc))
                    continue
                except Disallowed:
                    self.event("warn", "robots_disallowed", work_id=task.work_id, url=task.url)
                except Unacceptable as exc:
                    self.failed(task, "unexpected_body", str(exc))
                except FetchError as exc:
                    self.failed(task, "fetch_failed", str(exc))
                st.commit()
                done += 1
                if i % 25 == 0 or i == len(tasks):
                    rate = i / max(time.monotonic() - t0, 1e-6)
                    left = (len(tasks) - i) / rate if rate else 0
                    print(f"  [{i}/{len(tasks)}] {rate:.2f}/s, {self.client.bytes / 1e6:.1f} MB, about {left / 60:.0f} min left",
                          file=sys.stderr)
            summary["done"] = done
            if skipped:
                summary["skipped"] = skipped
            if done == len(tasks) and st.get_meta("bulk"):
                st.set_meta("bulk", None)  # the large download is complete
        except ServerTrouble as exc:
            code = "refused" if isinstance(exc, Refused) else "robots_unreachable" if isinstance(exc, RobotsUnavailable) \
                else "server_trouble"
            self.event("error", code, detail=str(exc))
            summary["stopped"] = str(exc)
        except KeyboardInterrupt:
            summary["interrupted"] = True
            print("Interrupted. The next run goes on from here.", file=sys.stderr)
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
