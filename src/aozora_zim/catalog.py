"""Parsers for Aozora index data: the extended CSV, whatsnew, top, person and card pages."""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import html
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .config import AOZORA_HOSTS


# --------------------------------------------------------------------------
# CSV model
# --------------------------------------------------------------------------
@dataclass
class FileRef:
    url: str
    date: str
    encoding: str
    charset: str
    revision: str

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

    @property
    def on_aozora(self) -> bool:
        return bool(self.url) and self.host in AOZORA_HOSTS

    @property
    def basename(self) -> str:
        return self.url.rsplit("/", 1)[-1] if self.url else ""


@dataclass
class Source:
    title: str
    publisher: str
    first_edition: str
    input_edition: str
    proof_edition: str
    parent_title: str
    parent_publisher: str
    parent_first_edition: str


@dataclass
class Person:
    id: int
    last: str
    first: str
    last_yomi: str
    first_yomi: str
    last_sort: str
    first_sort: str
    last_roman: str
    first_roman: str
    born: str
    died: str
    copyrighted: bool

    @property
    def display_name(self) -> str:
        """Aozora style: family and given name separated by a space."""
        return f"{self.last} {self.first}".strip()

    @property
    def compact_name(self) -> str:
        """Name for titles and search: no space between CJK names, a space otherwise."""
        if self.first and _is_cjk(self.last[-1:]) and _is_cjk(self.first[:1]):
            return self.last + self.first
        return self.display_name

    @property
    def yomi(self) -> str:
        return f"{self.last_yomi} {self.first_yomi}".strip()

    @property
    def roman(self) -> str:
        return ", ".join(p for p in (self.last_roman, self.first_roman) if p)

    @property
    def sort_key(self) -> tuple[str, str, int]:
        return (self.last_sort or self.last_yomi, self.first_sort or self.first_yomi, self.id)


@dataclass
class Credit:
    person_id: int
    role: str


