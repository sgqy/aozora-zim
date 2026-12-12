"""HTML for every page in the ZIM: navigation pages and the per-work reading page."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from html import escape

from importlib import resources

from . import __version__, chunks, kana, legalcode
from .catalog import Catalog, Person, Work
from .config import HOMEPAGE
from .convert import COLOPHON_ID, Converted

ROLE_ORDER = ["著者", "翻訳者", "編者", "校訂者", "その他"]


def esc(text: str) -> str:
    return escape(text or "", quote=True)


@dataclass
class Site:
    catalog: Catalog
    included: dict[int, Work]  # readable text inside the ZIM
    external: dict[int, Work]  # listed, but the text is on another website
    persons: dict[int, Person]
    person_extras: dict[int, dict] = field(default_factory=dict)
    card_extras: dict[int, dict] = field(default_factory=dict)
    build_date: str = ""
    about: dict = field(default_factory=dict)
    # copyrighted works under a free license: (code, label), e.g. ("by", "CC BY 2.1 JP")
    licenses: dict[int, tuple[str, str]] = field(default_factory=dict)
    # other copyrighted works, only in a private build: their license label ("" when they have none)
    restricted: dict[int, str] = field(default_factory=dict)
    # the fonts the build embeds, by name (fonts.py); none when it leaves them out
    fonts: list[str] = field(default_factory=list)
    # the full text of a licence, by its label: the path of its page ("license/by-2.1-jp")
    legal: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.listed: dict[int, Work] = {**self.included, **self.external}
        self.by_person: dict[int, list[tuple[Work, str]]] = defaultdict(list)
        for w in sorted(self.listed.values(), key=lambda w: (w.sort_yomi, w.id)):
            for c in w.credits:
                if c.person_id in self.persons:
                    self.by_person[c.person_id].append((w, c.role))
        # Works that share title and authors (422 groups in the whole catalog) get a note
        # in their page title: the kana usage, and the card number when that is shared too.
        same: dict[tuple[str, str], list[Work]] = defaultdict(list)
        for w in self.listed.values():
            same[(w.full_title, self.byline(w))].append(w)
        self.title_notes: dict[int, str] = {}
        for group in same.values():
            if len(group) < 2:
                continue
            kinds = Counter(w.kana_type for w in group)
            for w in group:
                parts = [w.kana_type] if w.kana_type else []
                if kinds[w.kana_type] > 1:
                    parts.append(f"No.{w.id}")
                self.title_notes[w.id] = "、".join(parts)

    def authors_of(self, w: Work) -> list[Person]:
        return [self.persons[c.person_id] for c in w.credits if c.role == "著者" and c.person_id in self.persons]

    def byline(self, w: Work) -> str:
        names = [p.compact_name for p in self.authors_of(w)]
        if not names:
            names = [self.persons[c.person_id].compact_name for c in w.credits if c.person_id in self.persons]
        return "・".join(names)

    def page_title(self, w: Work) -> str:
        """Title of a work's page, as search results and bookmarks show it."""
        inner = "、".join(x for x in (self.byline(w), self.title_notes.get(w.id)) if x)
        return f"{w.full_title}（{inner}）" if inner else w.full_title

    def rights(self, w: Work) -> str:
        """How freely the text may be used, which sets the page colours (see docs/reading.md):
        "" for the public domain and CC0, "by" for CC BY and CC BY-SA (attribution needed),
        "private" for other copyrighted works, which only a private build carries."""
        if w.id in self.licenses:
            return "" if self.licenses[w.id][0] == "cc0" else "by"
        return "private" if w.id in self.restricted else ""

    def rights_tag(self, w: Work) -> str:
        """The short mark of a work that is not free of conditions, for lists and the header."""
        kind = self.rights(w)
        if kind == "by":
            return "CC " + self.licenses[w.id][0].upper()
        return "著作権あり" if kind == "private" else ""


