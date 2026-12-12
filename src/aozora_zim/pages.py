"""HTML for every page in the ZIM: navigation pages and the per-work reading page."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from html import escape

from importlib import resources

from . import __version__, kana
from .catalog import Catalog, Person, Work
from .config import HOMEPAGE
from .convert import Converted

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
    licenses: dict[int, str] = field(default_factory=dict)  # copyrighted works under a free license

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


# --------------------------------------------------------------------------
# layout
# --------------------------------------------------------------------------
def layout(title: str, body: str, depth: int, body_class: str = "") -> str:
    up = "../" * depth
    return (
        '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(title)}</title>"
        f'<link rel="icon" href="{up}_/icon.png" type="image/png">'
        f'<link rel="stylesheet" href="{up}_/style.css">'
        # Not deferred: it sets the reader's classes before the page is drawn (see reader.js).
        f'<script src="{up}_/reader.js"></script>'
        # lang again on <body>: Kiwix JS in restricted mode drops the attributes of <html>.
        f'</head><body lang="ja" class="{body_class}">{body}</body></html>'
    )


def site_header(depth: int, crumbs: list[tuple[str, str | None]] = ()) -> str:
    up = "../" * depth
    trail = "".join(
        f' <span class="sep">›</span> <a href="{href}">{esc(label)}</a>' if href else f' <span class="sep">›</span> <span>{esc(label)}</span>'
        for label, href in crumbs
    )
    nav = (
        f'<nav class="global"><a href="{up}authors/a">作家別</a><a href="{up}titles/a">作品別</a>'
        f'<a href="{up}new">新着</a><a href="{up}about">この ZIM について</a></nav>'
    )
    return f'<header class="site"><div class="crumbs"><a href="{up}index" class="home">青空文庫</a>{trail}</div>{nav}</header>'


def work_item(site: Site, w: Work, depth: int, with_author: bool = False, role: str | None = None) -> str:
    up = "../" * depth
    parts = [f'<a href="{up}book/{w.id}">{esc(w.title)}</a>']
    if w.subtitle:
        parts.append(f'<span class="sub">{esc(w.subtitle)}</span>')
    if with_author:
        parts.append(f'<span class="by">{esc(site.byline(w))}</span>')
    tags = [w.kana_type] if w.kana_type else []
    if role and role != "著者":
        tags.append(role)
    if w.id in site.external:
        tags.append("外部サイト")
    parts.append("".join(f'<span class="tag{" ext" if t == "外部サイト" else ""}">{esc(t)}</span>' for t in tags))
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
<main class="home">
<h1>青空文庫 <small>オフライン版（非公式）</small></h1>
<p class="lead">著作権の切れた日本語の作品を中心に、青空文庫で公開されている
{len(site.included):,} 作品（作家 {len(site.persons):,} 人）をテキストで収録している。
データ時点：{esc(a.get("snapshot", ""))}　／　作成：{esc(site.build_date)}</p>
<p class="hint">上の検索欄で作品名や作家名、本文の語句を検索できる。</p>
<section><h2>作家別</h2>{_row_grid(0)}</section>
<section><h2>作品別</h2>{_letter_grid(0)}</section>
<section><h2>新着</h2><ol class="works">{"".join(work_item(site, w, 0, with_author=True) for w in latest)}</ol>
<p class="more"><a href="new">新着をもっと見る</a></p></section>
</main>{footer(0)}"""
    return layout("青空文庫（オフライン版）", body, 0, "home")


def footer(depth: int) -> str:
    up = "../" * depth
    return (
        '<footer class="site"><p>作品ファイルと書誌データの出典：'
        '<a href="https://www.aozora.gr.jp/">青空文庫</a>。この ZIM は青空文庫の公式配布物ではない。'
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
    body = site_header(0, [("新着", None)]) + f'<main><h1>新着作品</h1><p>公開日の新しい順に {len(latest)} 作品。</p>{"".join(items)}</main>' + footer(0)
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
            + f'<main><h1>作家別：{esc(label)}</h1>{_row_grid(1)}<p>{len(people)} 人</p><ul class="people">{items}</ul></main>'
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
            + f'<main><h1>作品別：{esc(label)}</h1>{_letter_grid(1)}<p>{len(works)} 作品</p><ol class="works">{items}</ol></main>'
            + footer(1)
        )
        yield f"titles/{slug}", f"作品別：{label}", layout(f"作品別：{label}", body, 1)


