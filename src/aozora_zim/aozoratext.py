"""Minimal Aozora text-format (注記) to HTML converter.

Only used for works whose sole Aozora-hosted file is a text zip (their XHTML
lives on another site). It covers the notation those files use: title block,
the notation legend, ruby, gaiji notes, page breaks, 字下げ (one line or a
block), 地付き / 地から N 字上げ, 傍点 and the colophon. Other ［＃…］ notes are
kept visible as notes, so nothing is silently lost.
"""

from __future__ import annotations

import io
import re
import zipfile
from html import escape, unescape

from . import gaiji
from .catalog import cc_license, colophon_dates
from .convert import COLOPHON_ID, Converted, decode, squeeze

_KANJI = r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0003FFFF々〆〇ヶ仝〻]"
_RUBY_BAR = re.compile(r"｜([^｜《》]+)《([^《》]+)》")
_RUBY_KANJI = re.compile(rf"({_KANJI}+)《([^《》]+)》")
_GAIJI_NOTE = re.compile(r"※［＃([^］]*)］")
_NOTE = re.compile(r"［＃([^］]*)］")
_LEGEND_RULE = re.compile(r"^-{10,}\s*$")
_N = r"([０-９\d]+)"
_JISAGE_BLOCK = re.compile(rf"^［＃ここから{_N}字下げ[^］]*］$")
_JISAGE_END = re.compile(r"^［＃ここで字下げ終わり］$")
_JISAGE_LINE = re.compile(rf"^［＃{_N}字下げ］")
_CHITSUKI = re.compile(rf"［＃(?:地付き|地から{_N}字上げ)］")
_BOUTEN = re.compile(r"［＃「([^」］]+)」[にの]?は?傍点］")
_DROP = {"［＃本文終わり］"}


def _num(digits: str) -> int:
    return int(digits.translate(str.maketrans("０１２３４５６７８９", "0123456789")))


def read_text_zip(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".txt"))
        return zf.read(name)


def work_license(kind: str, raw: bytes) -> tuple[str, str] | None:
    """The Creative Commons license a work file states in its colophon, if any (see catalog.cc_license)."""
    try:
        data = read_text_zip(raw) if kind == "textzip" else raw
    except (zipfile.BadZipFile, StopIteration):
        return None
    text, _, _ = decode(data)
    return cc_license(text)


def _ruby(m: re.Match[str]) -> str:
    return f"<ruby><rb>{m[1]}</rb><rp>（</rp><rt>{m[2]}</rt><rp>）</rp></ruby>"


def _line(line: str, stats) -> str:
    def gaiji_sub(m: re.Match[str]) -> str:
        char = gaiji.from_note(m[1])
        counter = "gaiji_notes_mapped"
        if not char:
            char = gaiji.from_dictionary(unescape(m[1]))  # the line is escaped already
            counter = "gaiji_dict_mapped"
        if char:
            stats[counter] += 1
            title = m[1].replace('"', "&quot;")
            return f'<span class="gaiji" title="{title}">{char}</span>'
        stats["gaiji_unmapped"] += 1
        return f'<span class="gaiji-missing">※<span class="notes">［＃{m[1]}］</span></span>'

    line = escape(line, quote=False)
    line = _GAIJI_NOTE.sub(gaiji_sub, line)
    line = _RUBY_BAR.sub(_ruby, line)
    line = _RUBY_KANJI.sub(_ruby, line)
    line = _bouten(line, stats)

    def note_sub(m: re.Match[str]) -> str:
        if m[1] == "改ページ" or m[1] == "改丁":
            return '<hr class="pagebreak" />'
        if "入る" in m[1] and ("図" in m[1] or ".png" in m[1]):
            stats["images_dropped"] += 1
            return '<span class="omitted-image">［図版省略］</span>'
        return f'<span class="notes">［＃{m[1]}］</span>'

    return _NOTE.sub(note_sub, line)