# --------------------------------------------------------------------------
# layout
# --------------------------------------------------------------------------
def ext_link(url: str, text: str | None = None) -> str:
    """A link out of the ZIM, marked as such: offline it leads nowhere."""
    return f'<a href="{esc(url)}" rel="external">{esc(url if text is None else text)}</a>'


def layout(title: str, body: str, depth: int, body_class: str = "") -> str:
    up = "../" * depth
    return (
        '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        # the window is painted dark from the start when the reader is dark
        '<meta name="color-scheme" content="light dark">'
        f"<title>{esc(title)}</title>"
        f'<link rel="icon" href="{up}_/icon.png" type="image/png">'
        f'<link rel="stylesheet" href="{up}_/style.css">'
        # Not deferred: it sets the reader's classes before the page is drawn (see reader.js).
        f'<script src="{up}_/reader.js"></script>'
        # lang again on <body>: Kiwix JS in restricted mode drops the attributes of <html>.
        f'</head><body lang="ja" class="{body_class}">{body}</body></html>'
    )


MAIN_ID = "az-main"  # the main content of every page, where the skip link goes


def site_header(depth: int, crumbs: list[tuple[str, str | None]] = (), badge: str = "") -> str:
    """The header of every page. Both <nav> carry role="navigation" as well: Kiwix for Android
    leaves out of its read-aloud only what has that attribute, not <nav> as such."""
    up = "../" * depth
    trail = "".join(
        f' <span class="sep">›</span> <a href="{href}">{esc(label)}</a>' if href else f' <span class="sep">›</span> <span>{esc(label)}</span>'
        for label, href in crumbs
    )
    mark = f' <span class="rights-badge">{esc(badge)}</span>' if badge else ""
    nav = (
        f'<nav class="global" role="navigation" aria-label="索引"><a href="{up}authors/a">作家別</a>'
        f'<a href="{up}titles/a">作品別</a><a href="{up}new">新着</a><a href="{up}about">この ZIM について</a></nav>'
    )
    return (
        f'<header class="site"><nav class="crumbs" role="navigation" aria-label="現在地">'
        f'<a class="skip" href="#{MAIN_ID}">本文へ移動</a><a href="{up}index" class="home">青空文庫</a>{trail}{mark}</nav>'
        f"{nav}</header>"
    )


def work_item(site: Site, w: Work, depth: int, with_author: bool = False, role: str | None = None) -> str:
    up = "../" * depth
    parts = [f'<a href="{up}book/{w.id}">{esc(w.title)}</a>']
    if w.subtitle:
        parts.append(f'<span class="sub">{esc(w.subtitle)}</span>')
    if with_author:
        parts.append(f'<span class="by">{esc(site.byline(w))}</span>')
    tags = [(w.kana_type, "")] if w.kana_type else []
    if role and role != "著者":
        tags.append((role, ""))
    if w.id in site.external:
        tags.append(("外部サイト", " ext"))
    if site.rights_tag(w):
        tags.append((site.rights_tag(w), f" lic-{site.rights(w)}"))
    parts.append("".join(f'<span class="tag{cls}">{esc(t)}</span>' for t, cls in tags))
    return "<li>" + " ".join(parts) + "</li>"


def person_link(site: Site, pid: int, depth: int) -> str:
    p = site.catalog.persons.get(pid)
    if p is None:
        return ""
    if pid in site.persons:
        return f'<a href="{"../" * depth}person/{pid}">{esc(p.display_name)}</a>'
    return esc(p.display_name)


# --------------------------------------------------------------------------
# navigation pages
# --------------------------------------------------------------------------
def _row_grid(depth: int) -> str:
    up = "../" * depth
    cells = [f'<a href="{up}authors/{slug}">{label}</a>' for slug, label, _ in kana.ROWS]
    cells.append(f'<a href="{up}authors/{kana.OTHER[0]}">{kana.OTHER[1]}</a>')
    return '<div class="grid rows">' + "".join(cells) + "</div>"


