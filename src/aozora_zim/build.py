"""Assemble the ZIM from the mirror: select, convert, write, report."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import multiprocessing
import os
import re
import shutil
import sys
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from libzim.writer import Creator, Hint, IndexData, Item, StringProvider

from . import __version__, pages
from .aozoratext import convert_text_zip, work_license
from .catalog import (
    FREE_LICENSES,
    Catalog,
    Work,
    colophon_lag,
    parse_card_page,
    parse_person_page,
)
from .config import AOZORA_HOSTS, OLD_BASE, PERSON_PATH
from .convert import Converted, convert_work_html
from .icon import illustration
from .mirror import Mirror
from .state import State
from .sync import load_mirrored_catalog


@dataclass
class BuildOptions:
    work_dir: Path
    out_dir: Path
    name: str | None = None  # aozorabunko_ja_all, or aozorabunko_ja_sample for a partial build
    flavour: str = "nopic"
    title: str = "青空文庫"
    publisher: str = "aozora-zim"
    include_copyrighted: bool = False
    include_external: bool = True
    only_persons: set[int] | None = None
    limit: int | None = None
    fulltext: bool = True
    date: str | None = None
    workers: int = max(1, (os.cpu_count() or 2) - 1)
    output: Path | None = None


# --------------------------------------------------------------------------
# libzim items
# --------------------------------------------------------------------------
class TextIndex(IndexData):
    def __init__(self, title: str, content: str) -> None:
        super().__init__()
        self.title = title
        self.content = content

    def has_indexdata(self) -> bool:
        return True

    def get_title(self) -> str:
        return self.title

    def get_content(self) -> str:
        return self.content

    def get_keywords(self) -> str:
        return ""

    def get_wordcount(self) -> int:
        return len(self.content)

    def get_geoposition(self):  # noqa: ANN201 - libzim stub
        return None


class Page(Item):
    def __init__(self, path: str, title: str, content: str | bytes, mimetype: str = "text/html",
                 front: bool = False, index_text: str | None = None) -> None:
        super().__init__()
        self.path = path
        self.title = title
        self.content = content.encode("utf-8") if isinstance(content, str) else content
        self.mimetype = mimetype
        self.front = front
        self.index_text = index_text

    def get_path(self) -> str:
        return self.path

    def get_title(self) -> str:
        return self.title

    def get_mimetype(self) -> str:
        return self.mimetype

    def get_contentprovider(self) -> StringProvider:
        return StringProvider(self.content)

    def get_hints(self) -> dict:
        return {Hint.FRONT_ARTICLE: self.front, Hint.COMPRESS: not self.mimetype.startswith("image/")}

    def get_indexdata(self) -> IndexData | None:
        if self.index_text is None:
            return None
        return TextIndex(self.title, self.index_text)


# --------------------------------------------------------------------------
# conversion workers
# --------------------------------------------------------------------------
_CTX: dict[str, Any] = {}
_CARD = re.compile(r"/cards/\d+/card(\d+)\.html$")
_PERSON = re.compile(r"/index_pages/person(\d+)\.html$")


def _init_worker(ctx: dict[str, Any]) -> None:
    _CTX.update(ctx)


def _resolve(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.hostname not in AOZORA_HOSTS:
        return None
    frag = f"#{parts.fragment}" if parts.fragment else ""
    m = _CARD.search(parts.path)
    if m and int(m[1]) in _CTX["listed"]:
        return f"../book/{int(m[1])}{frag}"
    wid = _CTX["by_file"].get(parts.path.rsplit("/", 1)[-1])
    if wid is not None:
        return f"../book/{wid}{frag}"
    m = _PERSON.search(parts.path)
    if m and int(m[1]) in _CTX["persons"]:
        return f"../person/{int(m[1])}"
    if parts.path in ("", "/", "/index.html"):
        return "../index"
    return None


def _convert(job: tuple[int, str, str, str]) -> tuple[int, Converted | None, str | None]:
    wid, kind, path, url = job
    try:
        raw = Path(path).read_bytes()
        conv = convert_text_zip(raw) if kind == "textzip" else convert_work_html(raw, url, _resolve)
        return wid, conv, None
    except Exception as exc:  # report and continue with the rest
        return wid, None, f"{type(exc).__name__}: {exc}"


# --------------------------------------------------------------------------
# build
# --------------------------------------------------------------------------
def _asset(name: str) -> bytes:
    return resources.files("aozora_zim").joinpath("assets", name).read_bytes()


def _extras(mirror: Mirror, catalog: Catalog, persons: set[int], works: set[int]) -> tuple[dict, dict]:
    person_extras, card_extras = {}, {}
    for pid in persons:
        raw = mirror.read(OLD_BASE + PERSON_PATH.format(pid=pid))
        if raw:
            person_extras[pid] = parse_person_page(raw.decode("utf-8", "replace"))
    for wid in works:
        url = catalog.works[wid].card_url
        raw = mirror.read(url) if url else None
        if raw:
            card_extras[wid] = parse_card_page(raw.decode("utf-8", "replace"))
    return person_extras, card_extras


def build(opts: BuildOptions) -> dict[str, Any]:
    t_start = time.monotonic()
    mirror = Mirror(opts.work_dir / "mirror")
    state = State(opts.work_dir / "state.sqlite")
    catalog, merge_info = load_mirrored_catalog(mirror)
    checks = state.get_meta("checks", [])
    state.close()

    # 1. select ------------------------------------------------------------------
    counts: Counter[str] = Counter()
    included: dict[int, Work] = {}
    external: dict[int, Work] = {}
    licenses: dict[int, tuple[str, str]] = {}  # copyrighted works whose colophon grants a free license
    restricted: dict[int, str] = {}  # other copyrighted works, in a private build: their license label, if any
    jobs: list[tuple[int, str, str, str]] = []
    ids = sorted(catalog.works)
    if opts.only_persons:
        ids = [w for w in ids if any(c.person_id in opts.only_persons for c in catalog.works[w].credits)]
    for wid in ids:
        w = catalog.works[wid]
        main = w.main_file()
        path = mirror.path_for(main[1].url) if main else None
        if w.copyrighted:
            # a snapshot may have left the file out (snapshot.py): then it is not freely licensed
            found = work_license(main[0], path.read_bytes()) if main and path and path.is_file() else None
            if found is not None and found[0] in FREE_LICENSES:
                licenses[wid] = found
            elif opts.include_copyrighted:
                restricted[wid] = found[1] if found else ""
            else:
                counts["copyrighted_excluded"] += 1
                continue
        if main is None or path is None:
            if opts.include_external and w.external_url():
                external[wid] = w
                counts["external"] += 1
            else:
                counts["no_text"] += 1
            continue
        kind, ref = main
        if not path.is_file():
            counts["missing"] += 1
            continue
        if opts.limit is not None and len(included) >= opts.limit:
            counts["over_limit"] += 1
            continue
        included[wid] = w
        jobs.append((wid, kind, str(path), ref.url))
        if wid in licenses:
            counts["copyrighted_free_license"] += 1
        elif w.copyrighted:
            counts["copyrighted_included"] += 1
    licenses = {wid: v for wid, v in licenses.items() if wid in included}
    restricted = {wid: v for wid, v in restricted.items() if wid in included}
    person_ids = {c.person_id for w in (*included.values(), *external.values()) for c in w.credits}
    persons = {pid: catalog.persons[pid] for pid in person_ids if pid in catalog.persons}
    person_extras, card_extras = _extras(mirror, catalog, set(persons), set(included) | set(external))

    build_date = opts.date or dt.date.today().isoformat()
    about = {
        "counts": {**counts, "included": len(included)},
        "checks": [*checks, ("ZIM 作成日", build_date)],
        "snapshot": f"{catalog.snapshot_date()} 公開分まで",
    }
    site = pages.Site(catalog, included, external, persons, person_extras, card_extras, build_date, about,
                      licenses=licenses, restricted=restricted)

    month = build_date[:7]
    if opts.name is None:
        opts.name = "aozorabunko_ja_sample" if opts.only_persons or opts.limit is not None else "aozorabunko_ja_all"
    out = opts.out_dir / f"{opts.name}_{opts.flavour}_{month}.zim"
    if opts.output is not None:  # a bare file name goes into the output directory
        out = opts.out_dir / opts.output if opts.output.parent == Path(".") else opts.output
    out.parent.mkdir(parents=True, exist_ok=True)
    _remove_outputs(out)
    print(f"收录 {len(included)} 部（其中以自由许可公开的著作权作品 {len(licenses)} 部），"
          f"外部 {len(external)} 部，作家 {len(persons)} 人 → {out}", file=sys.stderr)

    # 2. write -------------------------------------------------------------------
    stats: Counter[str] = Counter()
    failures: list[tuple[int, str]] = []
    colophon_mismatch: list[int] = []
    worker_ctx = {
        "listed": set(site.listed),
        "persons": set(persons),
        "by_file": {
            ref.basename: w.id for w in site.listed.values() for ref in (w.html, w.text) if ref.on_aozora and ref.basename
        },
    }
    try:
        with _native_stdout_to_stderr():
            _write(out, opts, site, jobs, worker_ctx, build_date, stats, failures, colophon_mismatch)
    except BaseException:
        _remove_outputs(out)  # libzim finishes the file even when the build fails: do not leave half a ZIM
        raise
    _remove_outputs(out, keep_zim=True)  # on Windows libzim leaves its working index files behind

    report = {
        "zim": str(out),
        "size": out.stat().st_size,
        "date": build_date,
        "version": __version__,
        "options": {k: (sorted(v) if isinstance(v, set) else str(v) if isinstance(v, Path) else v)
                    for k, v in opts.__dict__.items()},
        "counts": {**counts, "included": len(included) - len(failures), "failed": len(failures),
                   "external": len(external), "persons": len(persons),
                   "person_pages_with_bio": len(person_extras), "card_pages": len(card_extras)},
        "licenses": dict(Counter(label for _, label in licenses.values())),
        "conversion": dict(stats),
        "failures": failures,
        "colophon_date_mismatch": colophon_mismatch,
        "merge": {k: len(v) for k, v in merge_info.items()},
        "inputs": _manifest(mirror, jobs),
        "seconds": round(time.monotonic() - t_start, 1),
    }
    report_path = out.with_suffix(".report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


@contextlib.contextmanager
def _native_stdout_to_stderr() -> Iterator[None]:
    """libzim prints progress lines on the process's stdout; keep stdout for the JSON summary."""
    try:
        sys.stdout.flush()
        saved = os.dup(1)
    except (OSError, ValueError):  # no real stdout (e.g. under some test runners)
        yield
        return
    os.dup2(2, 1)
    try:
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def _remove_outputs(out: Path, keep_zim: bool = False) -> None:
    """Delete a previous or unfinished ZIM and the files libzim keeps next to it while writing."""
    suffixes = [".tmp", "_fulltext.idx", "_fulltext.idx.tmp", "_title.idx", "_title.idx.tmp"]
    for suffix in suffixes if keep_zim else ["", *suffixes]:
        path = out.with_name(out.name + suffix)
        try:
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()
        except OSError as exc:
            print(f"  无法删除 {path}：{exc}", file=sys.stderr)