@dataclass
class Work:
    id: int
    title: str
    title_yomi: str
    sort_yomi: str
    subtitle: str
    subtitle_yomi: str
    original_title: str
    first_appearance: str
    ndc: str
    kana_type: str
    copyrighted: bool
    published: str
    updated: str
    card_url: str
    inputter: str
    proofreader: str
    text: FileRef
    html: FileRef
    sources: list[Source] = field(default_factory=list)
    credits: list[Credit] = field(default_factory=list)

    @property
    def full_title(self) -> str:
        return f"{self.title}　{self.subtitle}" if self.subtitle else self.title

    def files(self) -> list[tuple[str, FileRef]]:
        """The files on Aozora the work can be read from, best first.

        The text file comes first: the text is what volunteers typed and proofread,
        and the XHTML is made from it by a program (t2hs.rb). The XHTML is read only
        when there is no text file, or when the text cannot be had or read. The text
        file is a zip as a rule; the kind is called "textzip" whatever its form (see
        aozoratext.read_text_file).
        """
        out = []
        if self.text.on_aozora and not self.text.url.lower().endswith((".html", ".htm")):
            out.append(("textzip", self.text))
        if self.html.on_aozora:
            out.append(("xhtml", self.html))
        return out

    def main_file(self) -> tuple[str, FileRef] | None:
        """The file to read the work from: the first of files()."""
        files = self.files()
        return files[0] if files else None

    def external_url(self) -> str | None:
        for ref in (self.html, self.text):
            if ref.url and not ref.on_aozora:
                return ref.url
        return None

    def diff_fields(self) -> dict[str, object]:
        """Fields compared between runs. Order-insensitive where the CSV is not stable."""
        return {
            "meta": [self.title, self.title_yomi, self.subtitle, self.original_title,
                     self.first_appearance, self.ndc, self.kana_type, self.updated],
            "copyrighted": self.copyrighted,
            "credits": sorted((c.person_id, c.role) for c in self.credits),
            "html": [self.html.url, self.html.date, self.html.revision],
            "text": [self.text.url, self.text.date, self.text.revision],
            "sources": [[s.title, s.publisher] for s in self.sources],
        }

    def fingerprint(self) -> str:
        blob = json.dumps(self.diff_fields(), ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()[:16]


@dataclass
class Catalog:
    works: dict[int, Work]
    persons: dict[int, Person]

    def works_by_person(self) -> dict[int, list[tuple[Work, str]]]:
        out: dict[int, list[tuple[Work, str]]] = {}
        for w in self.works.values():
            for c in w.credits:
                out.setdefault(c.person_id, []).append((w, c.role))
        return out

    def snapshot_date(self) -> str:
        return max((w.published for w in self.works.values()), default="")


def _is_cjk(ch: str) -> bool:
    if not ch:
        return False
    o = ord(ch)
    return 0x3400 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0x20000 <= o <= 0x3FFFF or ch in "々〆ヶ"


def _date(value: str) -> str:
    # The renewal CSV writes "2026-06-18 11:00:00 +0900"; keep the date part only.
    return value.strip()[:10]


def _ndc(value: str) -> str:
    value = value.strip()
    if value and not value.startswith("NDC"):
        return f"NDC {value}"
    return value


def read_csv_zip(data: bytes) -> list[dict[str, str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
        text = zf.read(name).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(text, newline="")))


def parse_catalog(rows: list[dict[str, str]]) -> Catalog:
    works: dict[int, Work] = {}
    persons: dict[int, Person] = {}
    for r in rows:
        wid = int(r["作品ID"])
        pid = int(r["人物ID"])
        if pid not in persons:
            persons[pid] = Person(
                id=pid,
                last=r["姓"].strip(),
                first=r["名"].strip(),
                last_yomi=r["姓読み"].strip(),
                first_yomi=r["名読み"].strip(),
                last_sort=r["姓読みソート用"].strip(),
                first_sort=r["名読みソート用"].strip(),
                last_roman=r["姓ローマ字"].strip(),
                first_roman=r["名ローマ字"].strip(),
                born=r["生年月日"].strip(),
                died=r["没年月日"].strip(),
                copyrighted=r["人物著作権フラグ"].strip() == "あり",
            )
        w = works.get(wid)
        if w is None:
            sources = []
            for i in (1, 2):
                if r[f"底本名{i}"].strip():
                    sources.append(Source(
                        title=r[f"底本名{i}"].strip(),
                        publisher=r[f"底本出版社名{i}"].strip(),
                        first_edition=r[f"底本初版発行年{i}"].strip(),
                        input_edition=r[f"入力に使用した版{i}"].strip(),
                        proof_edition=r[f"校正に使用した版{i}"].strip(),
                        parent_title=r[f"底本の親本名{i}"].strip(),
                        parent_publisher=r[f"底本の親本出版社名{i}"].strip(),
                        parent_first_edition=r[f"底本の親本初版発行年{i}"].strip(),
                    ))
            w = Work(
                id=wid,
                title=r["作品名"].strip(),
                title_yomi=r["作品名読み"].strip(),
                sort_yomi=r["ソート用読み"].strip(),
                subtitle=r["副題"].strip(),
                subtitle_yomi=r["副題読み"].strip(),
                original_title=r["原題"].strip(),
                first_appearance=r["初出"].strip(),
                ndc=_ndc(r["分類番号"]),
                kana_type=r["文字遣い種別"].strip(),
                copyrighted=r["作品著作権フラグ"].strip() == "あり",
                published=_date(r["公開日"]),
                updated=_date(r["最終更新日"]),
                card_url=r["図書カードURL"].strip(),
                inputter=r["入力者"].strip(),
                proofreader=r["校正者"].strip(),
                text=FileRef(
                    url=r["テキストファイルURL"].strip(),
                    date=_date(r["テキストファイル最終更新日"]),
                    encoding=r["テキストファイル符号化方式"].strip(),
                    charset=r["テキストファイル文字集合"].strip(),
                    revision=r["テキストファイル修正回数"].strip(),
                ),
                html=FileRef(
                    url=r["XHTML/HTMLファイルURL"].strip(),
                    date=_date(r["XHTML/HTMLファイル最終更新日"]),
                    encoding=r["XHTML/HTMLファイル符号化方式"].strip(),
                    charset=r["XHTML/HTMLファイル文字集合"].strip(),
                    revision=r["XHTML/HTMLファイル修正回数"].strip(),
                ),
                sources=sources,
            )
            works[wid] = w
        credit = Credit(pid, r["役割フラグ"].strip())
        if credit not in w.credits:
            w.credits.append(credit)
    return Catalog(works=works, persons=persons)


# --------------------------------------------------------------------------
# HTML index pages
# --------------------------------------------------------------------------
@dataclass
class WhatsNew:
    date: str
    person_id: int
    work_id: int
    title: str


_WHATSNEW_ROW = re.compile(
    r"<td[^>]*>\s*(?:<font[^>]*>)?\s*(\d{4}-\d{2}-\d{2})\s*(?:</font>)?\s*</td>\s*"
    r"<td[^>]*>\s*<a href=\"[^\"]*cards/(\d+)/card(\d+)\.html\">\s*(.*?)\s*</a>",
    re.S,
)


def parse_whatsnew(text: str) -> list[WhatsNew]:
    return [
        WhatsNew(m[1], int(m[2]), int(m[3]), html.unescape(re.sub(r"<[^>]+>", "", m[4])).strip())
        for m in _WHATSNEW_ROW.finditer(text)
    ]


@dataclass
class TopInfo:
    total: int | None
    public_domain: int | None
    copyrighted: int | None
    latest: str


_COUNT = re.compile(r"収録作品数：\s*(\d+)\s*（著作権なし：\s*(\d+)、\s*著作権あり：\s*(\d+)）")


def parse_top(text: str) -> TopInfo:
    m = _COUNT.search(text)
    latest = ""
    i = text.find("最新公開作品")
    if i >= 0:
        snippet = html.unescape(re.sub(r"<[^>]+>", " ", text[i : i + 600]))
        snippet = re.sub(r"\s+", " ", snippet)
        d = re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}月\d{1,2}日", snippet)
        latest = d.group(0) if d else ""
    return TopInfo(
        total=int(m[1]) if m else None,
        public_domain=int(m[2]) if m else None,
        copyrighted=int(m[3]) if m else None,
        latest=latest,
    )