def _bouten(line: str, stats) -> str:
    """［＃「X」に傍点］ marks the X just before it: wrap that X, drop the note."""
    pos = 0
    while m := _BOUTEN.search(line, pos):
        before = line[: m.start()]
        k = before.rfind(m[1])
        if k < 0:  # the text is split by markup: leave the note visible
            pos = m.end()
            continue
        before = before[:k] + f'<em class="sesame_dot">{m[1]}</em>' + before[k + len(m[1]) :]
        line = before + line[m.end() :]
        pos = len(before)
        stats["emphasis"] += 1
    return line


def _body_html(lines: list[str], stats) -> str:
    """Body lines as HTML, with the block-level notes turned into indented or end-aligned blocks."""
    out: list[str] = []
    depth = 0
    for line in lines:
        bare = line.strip()
        if m := _JISAGE_BLOCK.match(bare):
            n = _num(m[1])
            out.append(f'<div class="jisage_{n}" style="margin-inline-start: {n}em">\n')
            depth += 1
            continue
        if _JISAGE_END.match(bare):
            if depth:
                out.append("</div>\n")
                depth -= 1
            continue
        if bare in _DROP:
            continue
        indent = 0
        if m := _JISAGE_LINE.match(line):
            indent = _num(m[1])
            line = line[m.end() :]
        if m := _CHITSUKI.search(line):
            n = _num(m[1]) if m[1] else 0
            if line[: m.start()].strip():
                out.append(_line(line[: m.start()], stats) + "<br />\n")
            style = "text-align: end" + (f"; margin-inline-end: {n}em" if n else "")
            out.append(f'<div class="chitsuki_{n}" style="{style}">{_line(line[m.end():], stats)}</div>\n')
            continue
        html = _line(line, stats)
        if indent:
            out.append(f'<div class="jisage_{indent}" style="margin-inline-start: {indent}em">{html}</div>\n')
        else:
            out.append(html + "<br />\n")
    out.extend("</div>\n" for _ in range(depth))
    return "".join(out)


def convert_text_zip(data: bytes) -> Converted:
    raw = read_text_zip(data)
    text, enc, bad = decode(raw)
    from collections import Counter

    stats: Counter = Counter(decode_errors=bad)
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    # Title block: lines up to the first blank line.
    head: list[str] = []
    i = 0
    while i < len(lines) and lines[i].strip():
        head.append(lines[i].strip())
        i += 1
    # Optional notation legend between two rules of hyphens.
    j = i
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j < len(lines) and _LEGEND_RULE.match(lines[j]):
        k = j + 1
        while k < len(lines) and not _LEGEND_RULE.match(lines[k]):
            k += 1
        i = k + 1
    # Colophon: from the last line that starts with 底本：
    end = len(lines)
    for n in range(len(lines) - 1, i - 1, -1):
        if lines[n].startswith("底本："):
            end = n
            break
    body = lines[i:end]
    while body and not body[0].strip():
        body.pop(0)
    colophon = lines[end:]

    title = head[0] if head else ""
    head_html = '<div class="metadata">'
    if head:
        head_html += f'<h1 class="title">{_line(head[0], stats)}</h1>'
        for extra in head[1:]:
            head_html += f'<p class="author">{_line(extra, stats)}</p>'
    head_html += "</div>"
    body_html = '<div class="main_text">' + _body_html(body, stats) + "</div>"
    colophon_html = (
        f'<div class="bibliographical_information" id="{COLOPHON_ID}"><hr />'
        + "".join(_line(ln, stats) + "<br />\n" for ln in colophon)
        + "</div>"
    )
    return Converted(
        title=title,
        head_html=head_html,
        toc=[],
        body_html=body_html,
        colophon_html=colophon_html,
        notes_html="",
        encoding=enc,
        legacy=False,
        colophon_dates=colophon_dates("\n".join(colophon)),
        stats=stats,
        plain=squeeze("\n".join(_plain_line(ln) for ln in body)),
    )


def _plain_line(line: str) -> str:
    """A body line as searchable text: base characters only."""
    line = _GAIJI_NOTE.sub(lambda m: gaiji.from_note(m[1]) or gaiji.from_dictionary(m[1]) or "※", line)
    line = _RUBY_BAR.sub(lambda m: m[1], line)
    line = _RUBY_KANJI.sub(lambda m: m[1], line)
    return _NOTE.sub("", line)