def _write(out: Path, opts: BuildOptions, site: pages.Site, jobs: list[tuple[int, str, str, str]],
           worker_ctx: dict[str, Any], build_date: str, stats: Counter[str], failures: list[tuple[int, str]],
           colophon_mismatch: list[int]) -> None:
    catalog, included, external, persons = site.catalog, site.included, site.external, site.persons
    creator = Creator(str(out)).config_indexing(opts.fulltext, "jpn").config_nbworkers(max(2, opts.workers))
    with creator as c:
        c.set_mainpath("index")
        c.add_illustration(illustration(48), 48)  # Illustration_48x48@1, required by openZIM
        c.add_illustration(illustration(96), 48, 48, 2.0)  # Illustration_48x48@2 for high-density screens
        _metadata(c, opts, build_date, len(included), site.licenses)
        c.add_item(Page("_/style.css", "style", _asset("style.css"), "text/css"))
        c.add_item(Page("_/reader.js", "reader", _asset("reader.js"), "application/javascript"))
        c.add_item(Page("_/icon.png", "icon", illustration(48), "image/png"))

        done = 0
        t0 = time.monotonic()
        # libzim's writer threads are running by now: a forked child could inherit a held lock and hang
        method = "forkserver" if "forkserver" in multiprocessing.get_all_start_methods() else "spawn"
        with ProcessPoolExecutor(max_workers=opts.workers, mp_context=multiprocessing.get_context(method),
                                 initializer=_init_worker, initargs=(worker_ctx,)) as pool:
            kinds = {wid: kind for wid, kind, _, _ in jobs}
            for wid, conv, error in pool.map(_convert, jobs, chunksize=8):
                w = catalog.works[wid]
                done += 1
                if conv is None:
                    failures.append((wid, error or "?"))
                    print(f"  转换失败：{wid} {error}", file=sys.stderr)
                    c.add_item(Page(f"book/{wid}", site.page_title(w),
                                    pages.external_book_page(site, w, failed=True)))
                    continue
                stats.update(conv.stats)
                stats["legacy_html"] += conv.legacy
                ref = w.html if kinds[wid] == "xhtml" else w.text
                if colophon_lag(ref.date, conv.colophon_dates) is not None:
                    colophon_mismatch.append(wid)
                html_page = pages.book_page(site, w, kinds[wid], conv)
                title = site.page_title(w)
                c.add_item(Page(f"book/{wid}", title, html_page, front=True,
                                index_text=f"{w.full_title}\n{site.byline(w)}\n{conv.plain}"))
                if done % 500 == 0:
                    rate = done / (time.monotonic() - t0)
                    print(f"  已转换 {done}/{len(jobs)}（{rate:.0f} 部/秒）", file=sys.stderr)
        for w in external.values():
            c.add_item(Page(f"book/{w.id}", site.page_title(w), pages.external_book_page(site, w), front=True))
        for p in persons.values():
            if site.by_person.get(p.id):
                bio = site.person_extras.get(p.id, {}).get("fields", {}).get("人物について", {}).get("text", "")
                c.add_item(Page(f"person/{p.id}", p.compact_name, pages.person_page(site, p), front=True,
                                index_text=f"{p.compact_name}\n{p.yomi}\n{bio}"))
        for path, title, html_page in pages.author_row_pages(site):
            c.add_item(Page(path, title, html_page))
        for path, title, html_page in pages.title_letter_pages(site):
            c.add_item(Page(path, title, html_page))
        c.add_item(Page("new", "新着作品", pages.new_page(site)))
        site.about["counts"]["included"] = len(included) - len(failures)
        site.about["counts"]["failed"] = len(failures)
        c.add_item(Page("about", "この ZIM について", pages.about_page(site)))
        c.add_item(Page("index", "青空文庫", pages.index_page(site)))
        print("正在写出 ZIM（压缩并建全文索引）……", file=sys.stderr)