def _letter_grid(depth: int) -> str:
    up = "../" * depth
    cells = [f'<a href="{up}titles/{kana.LETTER_SLUGS[ch]}">{ch}</a>' for ch in kana.LETTERS]
    cells.append(f'<a href="{up}titles/{kana.OTHER[0]}">{kana.OTHER[1]}</a>')
    return '<div class="grid letters">' + "".join(cells) + "</div>"


def index_page(site: Site) -> str:
    latest = sorted(site.listed.values(), key=lambda w: (w.published, w.id), reverse=True)[:20]
    a = site.about
    body = site_header(0) + f"""
<main id="{MAIN_ID}" class="home">
<h1>青空文庫 <small>オフライン版（非公式）</small></h1>
<p class="lead">著作権の切れた日本語の作品を中心に、青空文庫で公開されている
{len(site.included):,} 作品（作家 {len(site.persons):,} 人）をテキストで収録している。{_as_of(a)}</p>
<p class="hint">作品名や作家名、本文の語句は、閲覧アプリの検索で探せる。</p>
<p class="en" lang="en">Japanese literature from Aozora Bunko, for reading offline. <a href="about#en">About this ZIM in English</a></p>
<section><h2>作家別</h2>{_row_grid(0)}</section>
<section><h2>作品別</h2>{_letter_grid(0)}</section>
<section><h2>新着</h2><ol class="works">{"".join(work_item(site, w, 0, with_author=True) for w in latest)}</ol>
<p class="more"><a href="new">新着をもっと見る</a></p></section>
</main>{footer(0)}"""
    return layout("青空文庫（オフライン版）", body, 0, "home")


def _as_of(about: dict) -> str:
    return f"{esc(about['snapshot'])} までに公開された作品が対象である。" if about.get("snapshot") else ""


def footer(depth: int) -> str:
    up = "../" * depth
    return (
        '<footer class="site"><p>作品ファイルと書誌データの出典：'
        f'{ext_link("https://www.aozora.gr.jp/", "青空文庫")}。この ZIM は青空文庫の公式配布物ではない。'
        f'<a href="{up}about">詳しく</a></p></footer>'
    )


def new_page(site: Site, n: int = 300) -> str:
    latest = sorted(site.listed.values(), key=lambda w: (w.published, w.id), reverse=True)[:n]
    items = []
    current = None
    for w in latest:
        if w.published != current:
            if current is not None:
                items.append("</ol>")
            current = w.published
            items.append(f'<h3>{esc(current)}</h3><ol class="works">')
        items.append(work_item(site, w, 0, with_author=True))
    items.append("</ol>")
    body = site_header(0, [("新着", None)]) + f'<main id="{MAIN_ID}"><h1>新着作品</h1><p>公開日の新しい順に {len(latest)} 作品。</p>{"".join(items)}</main>' + footer(0)
    return layout("新着作品", body, 0)


def author_row_pages(site: Site) -> Iterator[tuple[str, str, str]]:
    groups: dict[str, list[Person]] = defaultdict(list)
    for p in site.persons.values():
        if site.by_person.get(p.id):
            groups[kana.row_of(p.last_sort or p.last_yomi)[0]].append(p)
    labels = {slug: label for slug, label, _ in kana.ROWS} | {kana.OTHER[0]: kana.OTHER[1]}
    for slug, label in labels.items():
        people = sorted(groups.get(slug, []), key=lambda p: p.sort_key)
        items = "".join(
            f'<li><a href="../person/{p.id}">{esc(p.display_name)}</a> <span class="yomi">{esc(p.yomi)}</span>'
            f' <span class="count">{len(site.by_person[p.id])}</span></li>'
            for p in people
        )
        body = (
            site_header(1, [("作家別", None), (label, None)])
            + f'<main id="{MAIN_ID}"><h1>作家別：{esc(label)}</h1>{_row_grid(1)}<p>{len(people)} 人</p><ul class="people">{items}</ul></main>'
            + footer(1)
        )
        yield f"authors/{slug}", f"作家別：{label}", layout(f"作家別：{label}", body, 1)