_HEADER_CELL = re.compile(r'<td class="header">\s*(.*?)\s*</td>\s*<td[^>]*>(.*?)</td>', re.S)
_WIKI_LINK = re.compile(r'<a href="(https?://ja\.wikipedia\.org/wiki/[^"]+)"[^>]*>([^<]+)</a>')


def _cell_text(fragment: str) -> str:
    fragment = re.sub(r"(?i)<br\s*/?>", "\n", fragment)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    lines = [ln.strip() for ln in html.unescape(fragment).splitlines()]
    return "\n".join(ln for ln in lines if ln)


def parse_header_table(text: str) -> dict[str, dict[str, str]]:
    """Read ``<td class="header">label：</td><td>value</td>`` rows (person and card pages).

    Returns label -> {"text": ..., "wikipedia": url, "wikipedia_title": ...}.
    The Wikipedia icon link Aozora appends to some cells becomes a separate field.
    """
    out: dict[str, dict[str, str]] = {}
    for label, value in _HEADER_CELL.findall(text):
        label = re.sub(r"<[^>]+>", "", label).strip().rstrip("：:")
        entry: dict[str, str] = {}
        parts = re.split(r'(?i)(?:<br\s*/?>\s*)?<a href="https?://ja\.wikipedia\.org/?"', value, maxsplit=1)
        entry["text"] = _cell_text(parts[0])
        if len(parts) > 1:
            wm = _WIKI_LINK.search(parts[1])
            if wm:
                entry["wikipedia"] = html.unescape(wm[1])
                entry["wikipedia_title"] = html.unescape(wm[2])
        if label not in out:  # card pages repeat labels per person; keep the first
            out[label] = entry
    return out


_PERSON_WORK = re.compile(r'<li><a href="\.\./cards/\d+/card(\d+)\.html">')


def parse_person_page(text: str) -> dict[str, object]:
    """Person page: bio fields plus the work IDs listed as 公開中."""
    fields = parse_header_table(text)
    published: list[int] = []
    start = text.find('name="sakuhin_list_1"')
    end = text.find('name="sakuhin_list_2"')
    if start >= 0:
        section = text[start : end if end > start else None]
        published = [int(x) for x in _PERSON_WORK.findall(section)]
    return {"fields": fields, "published_work_ids": published}