def _manifest(mirror: Mirror, jobs: list[tuple[int, str, str, str]]) -> dict[str, Any]:
    """One hash over every input file, so two builds can be compared quickly."""
    h = hashlib.sha256()
    for wid, _, path, url in sorted(jobs):
        h.update(f"{wid}\t{url}\t".encode())
        h.update(hashlib.sha256(Path(path).read_bytes()).digest())
    csv_hash = hashlib.sha256(mirror.read(OLD_BASE + "index_pages/list_person_all_extended_utf8.zip") or b"").hexdigest()
    return {"works": len(jobs), "files_sha256": h.hexdigest(), "old_csv_sha256": csv_hash}


def _metadata(c: Creator, opts: BuildOptions, date: str, n: int, licenses: dict[int, tuple[str, str]]) -> None:
    flavour_note = "著作権の存続する作品を含む私的使用向け版。" if opts.include_copyrighted else ""
    if licenses:
        flavour_note += "著作権が存続していても、CC BY などの自由な利用許諾で公開された作品は収録している。"
    works_license = "Public Domain"
    if licenses:
        labels = sorted({label for _, label in licenses.values()})
        works_license += ", or " + ", ".join(labels) + " as stated in each work's colophon"
    meta = {
        "Name": opts.name,
        "Title": opts.title,
        "Description": "青空文庫の作品をテキストのみで収録した非公式のオフライン版",
        "LongDescription": (
            f"インターネットの電子図書館「青空文庫」で公開されている作品のうち {n:,} 作品を、"
            "Kiwix で読めるように一冊ずつ HTML にまとめた非公式の ZIM である。"
            "XHTML 版を UTF-8 に変換し、JIS X 0213 の外字画像を文字に置き換え、図版とバイナリ形式は省略した。"
            "作家別・作品別（五十音）・新着の索引、図書カード、全文検索、縦書き表示がある。"
            + flavour_note
            + "書誌データは青空文庫による CC BY 4.0。青空文庫の公式配布物ではない。"
        ),
        "Language": "jpn",
        "Creator": "青空文庫",
        "Publisher": opts.publisher,
        "Date": date,
        "Tags": "_category:other;_pictures:no;_videos:no;_details:yes;_ftindex:" + ("yes" if opts.fulltext else "no")
                + ";literature;japanese;public_domain",
        "Flavour": opts.flavour,
        "Source": "https://www.aozora.gr.jp/",
        "License": f"Works: {works_license}. Catalog data: CC BY 4.0 (Aozora Bunko).",
        "Scraper": f"aozora-zim {__version__}",
    }
    for key, value in meta.items():
        c.add_metadata(key, value)