def title_letter_pages(site: Site) -> Iterator[tuple[str, str, str]]:
    groups: dict[str, list[Work]] = defaultdict(list)
    labels: dict[str, str] = {}
    for w in site.listed.values():
        slug, label = kana.letter_slug(w.sort_yomi or w.title_yomi)
        groups[slug].append(w)
        labels[slug] = label
    order = [kana.LETTER_SLUGS[ch] for ch in kana.LETTERS] + [kana.OTHER[0]]
    names = {kana.LETTER_SLUGS[ch]: ch for ch in kana.LETTERS} | {kana.OTHER[0]: kana.OTHER[1]}
    for slug in order:
        works = sorted(groups.get(slug, []), key=lambda w: (w.sort_yomi, w.id))
        label = names[slug]
        items = "".join(work_item(site, w, 1, with_author=True) for w in works)
        body = (
            site_header(1, [("作品別", None), (label, None)])
            + f'<main id="{MAIN_ID}"><h1>作品別：{esc(label)}</h1>{_letter_grid(1)}<p>{len(works)} 作品</p><ol class="works">{items}</ol></main>'
            + footer(1)
        )
        yield f"titles/{slug}", f"作品別：{label}", layout(f"作品別：{label}", body, 1)


def person_page(site: Site, p: Person) -> str:
    extra = site.person_extras.get(p.id, {}).get("fields", {})
    rows = [("読み", p.yomi), ("ローマ字", p.roman), ("生年", p.born), ("没年", p.died)]
    table = "".join(f'<tr><th scope="row">{k}</th><td>{esc(v)}</td></tr>' for k, v in rows if v)
    bio = extra.get("人物について", {})
    bio_html = ""
    if bio.get("text"):
        bio_html = '<div class="bio">' + "".join(f"<p>{esc(line)}</p>" for line in bio["text"].splitlines()) + "</div>"
    if bio.get("wikipedia"):
        bio_html += f'<p class="ext-link">Wikipedia：{ext_link(bio["wikipedia"], bio.get("wikipedia_title", ""))}</p>'
    sections = []
    works = site.by_person.get(p.id, [])
    for role in ROLE_ORDER + sorted({r for _, r in works} - set(ROLE_ORDER)):
        items = [work_item(site, w, 1) for w, r in works if r == role]
        if items:
            heading = "作品" if role == "著者" else f"{role}として"
            sections.append(f'<h2>{esc(heading)}（{len(items)}）</h2><ol class="works">{"".join(items)}</ol>')
    body = (
        site_header(1, [(p.display_name, None)])
        + f'<main id="{MAIN_ID}" class="person"><h1>{esc(p.display_name)}</h1><table class="facts">{table}</table>{bio_html}{"".join(sections)}'
        + f'<p class="online">オンライン：{ext_link(f"https://www.aozora.gr.jp/index_pages/person{p.id}.html", "青空文庫の作家別作品リスト")}</p></main>'
        + footer(1)
    )
    return layout(p.compact_name, body, 1, "person")