_DOWNLOAD_ROW = re.compile(
    r"<tr[^>]*>\s*<td[^>]*>(?:<[^>]+>)*([^<]+?)(?:<[^>]+>)*</td>\s*<td[^>]*>([^<]*)</td>\s*"
    r"<td[^>]*><a href=\"([^\"]+)\">[^<]*</a></td>\s*<td[^>]*>([^<]*)</td>\s*<td[^>]*>([^<]*)</td>\s*"
    r"<td[^>]*>([^<]*)</td>\s*<td[^>]*>([^<]*)</td>",
    re.S,
)


def parse_card_page(text: str) -> dict[str, object]:
    """Card page: work notes (作品について, 備考) and the download table."""
    fields = parse_header_table(text)
    files = []
    start = text.find('name="download"')
    if start >= 0:
        for m in _DOWNLOAD_ROW.finditer(text, start):
            files.append({
                "kind": m[1].strip(), "compression": m[2].strip(), "href": m[3].strip(),
                "charset": m[4].strip(), "size": m[5].strip(), "first": m[6].strip(), "last": m[7].strip(),
            })
    return {"fields": fields, "files": files}


# --------------------------------------------------------------------------
# Colophon dates inside a work file
# --------------------------------------------------------------------------
_COLOPHON_DATE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日(作成|修正|公開)")


def _colophon(text: str) -> str:
    """The end of a work file, from its last 底本： on (the whole tail if there is none)."""
    tail = text[-20000:]
    i = tail.rfind("底本：")
    return tail[i:] if i >= 0 else tail


def colophon_dates(text: str) -> list[str]:
    """Dates such as ``2019年1月21日修正`` in the file's colophon, as YYYY-MM-DD, in file order."""
    return [f"{y}-{int(m):02d}-{int(d):02d}" for y, m, d, _ in _COLOPHON_DATE.findall(_colophon(text))]


# Licenses that let anyone copy and redistribute, also commercially, with
# attribution: enough for a ZIM that others may mirror. NC and ND are left out.
FREE_LICENSES = {"by", "by-sa", "cc0"}
# The jurisdiction is a path segment of its own: .../by/2.1/jp/, not the "de" of .../by/4.0/deed.ja.
_CC_URL = re.compile(
    r"creativecommons\.org/(?:licenses/([a-z-]+)/(\d\.\d)(?:/([a-z]{2})(?![a-z]))?|publicdomain/zero/1\.0)", re.I
)
_CC_NAME = re.compile(
    r"クリエイティブ・?コモンズ[\s　「]*(表示(?:[\s　\-－‐・]*(?:非営利|継承|改変禁止))*)(?:[\s　]*(\d\.\d))?(?:[\s　]*(日本))?"
)
_CC_PARTS = {"非営利": "nc", "改変禁止": "nd", "継承": "sa"}


def cc_license(text: str) -> tuple[str, str] | None:
    """(code, label) of a Creative Commons license stated in the colophon, e.g. ("by", "CC BY 2.1 JP")."""
    tail = _colophon(text)
    m = _CC_URL.search(tail)
    if m and not m[1]:
        return "cc0", "CC0 1.0"
    if m:
        code = m[1].lower()
        label = " ".join(["CC", code.upper(), m[2], *([m[3].upper()] if m[3] else [])])
        return code, label
    m = _CC_NAME.search(tail)
    if m:
        parts = [p for word, p in _CC_PARTS.items() if word in m[1]]
        code = "-".join(["by", *sorted(parts, key=["nc", "sa", "nd"].index)])
        return code, " ".join(["CC", code.upper(), *([m[2]] if m[2] else []), *(["JP"] if m[3] else [])])
    return None


# A file is usually made (作成) or revised a few days to a few weeks before it goes
# up: 56 of 59 differences in a sample of 441 files were 1–27 days.
COLOPHON_LAG_DAYS = 31


def colophon_lag(file_date: str | None, dates: list[str]) -> int | None:
    """Days from the newest colophon date to the CSV file date, if that is not 0–31 days.

    None means the two agree, or there is nothing to compare. A negative value
    means the colophon is newer than the file date, which is never expected.
    """
    if not file_date or not dates:
        return None
    try:
        lag = (dt.date.fromisoformat(file_date) - dt.date.fromisoformat(max(dates))).days
    except ValueError:
        return None
    return None if 0 <= lag <= COLOPHON_LAG_DAYS else lag