def person_page(site: Site, p: Person) -> str:
    extra = site.person_extras.get(p.id, {}).get("fields", {})
    rows = [("読み", p.yomi), ("ローマ字", p.roman), ("生年", p.born), ("没年", p.died)]
    table = "".join(f"<tr><th>{k}</th><td>{esc(v)}</td></tr>" for k, v in rows if v)
    bio = extra.get("人物について", {})
    bio_html = ""
    if bio.get("text"):
        bio_html = '<div class="bio">' + "".join(f"<p>{esc(line)}</p>" for line in bio["text"].splitlines()) + "</div>"
    if bio.get("wikipedia"):
        bio_html += f'<p class="ext-link">Wikipedia：<a href="{esc(bio["wikipedia"])}">{esc(bio.get("wikipedia_title", ""))}</a></p>'
    sections = []
    works = site.by_person.get(p.id, [])
    for role in ROLE_ORDER + sorted({r for _, r in works} - set(ROLE_ORDER)):
        items = [work_item(site, w, 1) for w, r in works if r == role]
        if items:
            heading = "作品" if role == "著者" else f"{role}として"
            sections.append(f'<h2>{esc(heading)}（{len(items)}）</h2><ol class="works">{"".join(items)}</ol>')
    body = (
        site_header(1, [(p.display_name, None)])
        + f'<main class="person"><h1>{esc(p.display_name)}</h1><table class="facts">{table}</table>{bio_html}{"".join(sections)}'
        + f'<p class="online">オンライン：<a href="https://www.aozora.gr.jp/index_pages/person{p.id}.html">青空文庫の作家別作品リスト</a></p></main>'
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
        rows.append(("著作権", f"あり（{esc(site.licenses[w.id])} で公開。条件は底本情報の注記を参照）"))
    else:
        rows.append(("著作権", "あり（著作権者の許諾の範囲で利用できる）" if w.copyrighted else "なし"))
    rows.append(("図書カード", f'<a href="{esc(w.card_url)}">{esc(w.card_url)}</a>'))
    return "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)


def _toc_html(toc: list[tuple[int, str, str]]) -> str:
    if len(toc) < 2:
        return ""
    items = "".join(f'<li class="lv{lv}"><a href="#{esc(anchor)}">{esc(text)}</a></li>' for lv, anchor, text in toc)
    return f'<nav class="toc"><details><summary>目次（{len(toc)}）</summary><ol>{items}</ol></details></nav>'


def conversion_note(w: Work, kind: str, conv: Converted, license: str | None = None) -> str:
    ref = w.html if kind == "xhtml" else w.text
    s = conv.stats
    done = []
    if conv.encoding == "cp932":
        done.append("文字コードを Shift_JIS から UTF-8 に変換した")
    if s.get("gaiji_mapped"):
        done.append(f"JIS X 0213 の外字画像 {s['gaiji_mapped']} 箇所を対応する文字に置き換えた")
    if s.get("gaiji_notes_mapped"):
        done.append(f"符号の付いた外字注記 {s['gaiji_notes_mapped']} 箇所を、その文字に置き換えた")
    if s.get("gaiji_dict_mapped"):
        done.append(f"符号のない外字 {s['gaiji_dict_mapped']} 箇所は、外字注記辞書で説明を引いて文字に置き換えた")
    if s.get("gaiji_unmapped"):
        done.append(f"文字に置き換えられない外字 {s['gaiji_unmapped']} 箇所は説明文で示している")
    if s.get("images_dropped"):
        done.append(f"図版 {s['images_dropped']} 点を省略した")
    if kind == "textzip":
        done.append("テキスト版の注記のうち振り仮名・外字・改ページを HTML に反映し、その他の注記はそのまま表示している")
    else:
        done.append("スクリプトを取り除き、目次を静的に作り直した")
    src = f'<a href="{esc(ref.url)}">{esc(ref.basename)}</a>'
    date = f"（最終更新日 {esc(ref.date)}）" if ref.date else ""
    return (
        '<aside class="conversion"><h2>この版について</h2>'
        f"<p>このページは、青空文庫の{'XHTML' if kind == 'xhtml' else 'テキスト'}ファイル {src}{date} を "
        f"aozora-zim {__version__} で変換したものである。" + "。".join(done) + "。本文の字句は変更していない。</p>"
        + (f"<p>この作品は著作権が存続しているが、底本情報の注記にあるとおり「{esc(license)}」で公開されているため収録した。"
           "利用するときは、その注記の条件に従うこと。</p>" if license else "")
        + "</aside>"
    )


def book_page(site: Site, w: Work, kind: str, conv: Converted) -> str:
    authors = site.authors_of(w)
    crumbs = [(p.display_name, f"../person/{p.id}") for p in authors[:2]] + [(w.title, None)]
    body = (
        site_header(1, crumbs)
        + '<article class="book">'
        + (conv.head_html or f'<div class="metadata"><h1 class="title">{esc(w.title)}</h1></div>')
        + _toc_html(conv.toc)
        + conv.body_html
        + conv.colophon_html
        + conv.notes_html
        + f'<details class="card"><summary>図書カード</summary><table class="card">{_card_rows(site, w)}</table></details>'
        + conversion_note(w, kind, conv, site.licenses.get(w.id))
        + "</article>"
        + footer(1)
    )
    return layout(site.page_title(w), body, 1, "reading")


def external_book_page(site: Site, w: Work, failed: bool = False) -> str:
    authors = site.authors_of(w)
    crumbs = [(p.display_name, f"../person/{p.id}") for p in authors[:2]] + [(w.title, None)]
    if failed:
        url = (w.main_file() or ("", w.html))[1].url or w.card_url
        why = "この作品はファイルの変換に失敗したため、本文を収録できなかった。"
    else:
        url = w.external_url() or w.card_url
        why = "この作品の本文は青空文庫の外部のサイトで公開されているため、この ZIM には収録していない。"
    body = (
        site_header(1, crumbs)
        + f'<article class="book external"><div class="metadata"><h1 class="title">{esc(w.full_title)}</h1>'
        + f'<h2 class="author">{esc(site.byline(w))}</h2></div>'
        + f'<p class="notice">{why}'
        + f'オンラインで読む：<a href="{esc(url)}">{esc(url)}</a></p>'
        + f'<table class="card">{_card_rows(site, w)}</table></article>'
        + footer(1)
    )
    return layout(site.page_title(w), body, 1)


def _code_license() -> str:
    return resources.files("aozora_zim").joinpath("assets", "LICENSE.txt").read_text(encoding="utf-8")


def about_page(site: Site) -> str:
    a = site.about
    counts = a.get("counts", {})
    checks = a.get("checks", [])
    check_rows = "".join(f"<tr><th>{esc(k)}</th><td>{esc(str(v))}</td></tr>" for k, v in checks)
    body = site_header(0, [("この ZIM について", None)]) + f"""
<main class="about">
<h1>この ZIM について</h1>
<p>インターネットの電子図書館「<a href="https://www.aozora.gr.jp/">青空文庫</a>」の作品を、オフラインで読むために
Kiwix 用の ZIM ファイルにまとめたものである。青空文庫の公式配布物ではなく、青空文庫の関与や承認を示すものでもない。</p>

<h2>収録の範囲</h2>
<table class="facts">
<tr><th>本文を収録した作品</th><td>{counts.get("included", 0):,}</td></tr>
<tr><th>外部サイトで公開（書誌のみ）</th><td>{counts.get("external", 0):,}</td></tr>
<tr><th>うち著作権が存続し、自由な利用許諾で公開されている作品</th><td>{counts.get("copyrighted_free_license", 0):,}</td></tr>
<tr><th>著作権の存続する作品（未収録）</th><td>{counts.get("copyrighted_excluded", 0):,}</td></tr>
<tr><th>取得できていない作品（未収録）</th><td>{counts.get("missing", 0):,}</td></tr>
<tr><th>作家</th><td>{len(site.persons):,}</td></tr>
</table>

<h2>ファイルの取捨と変換</h2>
<ul>
<li>作品ごとに、読むためのテキストを一つだけ収録する。青空文庫の XHTML 版があればそれを使い、なければテキスト版（zip 内の .txt）を HTML に変換する。</li>
<li>zip・エキスパンドブック・PDF などのバイナリ形式は収録しない。挿絵などの図版も省略し、位置に［図版省略］と示している。</li>
<li>Shift_JIS のファイルは UTF-8 に変換した。外字の画像と、符号の付いた外字注記は、対応する文字に置き換えた。符号のない外字注記も、『外字注記辞書』にまったく同じ説明があれば、その文字に置き換えた。元の説明文は、その文字を押すと出る。スクリプトが動かない閲覧環境では、マウスを重ねると出ることがある。</li>
<li>本文の字句、底本・入力者・校正者・作成日などの記載事項、「青空文庫作成ファイル」の注記は変更していない。各ページ末尾の「この版について」に変換の内容を記している。</li>
</ul>

<h2>表示の切り替え</h2>
<ul>
<li>作品のページ上部のボタンで、縦書きと横書き、明朝体とゴシック体、文字の大きさを切り替えられる。設定はほかの作品のページにも引き継がれる。</li>
<li>縦書きでは、本文を右から左へ送って読む。マウスのホイール、矢印キー、PageUp・PageDown、スペースキーで読み進め、Home・End キーで最初と最後に移る。指で操作する画面では、本文を左右になぞる。</li>
<li>スクリプトが動かない閲覧環境では、ボタンは出ず、横書きで表示される。</li>
</ul>

<h2>閲覧環境による違い</h2>
<p>ボタン、縦書き、外字の説明はスクリプトで動く。閲覧環境ごとに次の違いがある（2026 年 12 月時点の各版による）。</p>
<dl class="platforms">
<dt>Kiwix Desktop</dt><dd>設定は、アプリを終了すると元に戻る。2.5.1 では暗い配色にならない。</dd>
<dt>Kiwix（Android）</dt><dd>設定は、ZIM を新しい版に替えても残る。暗い配色は端末の設定に従う。</dd>
<dt>Kiwix（iOS・macOS）</dt><dd>設定は ZIM ごとに保存され、新しい版の ZIM では元に戻る。目次と図書カードは、アプリが最初から開く。暗い配色は端末の設定に従う。</dd>
<dt>Kiwix JS（ブラウザー拡張機能・PWA）</dt><dd>スクリプトを止める設定（Restricted mode）では、ボタンが出ず、横書きだけになる。外字の説明は、マウスを重ねると出る。暗い配色は、アプリが色の反転などで付ける。</dd>
<dt>kiwix-serve（ウェブブラウザー）</dt><dd>すべての機能が使える。設定はブラウザーに保存され、暗い配色はブラウザーの設定に従う。</dd>
</dl>
<p>縦書きのとき、アプリ側の目次から見出しへ移動できないことがある。そのときはページ内の目次を使う。</p>

<h2>利用条件</h2>
<ul>
<li>著作権の切れた作品は、<a href="https://www.aozora.gr.jp/guide/kijyunn.html">青空文庫収録ファイルの取り扱い規準</a>に従い、自由に複製・再配布できる。</li>
<li>著作権の存続する作品のうち、著作権者がクリエイティブ・コモンズの「表示」または「表示-継承」ライセンス（CC0 を含む）で公開しているものは収録している。利用条件は各作品の底本情報の注記と図書カードに示している。</li>
<li>図書カードと作家別作品一覧（書誌データ）は、青空文庫により「クリエイティブ・コモンズ 表示 4.0 国際」で提供されている。出典：青空文庫。</li>
<li>ページの構成・書式・スクリプトは aozora-zim によるもので、MIT ライセンスで公開している（全文は下記）。</li>
<li>外字の説明から文字を引く対応表は、青空文庫外字注記辞書編集グループ『<a href="https://www.aozora.gr.jp/gaiji_chuki/gaiji_chuki.pdf">外字注記辞書</a>』第八版訂正版（2011 年 8 月 6 日）から作った。原本は自由な利用を認め、加工・再配布にも編集者への連絡は要らないとしている。</li>
{"<li>この ZIM には著作権の存続する作品が含まれている。私的使用の範囲を越えて利用・再配布しないこと。</li>" if counts.get("copyrighted_included") else ""}
</ul>

<h2>データの時点と照合結果</h2>
<table class="facts">{check_rows}</table>

<h2>作成</h2>
<p>aozora-zim {__version__}（作成日 {esc(site.build_date)}）。ソースコード：<a href="{HOMEPAGE}">{HOMEPAGE}</a></p>
<details class="card"><summary>aozora-zim の利用許諾（MIT License）</summary><pre class="license">{esc(_code_license())}</pre></details>
</main>""" + footer(0)
    return layout("この ZIM について", body, 0)
