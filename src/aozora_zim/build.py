"""Assemble the ZIM from the mirror: select, convert, write, report."""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import html
import json
import multiprocessing
import os
import re
import shutil
import sys
import time
import unicodedata
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from libzim.writer import Creator, Hint, IndexData, Item, StringProvider

from . import __version__, fonts, legalcode, pages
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
from .convert import Converted, convert_work_html, decode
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
    fonts: bool = True  # embed the reading fonts (fonts.py)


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
        return {Hint.FRONT_ARTICLE: self.front, Hint.COMPRESS: not self.mimetype.startswith(("image/", "font/"))}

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


Job = tuple[int, list[tuple[str, str, str]]]  # work ID, and (kind, path, URL) of each file in the mirror, best first

_HEADING = re.compile(r'<(h1|h2|p) class="(title|subtitle)">(.*?)</\1>', re.S)
ANOTHER_WORK = 0.1  # bodies sharing fewer of their 4-grams than this are two different works


def plain_heading(s: str) -> str:
    """A title or subtitle as plain text, to compare: no readings, tags or spaces, NFKC."""
    s = re.sub(r"(?s)<rt>.*?</rt>|<rp>.*?</rp>", "", s)
    s = re.sub(r'<img[^>]*?alt="([^"]*)"[^>]*>', r"\1", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


def _heading(page: str) -> tuple[str, str]:
    found: dict[str, str] = {}
    end = page.find('class="main_text"')
    for _, cls, body in _HEADING.findall(page[: end if end >= 0 else 20000]):
        found.setdefault(cls, plain_heading(body))
    return found.get("title", ""), found.get("subtitle", "")


def _shingles(text: str) -> set[str]:
    text = re.sub(r"\s+", "", text)
    return {text[i : i + 4] for i in range(len(text) - 3)}


def _another_work(conv: Converted, path: str, url: str, index: tuple[str, str]) -> tuple[Converted, str] | None:
    """The XHTML page and the reason, when the text file holds another work and the XHTML file this one.

    The site has both kinds of mix-up: the XHTML file of 44764 holds another work, and the text file of
    52731 holds the text of 52743. The text stays unless its title or subtitle differs from the index, the
    XHTML's match the index, and the two bodies share almost nothing.
    """
    ours = _heading(conv.head_html)
    raw = Path(path).read_bytes()
    page, _, _ = decode(raw[:65536])
    theirs = _heading(page)
    if ours == index or theirs != index:
        return None
    official = convert_work_html(raw, url, _resolve)
    a, b = _shingles(conv.plain), _shingles(official.plain)
    if not a or not b or len(a & b) / len(a | b) >= ANOTHER_WORK:
        return None
    return official, f"textzip: holds another work: its header says {'／'.join(ours)}, the index {'／'.join(index)}"


def _convert(job: Job) -> tuple[int, str | None, Converted | None, str | None]:
    """The work read from the first of its files that converts, unless that is a text file that holds
    another work (see _another_work): (work ID, kind, result, errors and reasons on the way)."""
    wid, files = job
    errors = []
    for i, (kind, path, url) in enumerate(files):
        try:
            raw = Path(path).read_bytes()
            conv = convert_text_zip(raw, url, _resolve) if kind == "textzip" else convert_work_html(raw, url, _resolve)
        except Exception as exc:  # report, then try the next file
            errors.append(f"{kind}: {type(exc).__name__}: {exc}")
            continue
        index = _CTX.get("headings", {}).get(wid)
        later = [(p, u) for k, p, u in files[i + 1 :] if k == "xhtml"]
        if kind == "textzip" and index and later:
            try:
                swapped = _another_work(conv, *later[0], index)
            except Exception:  # the XHTML does not convert: keep the text
                swapped = None
            if swapped:
                return wid, "xhtml", swapped[0], "; ".join([*errors, swapped[1]])
        return wid, kind, conv, "; ".join(errors) or None
    return wid, None, None, "; ".join(errors) or "no file"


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
    state.close()
    # the fonts first: a download that fails stops the build before the long part
    font_files = fonts.fetch(opts.work_dir / "fonts") if opts.fonts else {}

    # 1. select ------------------------------------------------------------------
    counts: Counter[str] = Counter()
    included: dict[int, Work] = {}
    external: dict[int, Work] = {}
    licenses: dict[int, tuple[str, str]] = {}  # copyrighted works whose colophon grants a free license
    restricted: dict[int, str] = {}  # other copyrighted works, in a private build: their license label, if any
    jobs: list[Job] = []
    ids = sorted(catalog.works)
    if opts.only_persons:
        ids = [w for w in ids if any(c.person_id in opts.only_persons for c in catalog.works[w].credits)]
    for wid in ids:
        w = catalog.works[wid]
        forms = w.files()
        # what the mirror has: a work lacks a form when a fetch failed or a snapshot left it out (snapshot.py)
        present = [(kind, ref, mirror.path_for(ref.url)) for kind, ref in forms]
        present = [(kind, ref, path) for kind, ref, path in present if path.is_file()]
        if w.copyrighted:
            # a file the snapshot left out is not freely licensed
            found = work_license(present[0][0], present[0][2].read_bytes()) if present else None
            if found is not None and found[0] in FREE_LICENSES:
                licenses[wid] = found
            elif opts.include_copyrighted:
                restricted[wid] = found[1] if found else ""
            else:
                counts["copyrighted_excluded"] += 1
                continue
        if not forms:
            if opts.include_external and w.external_url():
                external[wid] = w
                counts["external"] += 1
            else:
                counts["no_text"] += 1
            continue
        if not present:
            counts["missing"] += 1
            continue
        if opts.limit is not None and len(included) >= opts.limit:
            counts["over_limit"] += 1
            continue
        included[wid] = w
        jobs.append((wid, [(kind, str(path), ref.url) for kind, ref, path in present]))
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
        "snapshot": catalog.snapshot_date(),
    }
    site = pages.Site(catalog, included, external, persons, person_extras, card_extras, build_date, about,
                      licenses=licenses, restricted=restricted,
                      fonts=[s.name for s in fonts.SOURCES] if opts.fonts else [],
                      legal=legalcode.pages_for({label for _, label in licenses.values()}
                                                | {label for label in restricted.values() if label}
                                                | {legalcode.CATALOG_LICENSE}))

    month = build_date[:7]
    if opts.name is None:
        opts.name = "aozorabunko_ja_sample" if opts.only_persons or opts.limit is not None else "aozorabunko_ja_all"
    out = opts.out_dir / f"{opts.name}_{opts.flavour}_{month}.zim"
    if opts.output is not None:  # a bare file name goes into the output directory
        out = opts.out_dir / opts.output if opts.output.parent == Path(".") else opts.output
    out.parent.mkdir(parents=True, exist_ok=True)
    _remove_outputs(out)
    print(f"{len(included)} works ({len(licenses)} of them under a free license), "
          f"{len(external)} external, {len(persons)} authors -> {out}", file=sys.stderr)

    # 2. write -------------------------------------------------------------------
    stats: Counter[str] = Counter()
    failures: list[tuple[int, str]] = []
    fallbacks: list[tuple[int, str]] = []  # works read from a later file: an earlier one failed or holds another work
    read_from: Counter[str] = Counter()  # the kind of file each page was made from
    colophon_mismatch: list[int] = []
    worker_ctx = {
        "listed": set(site.listed),
        "persons": set(persons),
        "headings": {wid: (plain_heading(w.title), plain_heading(w.subtitle or "")) for wid, w in included.items()},
        "by_file": {
            ref.basename: w.id for w in site.listed.values() for ref in (w.html, w.text) if ref.on_aozora and ref.basename
        },
    }
    try:
        with _native_stdout_to_stderr():
            font_sizes = _write(out, opts, site, jobs, worker_ctx, build_date, stats, failures, fallbacks,
                                read_from, colophon_mismatch, font_files)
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
        "fonts": font_sizes,
        "failures": failures,
        "read_from": dict(read_from),
        "fallbacks": fallbacks,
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
            print(f"  cannot remove {path}: {exc}", file=sys.stderr)