# --------------------------------------------------------------------------
# the reading page
# --------------------------------------------------------------------------
def _card_rows(site: Site, w: Work) -> str:
    rows: list[tuple[str, str]] = []
    rows.append(("作品名", f'{esc(w.title)}<span class="yomi">{esc(w.title_yomi)}</span>'))
    if w.subtitle:
        rows.append(("副題", f'{esc(w.subtitle)}<span class="yomi">{esc(w.subtitle_yomi)}</span>'))
    if w.original_title:
        rows.append(("原題", esc(w.original_title)))
    by_role: dict[str, list[str]] = defaultdict(list)
    for c in w.credits:
        by_role[c.role].append(person_link(site, c.person_id, 1))
    for role in ROLE_ORDER + sorted(set(by_role) - set(ROLE_ORDER)):
        if by_role.get(role):
            rows.append((role, "、".join(by_role[role])))
    if w.first_appearance:
        rows.append(("初出", esc(w.first_appearance)))
    if w.ndc:
        rows.append(("分類", esc(w.ndc)))
    rows.append(("文字遣い種別", esc(w.kana_type)))
    extra = site.card_extras.get(w.id, {}).get("fields", {})
    for label in ("作品について", "備考"):
        text = extra.get(label, {}).get("text")
        if text:
            rows.append((label, "<br>".join(esc(t) for t in text.splitlines())))
    for i, s in enumerate(w.sources, 1):
        lines = [f"{esc(s.title)}（{esc(s.publisher)}）" if s.publisher else esc(s.title)]
        for k, v in (("初版発行日", s.first_edition), ("入力に使用", s.input_edition), ("校正に使用", s.proof_edition)):
            if v:
                lines.append(f"{k}：{esc(v)}")
        if s.parent_title:
            parent = f"底本の親本：{esc(s.parent_title)}"
            if s.parent_publisher:
                parent += f"（{esc(s.parent_publisher)}）"
            if s.parent_first_edition:
                parent += f"　{esc(s.parent_first_edition)}"
            lines.append(parent)
        rows.append((f"底本{i}" if len(w.sources) > 1 else "底本", "<br>".join(lines)))
    if w.inputter:
        rows.append(("入力", esc(w.inputter)))
    if w.proofreader:
        rows.append(("校正", esc(w.proofreader)))
    rows.append(("公開日", esc(w.published)))
    rows.append(("最終更新日", esc(w.updated)))
    if w.id in site.licenses:
        code, label = site.licenses[w.id]
        rights = (f"あり（著作権者が {esc(label)} で権利を放棄している）" if code == "cc0"
                  else f"あり（{esc(label)} で公開。条件は底本情報の注記を参照）")
    elif w.id in site.restricted:
        label = site.restricted[w.id]
        rights = f"あり（{esc(label)}。この ZIM には私的使用のために収録した）" if label else "あり（私的使用の範囲でのみ利用できる）"
    else:
        rights = "あり（著作権者の許諾の範囲で利用できる）" if w.copyrighted else "なし"
    rows.append(("著作権", rights))
    rows.append(("図書カード", ext_link(w.card_url)))
    return "".join(f'<tr><th scope="row">{k}</th><td>{v}</td></tr>' for k, v in rows)


def _toc_html(toc: list[tuple[int, str, str]]) -> str:
    if len(toc) < 2:
        return ""
    items = "".join(f'<li class="lv{lv}"><a href="#{esc(anchor)}">{esc(text)}</a></li>' for lv, anchor, text in toc)
    return (f'<nav class="toc" role="navigation" aria-label="目次"><details><summary>目次（{len(toc)}）</summary>'
            f"<ol>{items}</ol></details></nav>")


def conversion_note(w: Work, kind: str) -> str:
    """Where the page comes from. Only what a reader can see or use: the file and its date."""
    ref = w.html if kind == "xhtml" else w.text
    date = f"（最終更新日 {esc(ref.date)}）" if ref.date else ""
    what = "XHTML ファイル" if kind == "xhtml" else "テキストファイル"
    return (f'<aside class="conversion"><h2>この版について</h2>'
            f"<p>青空文庫の{what} {ext_link(ref.url, ref.basename)}{date} から作った。"
            "注記の一部は、元のファイルの書き方のまま表示している。</p></aside>")


_LICENSE_NAMES = {"by": "表示", "by-sa": "表示-継承"}