def _write(out: Path, opts: BuildOptions, site: pages.Site, jobs: list[Job],
           worker_ctx: dict[str, Any], build_date: str, stats: Counter[str], failures: list[tuple[int, str]],
           fallbacks: list[tuple[int, str]], read_from: Counter[str], colophon_mismatch: list[int],
           font_files: dict[str, Path]) -> dict[str, int]:
    """Write the ZIM. Returns the size of each embedded font."""
    catalog, included, external, persons = site.catalog, site.included, site.external, site.persons
    creator = Creator(str(out)).config_indexing(opts.fulltext, "jpn").config_nbworkers(max(2, opts.workers))
    used: set[str] = set()  # every character of every page, for the fonts

    def add_page(item: Page) -> None:
        used.update(item.content.decode("utf-8"))
        c.add_item(item)

    with creator as c:
        c.set_mainpath("index")
        c.add_illustration(illustration(48), 48)  # Illustration_48x48@1, required by openZIM
        c.add_illustration(illustration(96), 48, 48, 2.0)  # Illustration_48x48@2 for high-density screens
        _metadata(c, opts, build_date, len(included), site.licenses)
        reader_js = _asset("reader.js")
        c.add_item(Page("_/reader.js", "reader", reader_js, "application/javascript"))
        c.add_item(Page("_/icon.png", "icon", illustration(48), "image/png"))

        done = 0
        t0 = time.monotonic()
        # libzim's writer threads are running by now: a forked child could inherit a held lock and hang
        method = "forkserver" if "forkserver" in multiprocessing.get_all_start_methods() else "spawn"
        with ProcessPoolExecutor(max_workers=opts.workers, mp_context=multiprocessing.get_context(method),
                                 initializer=_init_worker, initargs=(worker_ctx,)) as pool:
            for wid, kind, conv, error in pool.map(_convert, jobs, chunksize=8):
                w = catalog.works[wid]
                done += 1
                if conv is None or kind is None:
                    failures.append((wid, error or "?"))
                    print(f"  conversion failed: {wid} {error}", file=sys.stderr)
                    add_page(Page(f"book/{wid}", site.page_title(w),
                                  pages.external_book_page(site, w, failed=True)))
                    continue
                if error:
                    fallbacks.append((wid, error))
                    print(f"  read from the {kind} instead: {wid} {error}", file=sys.stderr)
                read_from[kind] += 1
                stats.update(conv.stats)
                stats["legacy_html"] += conv.legacy
                ref = w.html if kind == "xhtml" else w.text
                if colophon_lag(ref.date, conv.colophon_dates) is not None:
                    colophon_mismatch.append(wid)
                html_page = pages.book_page(site, w, kind, conv)
                title = site.page_title(w)
                add_page(Page(f"book/{wid}", title, html_page, front=True,
                              index_text=f"{w.full_title}\n{site.byline(w)}\n{conv.plain}"))
                if done % 500 == 0:
                    rate = done / (time.monotonic() - t0)
                    print(f"  converted {done}/{len(jobs)} ({rate:.0f}/s)", file=sys.stderr)
        for w in external.values():
            add_page(Page(f"book/{w.id}", site.page_title(w), pages.external_book_page(site, w), front=True))
        for p in persons.values():
            if site.by_person.get(p.id):
                bio = site.person_extras.get(p.id, {}).get("fields", {}).get("人物について", {}).get("text", "")
                add_page(Page(f"person/{p.id}", p.compact_name, pages.person_page(site, p), front=True,
                              index_text=f"{p.compact_name}\n{p.yomi}\n{bio}"))
        for path, title, html_page in pages.author_row_pages(site):
            add_page(Page(path, title, html_page))
        for path, title, html_page in pages.title_letter_pages(site):
            add_page(Page(path, title, html_page))
        add_page(Page("new", "新着作品", pages.new_page(site)))
        site.about["counts"]["included"] = len(included) - len(failures)
        site.about["counts"]["failed"] = len(failures)
        add_page(Page("about", "この ZIM について", pages.about_page(site)))
        for label, path in site.legal.items():
            add_page(Page(path, f"{label} の全文", pages.legal_page(site, label)))
        add_page(Page("index", "青空文庫", pages.index_page(site)))
        style = _asset("style.css")
        sizes: dict[str, int] = {}
        if font_files:
            print("Cutting the fonts down to the characters of the pages...", file=sys.stderr)
            used.update(ch for ch in (reader_js + style).decode("utf-8") if ord(ch) > 0x7F)
            used.update(chr(i) for i in range(0x20, 0x7F))
            for role, data in fonts.subsets(font_files, used - {"\n", "\r", "\t"}, opts.work_dir / "fonts").items():
                c.add_item(Page(f"_/fonts/{role}.woff2", role, data, "font/woff2"))
                sizes[role] = len(data)
            c.add_item(Page("_/fonts/OFL.txt", "SIL Open Font License", fonts.license_text(), "text/plain"))
            style = fonts.font_face_css().encode("utf-8") + style
        c.add_item(Page("_/style.css", "style", style, "text/css"))
        print("Writing the ZIM (compression and full-text index)...", file=sys.stderr)
    return sizes


def _manifest(mirror: Mirror, jobs: list[Job]) -> dict[str, Any]:
    """One hash over every input file, so two builds can be compared quickly."""
    h = hashlib.sha256()
    for wid, files in sorted(jobs):
        for _, path, url in files:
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
            "オフラインで読めるようにまとめた非公式の ZIM である。図版は収録していない。"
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
        "License": f"Works: {works_license}. Catalog data: CC BY 4.0 (Aozora Bunko). "
                   + ("Fonts: Noto Serif JP, Noto Sans JP, SIL Open Font License 1.1. " if opts.fonts else "")
                   + "Pages and scripts: aozora-zim, MIT License.",
        "Scraper": f"aozora-zim {__version__}",
    }
    for key, value in meta.items():
        c.add_metadata(key, value)