def rights_note(site: Site, w: Work, colophon: bool = True) -> str:
    """The terms of a work that is not free to use as one likes, right under its title, so that
    nobody has to scroll to the colophon for them. Works in the public domain or under CC0 get
    none: their pages keep the plain colours (docs/reading.md)."""
    rights = site.rights(w)
    if not rights:
        return ""
    label = site.licenses[w.id][1] if rights == "by" else site.restricted[w.id]
    links = [f'<a href="../{esc(site.legal[label])}">ライセンスの全文</a>'] if label in site.legal else []
    if colophon:
        links.append(f'<a href="#{COLOPHON_ID}">底本情報の注記</a>')
    if rights == "by":
        code = site.licenses[w.id][0]
        terms = ("著作者などを表示し、改変したものを同じライセンスで公開すれば" if code == "by-sa"
                 else "著作者などを表示すれば")
        text = f"著作権が存続する作品だが、このライセンス（{_LICENSE_NAMES[code]}）で公開されている。{terms}、複製・再配布・改変ができる。"
    else:
        if label:
            text = "著作権が存続する作品。この ZIM には私的使用のために収録した。再配布するときは、このライセンスの条件に従うこと。"
        else:
            label = "著作権あり"
            text = "私的使用のために収録した作品。私的使用の範囲を越えて複製・再配布してはならない。"
            links = []
    tail = f"（{'・'.join(links)}）" if links else ""
    return f'<p class="rights" role="note"><strong>{esc(label)}</strong> {text}{tail}</p>'


def book_page(site: Site, w: Work, kind: str, conv: Converted) -> str:
    authors = site.authors_of(w)
    crumbs = [(p.display_name, f"../person/{p.id}") for p in authors[:2]] + [(w.title, None)]
    rights = site.rights(w)
    body = (
        site_header(1, crumbs, badge=site.rights_tag(w))
        + f'<article class="book" id="{MAIN_ID}" role="main">'
        + (conv.head_html or f'<div class="metadata"><h1 class="title">{esc(w.title)}</h1></div>')
        + rights_note(site, w, f'id="{COLOPHON_ID}"' in conv.colophon_html)
        + _toc_html(conv.toc)
        + chunks.chunk_text(conv.body_html)
        + conv.colophon_html
        + conv.notes_html
        + f'<details class="card"><summary>図書カード</summary><table class="card">{_card_rows(site, w)}</table></details>'
        + conversion_note(w, kind)
        + "</article>"
        + footer(1)
    )
    return layout(site.page_title(w), body, 1, "reading" + (f" lic-{rights}" if rights else ""))


def external_book_page(site: Site, w: Work, failed: bool = False) -> str:
    authors = site.authors_of(w)
    crumbs = [(p.display_name, f"../person/{p.id}") for p in authors[:2]] + [(w.title, None)]
    if failed:
        url = (w.html.url if w.html.on_aozora else "") or w.card_url  # the XHTML can be read in a browser
        why = "この作品はファイルの変換に失敗したため、本文を収録できなかった。"
    else:
        url = w.external_url() or w.card_url
        why = "この作品の本文は青空文庫の外部のサイトで公開されているため、この ZIM には収録していない。"
    body = (
        site_header(1, crumbs)
        + f'<article class="book external" id="{MAIN_ID}" role="main"><div class="metadata"><h1 class="title">{esc(w.full_title)}</h1>'
        + f'<p class="author">{esc(site.byline(w))}</p></div>'
        + f'<p class="notice">{why}'
        + f'オンラインで読む：{ext_link(url)}</p>'
        + f'<table class="card">{_card_rows(site, w)}</table></article>'
        + footer(1)
    )
    return layout(site.page_title(w), body, 1)


def _code_license() -> str:
    return resources.files("aozora_zim").joinpath("assets", "LICENSE.txt").read_text(encoding="utf-8")


def about_page(site: Site) -> str:
    """What a reader may want to know: what this is, how to read it, what they may do with it.
    Nothing about how it was made that they cannot see; that is in the repository's docs."""
    a = site.about
    counts = a.get("counts", {})
    n, people, ext = counts.get("included", 0), len(site.persons), counts.get("external", 0)
    kinds = {code for code, _ in site.licenses.values()}
    by_labels = sorted({label for code, label in site.licenses.values() if code != "cc0"})
    scope = f"{n:,} 作品（作家 {people:,} 人）の本文を収録している。" + _as_of(a)
    if ext:
        scope += f"本文が外部のサイトにある {ext:,} 作品は、図書カードだけを収録している。"
    scope += ("この ZIM は私的使用のための版で、著作権の存続する作品も収録している。" if site.restricted else
              "著作権の存続する作品は、自由な利用を認めるライセンスで公開されているものだけを収録している。")
    scope += "図版は収録していない。"

    rights = [f"<li>著作権の切れた作品は、{ext_link('https://www.aozora.gr.jp/guide/kijyunn.html', '青空文庫収録ファイルの取り扱い規準')}"
              "に従って、自由に複製・再配布できる。</li>"]
    if "cc0" in kinds:
        rights.append("<li>CC0 の作品も、同じく自由に使える。</li>")
    if by_labels:
        sa = "CC BY-SA では、改変したものを同じライセンスで公開する。" if "by-sa" in kinds else ""
        rights.append(
            "<li>「CC BY」「CC BY-SA」の印が付いた作品は、著作権が存続しているが、著作権者がクリエイティブ・コモンズの"
            "ライセンスで公開している。ページ上部の帯が青みがかり、その下端に青い線がある。"
            f"利用するときは著作者などを表示する。{sa}ライセンスの全文：{_legal_links(site, by_labels)}</li>")
    if site.restricted:
        rights.append(
            "<li>「著作権あり」の印が付いた作品は、私的使用のために収録した。ページ上部の帯が橙色がかり、その下端に橙色の線がある。"
            "私的使用の範囲を越えて複製・再配布しないこと。</li>")

    credits = [
        f"<li>作品ファイル：{ext_link('https://www.aozora.gr.jp/', '青空文庫')}。図書カードと作家別作品一覧の書誌データは、"
        f"青空文庫が「クリエイティブ・コモンズ 表示 4.0 国際」（{_legal_links(site, ['CC BY 4.0'])}）で提供している。</li>",
    ]
    if site.fonts:
        credits.append(f"<li>本文の書体：{'、'.join(map(esc, site.fonts))}（SIL Open Font License 1.1）</li>")
    credits.append("<li>外字の対応表：青空文庫外字注記辞書編集グループ『外字注記辞書』第八版訂正版（2011 年）から作った。</li>")
    credits.append(f"<li>ページの構成・書式・スクリプト：aozora-zim {__version__}（MIT License）。作成日 {esc(site.build_date)}。"
                   f"ソースコード：{ext_link(HOMEPAGE)}</li>")
    texts = f'<details class="card"><summary>MIT License</summary><pre class="license">{esc(_code_license())}</pre></details>'
    if site.fonts:
        texts += (f'<details class="card"><summary>SIL Open Font License 1.1</summary>'
                  f'<pre class="license">{esc(_font_license())}</pre></details>')

    en_rights = "Works whose copyright has expired may be copied and shared freely."
    if "cc0" in kinds:
        en_rights += " So may works under CC0."
    if by_labels:
        en_rights += (" Works marked “CC BY” or “CC BY-SA” are still under copyright, but their authors published them"
                      " under a Creative Commons licence: the band at the top of their pages is blue, and the licence is stated under"
                      " the title. Credit the author when you reuse them.")
    if site.restricted:
        en_rights += (" Works marked 著作権あり are still under copyright and are included for private use only:"
                      " do not share them.")
    en_fonts = f"Fonts: {', '.join(map(esc, site.fonts))}, SIL Open Font License 1.1. " if site.fonts else ""
    en_date = f", published on Aozora Bunko up to {esc(a['snapshot'])}" if a.get("snapshot") else ""

    body = site_header(0, [("この ZIM について", None)]) + f"""
<main id="{MAIN_ID}" class="about">
<h1>この ZIM について</h1>
<p>インターネットの電子図書館「{ext_link("https://www.aozora.gr.jp/", "青空文庫")}」の作品を、オフラインで読めるように
Kiwix 用の ZIM ファイルにまとめたものである。青空文庫の公式配布物ではなく、青空文庫の関与や承認を示すものでもない。</p>
<p>{scope}</p>

<h2>読み方</h2>
<ul>
<li>作品のページ上部の「表示設定」で、縦書きと横書き、書体、振り仮名、文字の大きさ、配色を変えられる。</li>
<li>縦書きでは、本文を右から左へ読み進める。マウスのホイール、矢印キー、PageUp・PageDown、スペースキーでも送れる。指で操作する画面では、本文を左右になぞる。</li>
<li>縦書きのとき、閲覧アプリの目次から見出しへ移れないことがある。そのときはページの「目次」を使う。</li>
<li>点線の下線が付いた字は、元のファイルでは画像や注記で示されていた字（外字）である。押すと元の注記が出る。</li>
<li>読み上げ機能で本文と振り仮名が重なって聞こえるときは、「表示設定」で振り仮名を隠す。</li>
<li>「↗」の付いたリンクは ZIM の外のウェブサイトへのリンクで、インターネットにつながっていないと開けない。</li>
</ul>

<h2 id="rights">利用条件</h2>
<ul>
{"".join(rights)}
</ul>

<h2>出典と権利表示</h2>
<ul>
{"".join(credits)}
</ul>
{texts}

<section id="en" lang="en">
<h2>About this ZIM (English)</h2>
<p>An unofficial offline edition of Aozora Bunko (青空文庫), a Japanese digital library of mostly public-domain
literature, made for Kiwix. It holds {n:,} works by {people:,} authors{en_date}. Aozora Bunko did not make or
endorse it. Illustrations are left out.</p>
<p>The texts are in Japanese. On the page of a work, 表示設定 at the top switches between vertical (縦書き) and
horizontal (横書き) writing and changes the typeface, furigana (振り仮名), text size and colours (配色).</p>
<p>{en_rights}</p>
<p>Bibliographic data: Aozora Bunko, CC BY 4.0. {en_fonts}Pages and scripts: aozora-zim, MIT License.</p>
</section>
</main>""" + footer(0)
    return layout("この ZIM について", body, 0)


def _legal_links(site: Site, labels: list[str]) -> str:
    """Links to the full text of licences: in the ZIM where it is there, online otherwise."""
    out = []
    for label in labels:
        if label in site.legal:
            out.append(f'<a href="{esc(site.legal[label])}">{esc(label)}</a>')
        else:
            out.append(esc(label))
    return "、".join(out)


def legal_page(site: Site, label: str) -> str:
    """The full text of a licence: in Japanese, then in English where that is the original."""
    t = legalcode.TEXTS[label]
    both = "日本語訳と英語の原文を載せる。" if "en" in t.urls else ""
    sources = "、".join(ext_link(url, "日本語" if lang == "ja" else "English") for lang, url in t.urls.items())
    texts = "".join(f'<section class="legalcode" lang="{lang}">\n{legalcode.text(t.slug, lang)}</section>\n'
                    for lang in t.urls)
    body = site_header(1, [("この ZIM について", "../about"), (label, None)]) + f"""
<main id="{MAIN_ID}" class="legal">
<h1>{esc(label)}</h1>
<p class="lead">クリエイティブ・コモンズ・ライセンスの全文。{both}出典：{sources}</p>
{texts}</main>""" + footer(1)
    return layout(f"{label} の全文", body, 1)


def _font_license() -> str:
    return resources.files("aozora_zim").joinpath("assets", "OFL.txt").read_text(encoding="utf-8")
