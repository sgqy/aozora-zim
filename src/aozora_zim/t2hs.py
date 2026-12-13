"""Convert an Aozora Bunko text file to the XHTML page that t2hs.rb writes.

Aozora Bunko publishes most works as XHTML made by its converter t2hs.rb.
A few works only come as a text zip. ``to_xhtml`` turns such a text (already
decoded from Shift_JIS) into the same page: the XHTML 1.1 skeleton declared as
Shift_JIS, CRLF line ends, the header block (div.metadata), div.main_text, the
colophon (div.bibliographical_information), the notation notes
(div.notation_notes, with the gaiji_list table) and the card block.

Reference: this is a port of t2hs.rb 0.3.1 as aozorahack/aozora2html added it
in its first commit (251dafb, 2015-06-05, taken from the txt2xhtml package of
Aozora Bunko; the repository is CC0-1.0), checked against aozora2html master
(CC0-1.0), its tests, and the files published on www.aozora.gr.jp. The tables of accent
letters and decorations come from aozora2html (CC0-1.0). Where t2hs.rb and
aozora2html differ, the published files decide, so this module follows
t2hs.rb: LF line ends inside the rows of the gaiji table, ``&``, ``"``, ``<``
and ``>`` as the only escaped characters, a front reference that cannot match
an unembedded gaiji note (it becomes an editor note), alt="※()" for a gaiji
image made from a front reference without "＃", a leading space in <title>
when there is no author, no ※ before a gaiji note in the colophon, and the
colophon link only for the literal "青空文庫（http://www.aozora.gr.jp/）" (and,
as in the pages made since 2019, for its https form).
Where the published files show nothing, t2hs.rb decides (for example the
"//" in the image path of a 「ワ゛」 note).

Deliberate differences from t2hs.rb. What they say t2hs.rb does is read from
its code, or is what this port did before the change. In December 2026
t2hs.rb 0.3.1 (on Ruby 1.9.3) and aozora2html 9ca5395 were run on all 17,624
texts; where a point names texts or counts them, those runs show the same
unless it says otherwise:

* t2hs.rb stops at an error (a note crossing a line end, a block still open at
  the colophon, a wrong closing note, two rubies on one word, an undefined
  heading or font size, a second author in the header) and crashes in some
  other cases (an unclosed ［＃ or 《 at a line end, an inline closing note
  with nothing open, inline or block notes inside a note, 「ここから○字下げ」
  with text after it on the line, a legend block without its closing dash
  line, a file that ends in the header, a gaiji code written as 08 or 09).
  Here each case adds a message to ``warnings`` and the conversion goes on:
  open inline notes are closed at the line end, open blocks are closed before
  the colophon, a note that cannot be applied is kept as an editor note, an
  unclosed bracket is kept as text, a second author gets its own <h2>.
* LF and CR line ends are accepted, as is a last line without a line end
  (t2hs.rb wants CR+LF everywhere; the last case is reported). One text in the
  library ends its lines in CR alone, and 116 have a stray LF somewhere.
* Characters are classed (for the automatic ruby base and the warnings) by
  their Shift_JIS codes, found by encoding with cp932: the same ranges as the
  regular expressions of t2hs.rb on Shift_JIS text. A character that cp932
  can write with two codes (some NEC and IBM rows) gets one of them, so its
  JIS外字 warning can differ.
* 「○」の傍記 follows the fix in aozora2html (t2hs.rb crashes on it): one mark
  per character of the base, joined with &nbsp;.
* Notes nested in a note keep their own inline and block stacks, and headings
  in them share the heading counter of the page (t2hs.rb crashes on them).
* A gaiji note that holds another note (※［＃「女＋※［＃第3水準1-85-57］のつくり」、
  80-6］) takes its code from its own text only. t2hs.rb takes the inner note's
  code and writes the inner <img> into alt="", which breaks the page. Without a
  code of its own the note is an unembedded gaiji, as the published pages of
  such texts show; an embedded one gets the inner image's alt text in its alt.
* A block indent opened without ここから (a 字下げ note alone on its line) gets
  its closing </div>. t2hs.rb keeps none for it, so the div stayed open to the
  end of the text.
* 「ここから割り注」 starts an inline warichu, and a closing warichu note with
  nothing open becomes an editor note. t2hs.rb makes the first an editor note
  and writes a </span> for the second that closes nothing. A note that only
  mentions 割り注 (［＃「細字の部分」は割り注で処理］) is read like any other note;
  t2hs.rb opens a warichu for it that never closes.
* In a hanging indent (折り返して…字下げ) a line that gets no opening <div>, such
  as a heading, gets no closing </div> either (t2hs.rb writes one).
* The lines between the two lines of dashes after the header are skipped as a
  legend only if they say what the marks mean (記号, 表記について, or a line
  that starts like 《》：) in at most 100 lines; the longest legend in the
  library has 26. Otherwise the lines of dashes are body text: two texts from
  1999 divide their sections with them, and both t2hs.rb and aozora2html skip
  what lies between the first two (1,123 lines of 652, the preface of 664).
  After the header's blank line, more blank lines lead to the body unless a
  legend follows them, as in lib/aozora2html.rb; t2hs.rb skips to the second
  line of dashes (900 lines of 651).
* A block that one note opens with several kinds (［＃ここから２字下げ、２０字詰め］)
  closes with a note that names any of them. The texts nearly always name the
  first (字下げ終わり). t2hs.rb accepts only the last and stops at a note that
  names another (33 of the 34 texts with such a block; the other one stops
  earlier). This port, when it only warned, left the blocks open and nested
  to the end of the text.
* More header lines name a translator or an editor than in t2hs.rb. A
  translator: lines that end in 「　やく」, 訳註 or 訳注, that have Latin letters
  after 訳 and a space (石波杏訳　Kyo Ishinami), or that start with "Translated
  by " or "Retold by ". An editor: lines that end in 編纂 or 校注. The published
  pages of most of these texts name them so too.
* In a header of four lines whose last line names no translator or editor, the
  third line follows the subtitle of the second, as a second subtitle or as the
  original title. t2hs.rb writes it over the subtitle (16 texts lost a line).
* A header of five lines that ends in two translators or editors (海野十三訳,
  大久保ゆう改訳) gives the author and both people their own classes. t2hs.rb
  takes the author for the subtitle and the first translator for the author.
* A line of dashes ends the header when no blank line comes first (one text
  from 1999 puts its legend right after the header). t2hs.rb reads the legend
  into the header, and a header of 12 lines keeps only its title.
* A front reference may quote accent notation: ［＃「〔ki:〕」は縦中横］ applies to
  the letters made from 〔ki:〕. t2hs.rb cannot match them and leaves the note.
* The header lines and the alt text of illustrations are escaped like the body
  text; t2hs.rb writes them raw, so a " in a caption ended the alt attribute.
* The notation notes say how ／＼ and ／″＼ stand for くの字点, as the published
  pages did up to 2010. t2hs.rb looks for these marks by comparing characters
  with binary strings, and on Ruby 1.9 and later these comparisons fail: no
  page published since 2011 has the item.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

__all__ = ["Result", "to_xhtml"]


@dataclass
class Result:
    xhtml: str  # the whole document as t2hs.rb writes it: XHTML 1.1, CRLF line ends, declared Shift_JIS
    warnings: list[str] = field(default_factory=list)  # t2hs.rb's errors and warnings, with line numbers


def to_xhtml(text: str) -> Result:
    """Convert a decoded Aozora Bunko text (CRLF, LF or CR line ends) to t2hs.rb's XHTML."""
    ctx = _Context()
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()
    elif text:
        ctx.warnings.append(f"エラー({len(lines)}行目):改行コードを、「CR+LF」にあらためてください")
    root = _Root(_Stream(lines), ctx)
    root.process()
    return Result("".join(root.out), ctx.warnings)


# ---------------------------------------------------------------------------
# Character classes. t2hs.rb matches Shift_JIS text against ranges such as
# [亜-熙]; here the same ranges are taken from the Shift_JIS codes.


def _sjis_chars(*spans: tuple[int, int] | int) -> set[str]:
    chars = set()
    for span in spans:
        lo, hi = span if isinstance(span, tuple) else (span, span)
        for code in range(lo, hi + 1):
            raw = bytes([code]) if code < 0x100 else bytes([code >> 8, code & 0xFF])
            try:
                ch = raw.decode("cp932")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1:
                chars.add(ch)
    return chars


# In the order char_type tests them: a string that holds characters of several
# classes gets the first class it matches.
_CLASS_ORDER = ("hiragana", "katakana", "zenkaku", "hankaku", "kanji", "hankaku_terminate")
_CLASSES = {
    "hiragana": _sjis_chars((0x829F, 0x82F1), 0x8154, 0x8155),  # [ぁ-んゝゞ]
    "katakana": _sjis_chars((0x8340, 0x8393), 0x815B, 0x8152, 0x8153, 0x8394),  # [ァ-ンーヽヾヴ]
    # [０-９Ａ-Ｚａ-ｚΑ-Ωα-ωА-Яа-я－＆’，．]
    "zenkaku": _sjis_chars((0x824F, 0x8258), (0x8260, 0x8279), (0x8281, 0x829A), (0x839F, 0x83B6),
                           (0x83BF, 0x83D6), (0x8440, 0x8460), (0x8470, 0x8491),
                           0x817C, 0x8195, 0x8166, 0x8143, 0x8144),
    "hankaku": set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#-&',"),
    "kanji": _sjis_chars((0x889F, 0xEAA4), 0x8158, 0x81A6, 0x8157, 0x8159, 0x815A, 0x8396),  # [亜-熙々※仝〆〇ヶ]
    "hankaku_terminate": set('.;"?!)'),
}
_CTYPE = {ch: name for name in reversed(_CLASS_ORDER) for ch in _CLASSES[name]}


def _str_type(s: str) -> str:
    found = {_CTYPE.get(ch) for ch in s}
    for name in _CLASS_ORDER:
        if name in found:
            return name
    return "else"


def _char_type(ch) -> str:
    if type(ch) is str:
        if len(ch) == 1:
            return _CTYPE.get(ch, "else")
        if ch.startswith("<"):
            # a tag pushed whole. t2hs.rb classes it by its letters (hankaku), so
            # ［＃縦中横］i《アイ》 put <span dir="ltr"> into the ruby base.
            return "else"
        return _str_type(ch)
    if isinstance(ch, _Accent):
        return "hankaku"
    if isinstance(ch, _Gaiji):
        return "kanji"
    if isinstance(ch, _DakutenKatakana):
        return "katakana"
    return "else"


def _sjis_hex(s: str) -> str | None:
    try:
        return s.encode("cp932").hex()
    except UnicodeEncodeError:
        return None


# Shift_JIS codes that t2hs.rb reports as characters outside JIS X 0208.
_JIS_GAIJI = (
    ("81ad", "81b7"), ("81c0", "81c7"), ("81cf", "81d9"), ("81e9", "81ef"), ("81f8", "81fb"),
    ("8240", "824e"), ("8259", "825f"), ("827a", "8280"), ("829b", "829e"), ("82f2", "82fc"),
    ("8397", "839e"), ("83b7", "83be"), ("83d7", "83fc"), ("8461", "846f"), ("8492", "849e"),
    ("84bf", "84fc"), ("8540", "85fc"), ("8640", "86fc"), ("8740", "87fc"), ("8840", "889e"),
    ("9873", "989e"), ("eaa5", "eafc"), ("eb40", "ebfc"), ("ec40", "ecfc"), ("ed40", "edfc"),
    ("ee40", "eefc"), ("ef40", "effc"),
)


def _char_warnings(char: str) -> tuple[str, ...]:
    """The warnings of illegal_char_check in t2hs.rb, which compares hex strings of Shift_JIS codes."""
    code = _sjis_hex(char)
    if code is None:
        return (f"JIS外字「{char}」が使われています",)
    found = []
    if (code in ("21", "23", "5b", "5d", "3d", "3f", "2b") or "a1" <= code <= "a5"
            or "28" <= code <= "29" or "7b" <= code <= "7d"):
        found.append(f"1バイトの「{char}」が使われています")
    if code == "81f2":
        found.append(f"注記記号の誤用の可能性がある、「{char}」が使われています")
    if any(lo <= code <= hi for lo, hi in _JIS_GAIJI):
        found.append(f"JIS外字「{char}」が使われています")
    return tuple(found)


_CHAR_WARNINGS: dict[str, tuple[str, ...]] = {}


def _escape_html(s: str) -> str:
    """CGI.escapeHTML of Ruby 1.9, which t2hs.rb ran on: the apostrophe is kept."""
    return s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


_JNUM = str.maketrans("０１２３４５６７８９一二三四五六七八九〇", "01234567891234567890")


def _convert_japanese_number(command: str) -> str:
    tmp = command.translate(_JNUM)
    tmp = re.sub("([0-9])十([0-9])", r"\1\2", tmp)
    tmp = re.sub("([0-9])十", r"\g<1>0", tmp)
    tmp = re.sub("十([0-9])", r"1\1", tmp)
    return tmp.replace("十", "10")


def _to_i(s: str | None) -> int:
    """Ruby's String#to_i: the leading integer, or 0."""
    m = re.match(r"\s*([-+]?[0-9]+)", s or "")
    return int(m[1]) if m else 0


def _rb_ends(s: str, suffix: str) -> bool:
    """s =~ /suffix$/ in Ruby, where $ is also the end of each line."""
    if "\n" not in s:
        return s.endswith(suffix)
    return re.search(re.escape(suffix) + "$", s, re.M) is not None


def _rb_cut(s: str, suffix: str) -> str:
    """s.sub(/suffix$/, "") in Ruby."""
    if "\n" not in s:
        return s[: len(s) - len(suffix)] if suffix and s.endswith(suffix) else s
    return re.sub(re.escape(suffix) + "$", "", s, count=1, flags=re.M)


def _s(x) -> str:
    """to_s in t2hs.rb, where an array joins its elements."""
    if isinstance(x, str):
        return x
    if x is None:
        return ""
    if isinstance(x, list):
        return "".join(_s(e) for e in x)
    return str(x)


# ---------------------------------------------------------------------------
# Tables from aozora2html (yml/accent_table.yml, yml/command_table.yml), CC0-1.0.

# Accent decomposition in 〔〕: letter, then mark (or a second letter and a mark).
_ACCENT_TABLE: dict[str, dict] = {
    "!": {"@": ("1-09/1-09-03", "逆感嘆符")},
    "?": {"@": ("1-09/1-09-22", "逆疑問符")},
    "A": {
        "`": ("1-09/1-09-23", "グレーブアクセント付きA"),
        "'": ("1-09/1-09-24", "アキュートアクセント付きA"),
        "^": ("1-09/1-09-25", "サーカムフレックスアクセント付き"),
        "~": ("1-09/1-09-26", "チルド付きA"),
        ":": ("1-09/1-09-27", "ダイエレシス付きA"),
        "&": ("1-09/1-09-28", "上リング付きA"),
        "_": ("1-09/1-09-85", "マクロン付きA"),
        "E": {"&": ("1-09/1-09-29", "リガチャAE")},
    },
    "C": {",": ("1-09/1-09-30", "セディラ付きC")},
    "E": {
        "`": ("1-09/1-09-31", "グレーブアクセント付きE"),
        "'": ("1-09/1-09-32", "アキュートアクセント付きE"),
        "^": ("1-09/1-09-33", "サーカムフレックスアクセント付きE"),
        ":": ("1-09/1-09-34", "ダイエレシス付きE"),
        "_": ("1-09/1-09-88", "マクロン付きE"),
    },
    "I": {
        "`": ("1-09/1-09-35", "グレーブアクセント付きI"),
        "'": ("1-09/1-09-36", "アキュートアクセント付きI"),
        "^": ("1-09/1-09-37", "サーカムフレックスアクセント付きI"),
        ":": ("1-09/1-09-38", "ダイエレシス付きI"),
        "_": ("1-09/1-09-86", "マクロン付きI"),
    },
    "N": {"~": ("1-09/1-09-40", "チルド付きN")},
    "O": {
        "`": ("1-09/1-09-41", "グレーブアクセント付きO"),
        "'": ("1-09/1-09-42", "アキュートアクセント付きO"),
        "^": ("1-09/1-09-43", "サーカムフレックスアクセント付きO"),
        "~": ("1-09/1-09-44", "チルド付きO"),
        ":": ("1-09/1-09-45", "ダイエレシス付きO"),
        "/": ("1-09/1-09-46", "ストローク付きO"),
        "_": ("1-09/1-09-89", "マクロン付きO"),
        "E": {"&": ("1-11/1-11-11", "リガチャOE大文字")},
    },
    "U": {
        "`": ("1-09/1-09-47", "グレーブアクセント付きU"),
        "'": ("1-09/1-09-48", "アキュートアクセント付きU"),
        "^": ("1-09/1-09-49", "サーカムフレックスアクセント付きU"),
        ":": ("1-09/1-09-50", "ダイエレシス付きU"),
        "_": ("1-09/1-09-87", "マクロン付きU"),
    },
    "Y": {"'": ("1-09/1-09-51", "アキュートアクセント付きY")},
    "s": {"&": ("1-09/1-09-53", "ドイツ語エスツェット")},
    "a": {
        "`": ("1-09/1-09-54", "グレーブアクセント付きA小文字"),
        "'": ("1-09/1-09-55", "アキュートアクセント付きA小文字"),
        "^": ("1-09/1-09-56", "サーカムフレックスアクセント付きA小文字"),
        "~": ("1-09/1-09-57", "チルド付きA小文字"),
        ":": ("1-09/1-09-58", "ダイエレシス付きA小文字"),
        "&": ("1-09/1-09-59", "上リング付きA小文字"),
        "_": ("1-09/1-09-90", "マクロン付きA小文字"),
        "e": {"&": ("1-09/1-09-60", "リガチャAE小文字")},
    },
    "c": {",": ("1-09/1-09-61", "セディラ付きC小文字")},
    "e": {
        "`": ("1-09/1-09-62", "グレーブアクセント付きE小文字"),
        "'": ("1-09/1-09-63", "アキュートアクセント付きE小文字"),
        "^": ("1-09/1-09-64", "サーカムフレックスアクセント付きE小文字"),
        ":": ("1-09/1-09-65", "ダイエレシス付きE小文字"),
        "_": ("1-09/1-09-93", "マクロン付きE小文字"),
    },
    "i": {
        "`": ("1-09/1-09-66", "グレーブアクセント付きI小文字"),
        "'": ("1-09/1-09-67", "アキュートアクセント付きI小文字"),
        "^": ("1-09/1-09-68", "サーカムフレックスアクセント付きI小文字"),
        ":": ("1-09/1-09-69", "ダイエレシス付きI小文字"),
        "_": ("1-09/1-09-91", "マクロン付きI小文字"),
    },
    "n": {"~": ("1-09/1-09-71", "チルド付きN小文字")},
    "o": {
        "`": ("1-09/1-09-72", "グレーブアクセント付きO小文字"),
        "'": ("1-09/1-09-73", "アキュートアクセント付きO小文字"),
        "^": ("1-09/1-09-74", "サーカムフレックスアクセント付きO小文字"),
        "~": ("1-09/1-09-75", "チルド付きO小文字"),
        ":": ("1-09/1-09-76", "ダイエレシス付きO小文字"),
        "_": ("1-09/1-09-94", "マクロン付きO小文字"),
        "/": ("1-09/1-09-77", "ストローク付きO小文字"),
        "e": {"&": ("1-11/1-11-10", "リガチャOE小文字")},
    },
    "u": {
        "`": ("1-09/1-09-78", "グレーブアクセント付きU小文字"),
        "'": ("1-09/1-09-79", "アキュートアクセント付きU小文字"),
        "^": ("1-09/1-09-80", "サーカムフレックスアクセント付きU小文字"),
        "_": ("1-09/1-09-92", "マクロン付きU小文字"),
        ":": ("1-09/1-09-81", "ダイエレシス付きU小文字"),
    },
    "y": {
        "'": ("1-09/1-09-82", "アキュートアクセント付きY小文字"),
        ":": ("1-09/1-09-84", "ダイエレシス付きY小文字"),
    },
}

# Decorations: note name -> (class, element).
_COMMAND_TABLE = {
    "傍点": ("sesame_dot", "em"),
    "白ゴマ傍点": ("white_sesame_dot", "em"),
    "丸傍点": ("black_circle", "em"),
    "白丸傍点": ("white_circle", "em"),
    "黒三角傍点": ("black_up-pointing_triangle", "em"),
    "白三角傍点": ("white_up-pointing_triangle", "em"),
    "二重丸傍点": ("bullseye", "em"),
    "蛇の目傍点": ("fisheye", "em"),
    "ばつ傍点": ("saltire", "em"),
    "傍線": ("underline_solid", "em"),
    "二重傍線": ("underline_double", "em"),
    "鎖線": ("underline_dotted", "em"),
    "破線": ("underline_dashed", "em"),
    "波線": ("underline_wave", "em"),
    "太字": ("futoji", "span"),
    "斜体": ("shatai", "span"),
    "下付き小文字": ("subscript", "sub"),
    "上付き小文字": ("superscript", "sup"),
    "行右小書き": ("superscript", "sup"),
    "行左小書き": ("subscript", "sub"),
}

_GAIJI_DIR = "../../../gaiji/"
# Inline headings: note -> (element, class, step of the id, a normal heading).
_INLINE_MIDASHI = {
    "大見出し": ("h3", "o-midashi", 100, True),
    "中見出し": ("h4", "naka-midashi", 10, True),
    "小見出し": ("h5", "ko-midashi", 1, True),
    "同行大見出し": ("h3", "dogyo-o-midashi", 100, False),
    "同行中見出し": ("h4", "dogyo-naka-midashi", 10, False),
    "同行小見出し": ("h5", "dogyo-ko-midashi", 1, False),
    "窓大見出し": ("h3", "mado-o-midashi", 100, False),
    "窓中見出し": ("h4", "mado-naka-midashi", 10, False),
    "窓小見出し": ("h5", "mado-ko-midashi", 1, False),
}
_KU, _NOJI, _DAKUTEN = "／", "＼", "″"  # くの字点 ／＼ and its voiced form ／″＼
_SYNTAX_ERROR = "注記を重ねる際の原則、「狭い範囲を先に、広い範囲を後に」が守られていません。リンク先の指針を参考に、書き方をあらためてください"
_DOUBLE_RUBY = "同じ箇所に2つのルビはつけられません"
_TRIPLE_RUBY = "1つの単語に3つのルビはつけられません"
_AOZORA_HOST = "aozora.gr.jp"
_INFO_MAIL = "info@" + _AOZORA_HOST  # the publisher's contact address, linked in old colophons
_HOME = "青空文庫（http://www." + _AOZORA_HOST + "/）"
_HOME_HTTPS = "青空文庫（https://www." + _AOZORA_HOST + "/）"  # linked too in the pages made since 2019
_OPENER = {"］": "［", "》": "《", "〕": "〔"}


# ---------------------------------------------------------------------------
# Tags: the converted notes. Strings and tags share the buffers of the parser.


class _Tag:
    def __str__(self) -> str:
        return ""


class _Inline(_Tag):
    pass


class _Block(_Tag):
    def __init__(self, parser):
        if parser is not None and not parser.block_allowed_context():
            parser.error(_SYNTAX_ERROR)

    def close_tag(self) -> str:
        return "</div>"


class _Multiline:
    """Marks a tag that opens a block over several lines."""


class _OnelineIndent:
    """Marks a tag that indents one line."""


class _Accent(_Inline):
    def __init__(self, parser, code: str, name: str):
        self.code, self.name = code, name

    def __str__(self):
        return f'<img src="{_GAIJI_DIR}{self.code}.png" alt="※({self.name})" class="gaiji" />'


class _Gaiji(_Inline):
    pass


class _EmbedGaiji(_Gaiji):
    def __init__(self, parser, folder: str, code: str, name: str | None):
        self.folder, self.code, self.name = folder, code, name

    def __str__(self):
        return f'<img src="{_GAIJI_DIR}{self.folder}/{self.code}.png" alt="※({_s(self.name)})" class="gaiji" />'


class _UnEmbedGaiji(_Gaiji):
    def __init__(self, parser, desc: str):
        self.desc = desc
        self.escaped = False  # set when the ※ went into a ruby base

    def __str__(self):
        return f'<span class="notes">［{self.desc}］</span>'


class _EditorNote(_Inline):
    def __init__(self, parser, desc: str):
        self.desc = desc

    def __str__(self):
        return f'<span class="notes">［＃{self.desc}］</span>'


class _Indent(_Block):
    pass


class _MultilineStyle(_Block, _Multiline):
    def __init__(self, parser, style: str):
        self.style = style
        super().__init__(parser)

    def __str__(self):
        return f'<div class="{self.style}">'


def _font_style(times: int, daisho: str) -> str | None:
    if times == 1:
        size = ""
    elif times == 2:
        size = "x-"
    elif times >= 3:
        size = "xx-"
    else:
        return None
    return size + ("large" if daisho == "dai" else "small")


class _FontSize(_Block, _Multiline):
    def __init__(self, parser, times: int, daisho: str):
        self.cls = f"{daisho}{times}"
        self.style = _font_style(times, daisho)
        super().__init__(parser)

    def __str__(self):
        return f'<div class="{self.cls}" style="font-size: {self.style};">'


class _Jizume(_Indent, _Multiline):
    def __init__(self, parser, width: str):
        self.w = width
        super().__init__(parser)

    def __str__(self):
        return f'<div class="jizume_{self.w}" style="width: {self.w}em">'


class _Keigakomi(_Block, _Multiline):
    def __init__(self, parser, size: int = 1):
        self.size = size
        super().__init__(parser)

    def __str__(self):
        return f'<div class="keigakomi" style="border: solid {self.size}px">'


class _MultilineYokogumi(_Block, _Multiline):
    def __str__(self):
        return '<div class="yokogumi">'


class _MultilineCaption(_Block, _Multiline):
    def __str__(self):
        return '<div class="caption">'


_MIDASHI = {"h5": "ko-midashi", "h4": "naka-midashi", "h3": "o-midashi"}
_MIDASHI_PREFIX = {"normal": "", "dogyo": "dogyo-", "mado": "mado-"}


def _midashi_level(size: str) -> tuple[str, int] | None:
    if "小" in size:
        return "h5", 1
    if "中" in size:
        return "h4", 10
    if "大" in size:
        return "h3", 100
    return None


class _MultilineMidashi(_Block, _Multiline):
    def __init__(self, parser, tag: str, inc: int, mtype: str):
        super().__init__(parser)
        self.tag, self.id = tag, parser.new_midashi_id(inc)
        self.cls = _MIDASHI_PREFIX[mtype] + _MIDASHI[tag]

    def __str__(self):
        return f'<{self.tag} class="{self.cls}"><a class="midashi_anchor" id="midashi{self.id}">'

    def close_tag(self):
        return f"</a></{self.tag}>"


class _Jisage(_Indent):
    def __init__(self, parser, width: str):
        self.width = width
        super().__init__(parser)

    def __str__(self):
        return f'<div class="jisage_{self.width}" style="margin-left: {self.width}em">'


class _OnelineJisage(_Jisage, _OnelineIndent):
    pass


class _MultilineJisage(_Jisage, _Multiline):
    pass


class _Chitsuki(_Indent):
    def __init__(self, parser, length: str):
        self.length = length
        super().__init__(parser)

    def __str__(self):
        return f'<div class="chitsuki_{self.length}" style="text-align:right; margin-right: {self.length}em">'


class _OnelineChitsuki(_Chitsuki, _OnelineIndent):
    pass


class _MultilineChitsuki(_Chitsuki, _Multiline):
    pass


def _is_block(elt) -> bool:
    if isinstance(elt, list):
        return any(_is_block(x) for x in elt)
    if isinstance(elt, str):
        return "<div" in elt
    return isinstance(elt, _Block)


class _ReferenceMentioned(_Inline):
    """An inline tag around earlier text (a front reference)."""

    target = None

    def check(self, parser):
        if parser is not None and _is_block(self.target):
            parser.error(_SYNTAX_ERROR)

    def target_string(self) -> str:
        t = self.target
        if isinstance(t, _ReferenceMentioned):
            return t.target_string()
        if isinstance(t, list):
            return "".join(x.target_string() if isinstance(x, _ReferenceMentioned) else _s(x) for x in t)
        return _s(t)


class _Midashi(_ReferenceMentioned):
    # t2hs.rb runs the block check before it sets the target: it never fires here.
    def __init__(self, parser, target, tag: str, inc: int, mtype: str):
        self.target = target
        self.tag, self.id = tag, parser.new_midashi_id(inc)
        self.cls = _MIDASHI_PREFIX[mtype] + _MIDASHI[tag]

    def __str__(self):
        return (f'<{self.tag} class="{self.cls}"><a class="midashi_anchor" id="midashi{self.id}">'
                f"{_s(self.target)}</a></{self.tag}>")


class _Ruby(_ReferenceMentioned):
    def __init__(self, parser, target, ruby, under_ruby=""):
        self.target, self.ruby, self.under_ruby = target, ruby, under_ruby
        self.check(parser)

    def __str__(self):
        return f"<ruby><rb>{_s(self.target)}</rb><rp>（</rp><rt>{_s(self.ruby)}</rt><rp>）</rp></ruby>"


class _Kunten(_Inline):
    pass


class _Kaeriten(_Kunten):
    def __init__(self, parser, string):
        self.string = string

    def __str__(self):
        return f'<sub class="kaeriten">{_s(self.string)}</sub>'


class _Okurigana(_Kunten):
    def __init__(self, parser, string):
        self.string = string

    def __str__(self):
        return f'<sup class="okurigana">{_s(self.string)}</sup>'


class _InlineSpan(_ReferenceMentioned):
    cls = ""

    def __init__(self, parser, target):
        self.target = target
        self.check(parser)

    def __str__(self):
        return f'<span class="{self.cls}">{_s(self.target)}</span>'


class _InlineKeigakomi(_InlineSpan):
    cls = "keigakomi"


class _InlineYokogumi(_InlineSpan):
    cls = "yokogumi"


class _InlineCaption(_InlineSpan):
    cls = "caption"


class _InlineFontSize(_ReferenceMentioned):
    def __init__(self, parser, target, times: int, daisho: str):
        self.target = target
        self.cls = f"{daisho}{times}"
        self.style = _font_style(times, daisho)
        self.check(parser)

    def __str__(self):
        return f'<span class="{self.cls}" style="font-size: {self.style};">{_s(self.target)}</span>'


class _Decorate(_ReferenceMentioned):
    def __init__(self, parser, target, html_class: str, html_tag: str):
        self.target = target
        self.open, self.close = f'<{html_tag} class="{html_class}">', f"</{html_tag}>"
        self.check(parser)

    def __str__(self):
        return self.open + _s(self.target) + self.close


class _DakutenKatakana(_Inline):
    def __init__(self, parser, n: str, katakana: str):
        self.n, self.katakana = n, katakana

    def __str__(self):
        # t2hs.rb writes the folder after a gaiji path that ends with "/": hence "//".
        return (f'<img src="{_GAIJI_DIR}/1-07/1-07-8{self.n}.png" '
                f'alt="※(濁点付き片仮名「{self.katakana}」、1-07-8{self.n})" class="gaiji" />')


class _Dir(_InlineSpan):
    def __str__(self):
        return f'<span dir="ltr">{_s(self.target)}</span>'


class _Img(_Inline):
    def __init__(self, parser, filename, css_class, alt, width, height):
        self.filename, self.css_class, self.alt = filename, css_class, alt
        self.width, self.height = width, height

    def __str__(self):
        return (f'<img class="{self.css_class}" width="{_s(self.width)}" height="{_s(self.height)}" '
                f'src="{self.filename}" alt="{self.alt}" />')


class _Burasage:
    """A hanging indent on the indent stack: the <div> each of its lines opens."""

    def __init__(self, tag: str):
        self.tag = tag


class _Compound(str):
    """The indent stack entry of a block that one note opened with several kinds.

    It reads as its last kind, as t2hs.rb keeps only that one; kinds lists them all.
    """

    kinds: tuple[str, ...] = ()

    @classmethod
    def of(cls, last: str, kinds: list[str]) -> _Compound:
        entry = cls(last)
        entry.kinds = tuple(kinds)
        return entry


_INDENT_NAMES = {
    "jisage": "字下げ", "chitsuki": "地付き", "keigakomi": "罫囲み", "caption": "キャプション",
    "jizume": "字詰め", "futoji": "太字", "shatai": "斜体", "sho": "小さな文字", "dai": "大きな文字",
}


def _indent_name(t) -> str:
    if isinstance(t, _Burasage):
        return t.tag
    return _INDENT_NAMES.get(t, t)


def _include_ruby(array) -> bool:
    for elt in array:
        if isinstance(elt, _Ruby):
            return True
        if isinstance(elt, _ReferenceMentioned):
            if isinstance(elt.target, list):
                if _include_ruby(elt.target):
                    return True
            elif isinstance(elt.target, _Ruby):
                return True
    return False


def _buf_is_blank(buf):
    for token in buf:
        if isinstance(token, str) and token != "":
            return False
        if isinstance(token, _OnelineIndent):
            return "inline"
    return True


def _terpri(buf) -> bool:
    flag = True
    for x in buf:
        if isinstance(x, _Multiline):
            flag = False
        elif x == "":
            pass
        else:
            return True
    return flag


def _append_str(parts: list, s: str) -> None:
    """parts[-1] += s, which CPython can do in place when the string is held once."""
    last = parts.pop()
    last += s
    parts.append(last)


def _rx_search(pattern: str, s: str) -> bool:
    """Ruby's s.match(pattern) with a string pattern (a regular expression)."""
    try:
        return re.search(pattern, s, re.M) is not None
    except re.error:
        return pattern in s


# ---------------------------------------------------------------------------
# Input


class _EOF:
    def __repr__(self):
        return "EOF"


EOF = _EOF()


# The lines between the two lines of dashes after the header are a legend if they say what the marks
# mean, in at most LEGEND_MAX lines; the longest legend in the library has 26. Two texts from 1999 divide
# their sections with such lines instead: 652 (1,123 lines of poems) and 664 (a preface of 15 lines).
LEGEND_MAX = 100
_LEGEND_WORDS = re.compile(r"記号|表記について|^(?:《》|［＃］|｜)：", re.M)


def _is_legend(block: list[str]) -> bool:
    return len(block) <= LEGEND_MAX and bool(_LEGEND_WORDS.search("\n".join(block)))


class _Stream:
    """Jstream of t2hs.rb: characters of one line at a time, then "\\r\\n"."""

    def __init__(self, lines: list[str]):
        self.lines = lines
        self.next = 0
        self.line = 0
        self.entry = False
        self.cur = ""
        self.pos = 0
        self.eof = not self.store()  # the buffer holds :eof

    def store(self) -> bool:
        if self.next >= len(self.lines):
            return False
        self.cur, self.pos = self.lines[self.next], 0
        self.next += 1
        self.entry = True
        return True

    def read_char(self):
        if self.eof:
            self.eof = False
            found = EOF
        elif self.pos < len(self.cur):
            found = self.cur[self.pos]
            self.pos += 1
        else:
            found = None
        if self.entry:
            self.line += 1
            self.entry = False
        if found is not None:
            return found
        if not self.store():
            self.cur, self.pos = "", 0
            self.eof = True
        return "\r\n"

    def peek_char(self, pos: int):
        if self.eof:
            return EOF if pos == 0 else "\r\n"
        i = self.pos + pos
        return self.cur[i] if i < len(self.cur) else "\r\n"

    def legend_span(self) -> tuple[int, int | None] | None:
        """Where a legend block starts and ends, in lines from the current one.

        None if the first line that is not blank is not a line of dashes; the end
        is None if no later line of dashes closes the block.
        """
        rest = self._rest()
        start = next((i for i, s in enumerate(rest) if s != ""), None)
        if start is None or not re.fullmatch("-+", rest[start]):
            return None
        end = next((i for i in range(start + 1, len(rest)) if re.fullmatch("-+", rest[i])), None)
        return start, end

    def dash_line_ahead(self) -> int | None:
        """How many lines after the current one the next line of dashes is, or None."""
        return next((i for i, s in enumerate(self._rest()) if re.fullmatch("-+", s)), None)

    def ahead(self, n: int) -> list[str]:
        """The next ``n`` lines, the rest of the current one first."""
        return self._rest()[:n]

    def _rest(self) -> list[str]:
        return ([] if self.eof else [self.cur[self.pos:]]) + self.lines[self.next:]


class _Context:
    """What all parsers of one document share."""

    def __init__(self):
        self.chuuki: dict[str, bool] = {}
        self.images: list[list] = []
        self.warnings: list[str] = []
        self.midashi_id = 0
        self.warichu_open = 0  # warichu spans opened and not yet closed: a nested parser may open one


class _Terminate(Exception):
    pass


class _RubyError(Exception):
    pass


_FRONTREF = re.compile("「([^「」]*(?:「.+」)*[^「」]*)」[に|は|の](「.+」の)*(.+)")
_IMG = re.compile("(.*)（(fig.+\\.png)(、横([0-9]+)×縦([0-9]+))*）入る")
_TAIL_END = re.compile(r"(<br />$|</p>$|</h[0-9]>$|<div.*>$|</div>$|^<[^>]*>$)", re.M)
_TAG = re.compile(r"<[^>]*>")
_IMG_ALT = re.compile(r'<img [^>]*?alt="([^"]*)"[^>]*/>')
_INNER_NOTE = re.compile(r'※?<span class="notes">.*?</span>|<img [^>]*/>')


# ---------------------------------------------------------------------------
# Parsers


class _Parser:
    """The parts of Aozora2Html that the parsers of nested notes use too."""

    def __init__(self, stream: _Stream, ctx: _Context, endchar):
        self.stream = stream
        self.ctx = ctx
        self.endchar = endchar
        self.out: list[str] = []
        self.section = "tail"
        self.buffer: list = []
        self.ruby_buf: list = [""]
        self.ruby_buf_type = None
        self.ruby_buf_protected = False
        self.style_stack: list[tuple[str, str]] = []
        self.indent_stack: list = []
        self.tag_stack: list[str] = []
        self.terprip = True
        self.noprint = False
        self.closed = False

    # messages
    def warn(self, msg: str, line: int | None = None) -> None:
        self.ctx.warnings.append(f"警告({self.stream.line if line is None else line}行目):{msg}")

    def error(self, msg: str, line: int | None = None) -> None:
        self.ctx.warnings.append(f"エラー({self.stream.line if line is None else line}行目):{msg}")

    def block_allowed_context(self) -> bool:
        return not self.style_stack

    def new_midashi_id(self, inc: int) -> int:
        self.ctx.midashi_id += inc
        return self.ctx.midashi_id

    # reading
    def read_char(self):
        return self.stream.read_char()

    def read_accent(self) -> list:
        return _AccentParser(self.stream, self.ctx).process()

    def read_to_nest(self, endchar: str) -> tuple[str, str, bool]:
        return _TagParser(self.stream, self.ctx, endchar).process()

    def parse_tail(self) -> None:
        char = self.read_char()
        check = True
        if char == "〔":
            check = False
            char = self.read_accent()
        elif char is self.endchar or char == self.endchar:
            self.closed = True
            raise _Terminate
        elif char == "※":
            char = self.dispatch_gaiji()
        elif char == "［":
            char = self.dispatch_aozora_command()
        elif char == _KU:
            self.assign_kunoji()
        elif char == "《":
            char = self.apply_ruby()
        if char == "\r\n":
            self.tail_output()
        elif char == "｜":
            self.ruby_buf_dump()
            self.ruby_buf_protected = True
        elif char is not None and char is not EOF:
            if check:
                self.illegal_char_check(char)
            self.push_chars(char)

    def tail_output(self) -> None:
        self.ruby_buf_dump()
        # join, unlike the line output of the body, does not bring back the ※ of a gaiji note
        string = "".join(_s(x) for x in self.buffer)
        self.ruby_buf = [""]
        self.buffer = []
        string = string.replace(_INFO_MAIL, f'<a href="mailto: {_INFO_MAIL}">{_INFO_MAIL}</a>')
        string = string.replace(_HOME, f'<a href="http://www.{_AOZORA_HOST}/">{_HOME}</a>')
        string = string.replace(_HOME_HTTPS, f'<a href="https://www.{_AOZORA_HOST}/">{_HOME_HTTPS}</a>')
        if _TAIL_END.search(string):
            self.out.append(string + "\r\n")
        else:
            self.out.append(string + "<br />\r\n")

    def illegal_char_check(self, char) -> None:
        if not isinstance(char, str):
            return
        found = _CHAR_WARNINGS.get(char)
        if found is None:
            found = _char_warnings(char)
            if len(char) == 1:
                _CHAR_WARNINGS[char] = found
        for msg in found:
            self.warn(msg)

    # buffers
    def ruby_buf_dump(self) -> None:
        if self.ruby_buf_protected:
            self.ruby_buf.insert(0, "｜")
            self.ruby_buf_protected = False
        rb = self.ruby_buf
        buf = self.buffer
        if rb and isinstance(rb[0], str) and buf and isinstance(buf[-1], str):
            _append_str(buf, rb[0])
            buf.extend(rb[1:])
        else:
            buf.extend(rb)
        self.ruby_buf = [""]

    def push_chars(self, obj) -> None:
        if isinstance(obj, list):
            for x in obj:
                self.push_chars(x)
        elif isinstance(obj, str):
            if len(obj) == 1:
                obj = _escape_html(obj)
            for ch in obj:
                self.push_char(ch)
        else:
            self.push_char(obj)

    def push_char(self, char) -> None:
        ctype = _char_type(char)
        rb = self.ruby_buf
        if ctype == "hankaku_terminate" and self.ruby_buf_type == "hankaku":
            if rb and isinstance(rb[-1], str):
                _append_str(rb, char)
            else:
                rb.append(char)
            self.ruby_buf_type = "else"
        elif self.ruby_buf_protected or (ctype != "else" and ctype == self.ruby_buf_type):
            if isinstance(char, str) and rb and isinstance(rb[-1], str):
                _append_str(rb, char)
            else:
                rb.append(char)
                rb.append("")
        else:
            self.ruby_buf_dump()
            self.ruby_buf_type = ctype
            self.ruby_buf = [char]

    # gaiji
    def dispatch_gaiji(self):
        if self.stream.peek_char(0) != "［":
            return "※"
        self.read_char()
        command, _raw, closed = self.read_to_nest("］")
        if not closed:
            return "※［" + command
        try_emb = self.kuten2png(command)
        if isinstance(try_emb, str):
            return self.escape_gaiji(command)
        return try_emb

    def kuten2png(self, substring: str):
        desc = re.sub("「※」[は|の]", "", substring)
        own = desc
        if "<" in desc:
            # A note inside this one is already a tag. t2hs.rb finds that note's code in
            # the tag and writes the tag into alt="", which breaks the page. Only this
            # note's own text names its code, and the alt text gets the inner image's alt.
            own = _TAG.sub("", _INNER_NOTE.sub("", desc))
            desc = _TAG.sub("", _IMG_ALT.sub(r"\1", desc))
        m = re.search("[12]-[0-9]{1,2}-[0-9]{1,2}", own)
        if m and "非0213外字" not in own and not re.search("※.*※", own):
            self.ctx.chuuki["newjis"] = True
            codes = [int(c) for c in m[0].split("-")]
            folder = "%1d-%02d" % (codes[0], codes[1])
            code = "%1d-%02d-%02d" % tuple(codes)
            # desc.gsub!("＃","") gives nil when there is no ＃: alt="※()"
            return _EmbedGaiji(self, folder, code, desc.replace("＃", "") if "＃" in desc else None)
        return substring

    def escape_gaiji(self, command: str) -> _UnEmbedGaiji:
        m = re.search("(?:＃)(.*)(?:、)(.*)", command)
        kanji, line = (m[1], m[2]) if m else (None, None)
        for entry in self.ctx.images:
            if entry[0] == kanji:
                entry.append(line)
                break
        else:
            self.ctx.images.append([kanji, line])
        return _UnEmbedGaiji(self, command)

    # notes
    def dispatch_aozora_command(self):
        if self.stream.peek_char(0) != "＃":
            return "［"
        self.read_char()
        command, raw, closed = self.read_to_nest("］")
        if not closed:
            return "［＃" + command
        if "折り返して" in command:
            return self.apply_burasage(command)
        if re.search("^ここから", command, re.M):
            return self.exec_block_start_command(re.sub("^ここから", "", command, count=1, flags=re.M))
        if re.search("^ここで", command, re.M):
            return self.exec_block_end_command(re.sub("^ここで", "", command, count=1, flags=re.M))
        if command in ("割り注", "割り注終わり"):  # t2hs.rb: any note with 割り注 in it
            return self.apply_warichu(command)
        if "字下げ" in command:
            return self.apply_jisage(command)
        if re.search("fig([0-9])+_([0-9])+\\.png", command):
            return self.exec_img_command(command, raw)
        if re.search("(左|下)に「(.*)」の(ルビ|注記|傍記)", command):
            return self.apply_rest_notes(command)
        if re.search("終わり$", command, re.M):
            return self.exec_inline_end_command(command)
        if re.search("^「.+」", command, re.M):
            return self.exec_frontref_command(command)
        if re.search("1-7-8[2345]", command):
            return self.apply_dakuten_katakana(command)
        if re.search("^([一二三四五六七八九十レ上中下甲乙丙丁天地人]+)$", command, re.M):
            return _Kaeriten(self, command)
        if re.search("^（(.+)）$", command, re.M):
            return _Okurigana(self, re.sub("[（）]", "", command))
        if re.search("(地付き|字上げ)(終わり)*$", command, re.M):
            return self.apply_chitsuki(command)
        if self.exec_inline_start_command(command):
            return None
        return self.apply_rest_notes(command)

    def apply_rest_notes(self, command: str) -> _EditorNote:
        self.ctx.chuuki["chuki"] = True
        return _EditorNote(self, command)

    def assign_kunoji(self) -> None:
        second = self.stream.peek_char(0)
        if second == _NOJI:
            self.ctx.chuuki["kunoji"] = True
        elif second == _DAKUTEN and self.stream.peek_char(1) == _NOJI:
            self.ctx.chuuki["dakutenkunoji"] = True

    def apply_ruby(self):
        protected = self.ruby_buf_protected
        self.ruby_buf_protected = False
        ruby, _raw, closed = self.read_to_nest("》")
        if not closed:
            self.ruby_buf_protected = protected
            return "《" + ruby
        if len(ruby) == 0:
            return "《》"
        ans = ""
        notes = []
        for token in self.ruby_buf:
            if isinstance(token, _UnEmbedGaiji):
                ans += "※"
                token.escaped = True
                notes.append(token)
            else:
                ans += _s(token)
        self.buffer.append(_Ruby(self, ans, ruby))
        self.buffer.extend(notes)
        self.ruby_buf = [""]
        return None

    # blocks
    def check_close_match(self, type_):
        last = self.indent_stack[-1] if self.indent_stack else None
        if isinstance(last, _Burasage):
            self.noprint = True
            ind = "jisage"
        else:
            ind = last
        return None if ind == type_ else _indent_name(type_)

    def implicit_close(self, type_) -> bool:
        """Close the open block unless type_ nests in it; true when a closing tag was popped."""
        if not self.indent_stack or not self.indent_stack[-1]:
            return False
        if self.check_close_match(type_):
            return False
        self.indent_stack.pop()
        if self.tag_stack:
            self.push_chars(self.tag_stack.pop())
            return True
        return False

    def ensure_close(self) -> None:
        if not self.indent_stack:
            return
        self.error(f"{_indent_name(self.indent_stack[-1])}中に本文が終了しました")
        while self.tag_stack:
            tag = self.tag_stack.pop()
            if tag:
                self.out.append(tag + "\r\n")
        self.indent_stack.clear()

    def explicit_close(self, type_) -> bool:
        top = self.indent_stack[-1] if self.indent_stack else None
        n = None if isinstance(top, _Compound) and type_ in top.kinds else self.check_close_match(type_)
        if n:
            self.error(f"{n}を閉じようとしましたが、{n}中ではありません")
            depth = None
            for i, entry in enumerate(reversed(self.indent_stack)):
                if ("jisage" if isinstance(entry, _Burasage) else entry) == type_ or type_ in getattr(entry, "kinds", ()):
                    depth = i
                    break
            if depth is None:
                return False
            for _ in range(depth):  # close the blocks opened inside it first
                self.indent_stack.pop()
                if self.tag_stack:
                    self.push_chars(self.tag_stack.pop())
        if self.tag_stack:
            self.push_chars(self.tag_stack.pop())
        return True

    def apply_burasage(self, command: str):
        if self.implicit_close("jisage"):
            self.terprip = False
            self.general_output()
        self.noprint = True  # always no print
        command = _convert_japanese_number(command)
        if "天付き" in command:
            m = re.search("折り返して([0-9]*)字下げ", command)
            if m is None:
                self.error(f"{command}の字数がわかりません")
            width = m[1] if m else ""
            tag = f'<div class="burasage" style="margin-left: {width}em; text-indent: -{width}em;">'
        else:
            m = re.search("([0-9]*)字下げ、折り返して([0-9]*)字下げ", command)
            left, indent = (m[1], m[2]) if m else (None, None)
            tag = (f'<div class="burasage" style="margin-left: {_s(indent)}em; '
                   f'text-indent: {_to_i(left) - _to_i(indent)}em;">')
        self.indent_stack.append(_Burasage(tag))
        self.tag_stack.append("")  # dummy
        return None

    def apply_jisage(self, command: str, block: bool = False):
        if "まで" in command or "終わり" in command:
            if not self.explicit_close("jisage"):
                return self.apply_rest_notes(command)
            self.indent_stack.pop()
            return None
        width = re.search("([0-9]*)(?:字下げ)", _convert_japanese_number(command))[1]
        if "この行" in command:
            self.buffer.insert(0, _OnelineJisage(self, width))
            return None
        alone = len(self.buffer) == 0 and self.stream.peek_char(0) == "\r\n"
        if alone or block:
            if alone:
                self.terprip = False
            else:  # t2hs.rb crashes: open the block, the text is its first line
                self.error(f"「ここから{command}」の後に本文があります")
            self.implicit_close("jisage")
            self.noprint = False  # adhook hack
            self.indent_stack.append("jisage")
            if not block:  # t2hs.rb keeps no closing tag for it: the div stayed open to the end
                self.tag_stack.append("</div>")
            return _MultilineJisage(self, width)
        self.buffer.insert(0, _OnelineJisage(self, width))
        return None

    def apply_warichu(self, command: str):
        if "終わり" in command:
            if not self.ctx.warichu_open:  # t2hs.rb writes a </span> that closes nothing
                self.warn(f"「{command}」に対応する割り注の始まりがありません")
                return self.apply_rest_notes(command)
            self.ctx.warichu_open -= 1
            if self.stream.peek_char(0) == "）":
                self.push_chars("</span>")
            else:
                self.push_chars("）")
                self.push_chars("</span>")
        else:
            check = self.ruby_buf[-1] if self.ruby_buf else None
            self.ctx.warichu_open += 1
            self.push_chars('<span class="warichu">')
            if not (isinstance(check, str) and re.search("（$", check, re.M)):
                self.push_chars("（")
        return None

    def apply_chitsuki(self, string: str, multiline: bool = False):
        if "ここで地付き終わり" in string or "ここで字上げ終わり" in string:
            if not self.explicit_close("chitsuki"):
                return self.apply_rest_notes(string)
            self.indent_stack.pop()
            return None
        m = re.search("([0-9]+)字", _convert_japanese_number(string))
        length = m[1] if m else "0"
        if multiline:
            self.implicit_close("chitsuki")
            self.indent_stack.append("chitsuki")
            return _MultilineChitsuki(self, length)
        return _OnelineChitsuki(self, length)

    def push_block_tag(self, tag, closing: str) -> str:
        if tag is None:  # t2hs.rb crashes
            return closing
        self.push_chars(tag)
        return closing + tag.close_tag()

    def exec_block_start_command(self, command: str):
        match = ""
        kinds = []  # the kinds this note opens that share one entry of the indent stack
        if "字下げ" in command:
            match = self.push_block_tag(self.apply_jisage(command, block=True), match)
            kinds += ["jisage"] if match else []
        elif re.search("(地付き|字上げ)$", command, re.M):
            match = self.push_block_tag(self.apply_chitsuki(command, True), match)
            kinds += ["chitsuki"] if match else []
        if "見出し" in command:
            level = _midashi_level(command)
            if level is None:
                self.error("未定義な見出しです")
            else:
                self.indent_stack.append("midashi")
                mtype = "dogyo" if "同行" in command else "mado" if "窓" in command else "normal"
                if mtype == "normal":
                    self.terprip = False
                match = self.push_block_tag(_MultilineMidashi(self, *level, mtype), match)
        if "字詰め" in command:
            if match != "":
                self.indent_stack.pop()
            w = re.search("([0-9]*)(?:字詰め)", _convert_japanese_number(command))[1]
            self.indent_stack.append("jizume")
            match = self.push_block_tag(_Jizume(self, w), match)
            kinds.append("jizume")
        for word, kind, make in (("横組み", "yokogumi", _MultilineYokogumi),
                                 ("罫囲み", "keigakomi", _Keigakomi),
                                 ("キャプション", "caption", _MultilineCaption)):
            if word in command:
                if match != "":
                    self.indent_stack.pop()
                self.indent_stack.append(kind)
                match = self.push_block_tag(make(self), match)
                kinds.append(kind)
        for word, kind in (("太字", "futoji"), ("斜体", "shatai")):
            if word in command:
                if match != "":
                    self.indent_stack.pop()
                match = self.push_block_tag(_MultilineStyle(self, kind), match)
                self.indent_stack.append(kind)
                kinds.append(kind)
        m = re.search("(.*)段階(..)な文字", command)
        if m:
            daisho = "sho" if m[2] == "小さ" else "dai"
            times = _to_i(_convert_japanese_number(m[1]))
            if _font_style(times, daisho) is None:
                self.error("文字サイズの指定が不正です")
            else:
                if match != "":
                    self.indent_stack.pop()
                match = self.push_block_tag(_FontSize(self, times, daisho), match)
                self.indent_stack.append(daisho)
                kinds.append(daisho)
        if match == "":
            if command == "割り注":  # an inline note written as a block (t2hs.rb: an editor note)
                return self.apply_warichu(command)
            return self.apply_rest_notes("ここから" + command)
        if len(kinds) > 1 and self.indent_stack and isinstance(self.indent_stack[-1], str):
            # The texts close such a block with any of its kinds, nearly always the first
            # (［＃ここで字下げ終わり］ after ［＃ここから２字下げ、２０字詰め］). t2hs.rb takes only
            # the last one, so the blocks stayed open and nested to the end of the text.
            self.indent_stack[-1] = _Compound.of(self.indent_stack[-1], kinds)
        self.tag_stack.append(match)
        return None

    def exec_block_end_command(self, command: str):
        mode = None
        if "字下げ" in command:
            mode = "jisage"
        elif re.search("(地付き|字上げ)終わり$", command, re.M):
            mode = "chitsuki"
        else:
            for word, kind in (("見出し", "midashi"), ("字詰め", "jizume"), ("横組み", "yokogumi"),
                               ("罫囲み", "keigakomi"), ("キャプション", "caption"), ("太字", "futoji"),
                               ("斜体", "shatai"), ("大きな文字", "dai"), ("小さな文字", "sho")):
                if word in command:
                    mode = kind
                    break
        if mode and self.explicit_close(mode):
            match = self.indent_stack.pop() if self.indent_stack else None
            if match:
                if not isinstance(match, _Burasage):
                    self.terprip = False
                return None
        if command == "割り注終わり" and self.ctx.warichu_open:
            return self.apply_warichu(command)
        return self.apply_rest_notes("ここで" + command)

    # inline styles
    def exec_inline_start_command(self, command: str) -> bool:
        heading = _INLINE_MIDASHI.get(command)
        if command == "注記付き":
            self.style_stack.append((command, "</ruby>"))
            self.push_char("<ruby><rb>")
        elif command == "縦中横":
            self.style_stack.append((command, "</span>"))
            self.push_char('<span dir="ltr">')
        elif command in ("罫囲み", "横組み", "キャプション"):
            cls = {"罫囲み": "keigakomi", "横組み": "yokogumi", "キャプション": "caption"}[command]
            self.style_stack.append((command, "</span>"))
            self.push_chars(f'<span class="{cls}">')
        elif heading:
            tag, cls, inc, normal = heading
            self.style_stack.append((command, f"</a></{tag}>"))
            if normal:
                self.terprip = False
            self.push_chars(f'<{tag} class="{cls}"><a class="midashi_anchor" id="midashi{self.new_midashi_id(inc)}">')
        elif m := re.search("(.*)段階(..)な文字", command):
            times = _to_i(_convert_japanese_number(m[1]))
            daisho = "sho" if "小" in m[2] else "dai"
            size = _font_style(times, daisho)
            if size is None:
                self.error("文字サイズの指定が不正です")
                return False
            self.style_stack.append((command, "</span>"))
            self.push_chars(f'<span class="{daisho}{times}" style="font-size: {size};">')
        else:
            key, cls_filter = self.direction(command, command)
            found = _COMMAND_TABLE.get(key)
            if not found:
                return False
            self.style_stack.append((command, f"</{found[1]}>"))
            if found[1] == "em":
                self.ctx.chuuki["em"] = True
            self.push_chars(f'<{found[1]} class="{cls_filter(found[0])}">')
        return True

    @staticmethod
    def direction(command: str, judged: str | None = None):
        """Split 右に/左に/上に/下に off a decoration; the filter adapts its class.

        Whether it is a dot or a line is read from judged, or from the rest of the command.
        """
        m = re.search("(右|左|上|下)に(.*)", command)
        if not m:
            return command, lambda x: x
        d, com = m[1], m[2]
        judged = com if judged is None else judged
        if "点" in judged:
            if d in ("左", "下"):
                return com, lambda x: x + "_after"
        elif "線" in judged:
            if d in ("左", "上"):
                return com, lambda x: x.replace("under", "over", 1)
        return com, lambda x: x

    def close_style(self, entry, ruby: str | None = None, forced: bool = False) -> None:
        """Push the end of an inline style; ruby is the text of 「…」の注記付き終わり."""
        if ruby is not None:
            self.push_char(f"</rb><rp>（</rp><rt>{ruby}</rt><rp>）</rp></ruby>")
        elif forced and entry[0] == "注記付き":
            self.push_char("</rb><rp>（</rp><rt></rt><rp>）</rp></ruby>")
        else:
            self.push_chars(entry[1])

    def exec_inline_end_command(self, command: str):
        encount = command.replace("終わり", "", 1)
        if encount == "本文":
            # force to finish main_text
            self.section = "tail"
            self.ensure_close()
            self.noprint = True
            self.out.append('</div>\r\n<div class="after_text">\r\n<hr />\r\n')
            return None
        m = re.search("「(.*)」の注記付き", encount)

        def ending(name):
            """None if encount does not end the style name, else (ruby text or None,)."""
            if "注記付き" in encount and name == "注記付き":
                return (m[1] if m else "",)
            if _rx_search(encount, name):
                return (None,)
            return None

        top = self.style_stack[-1][0] if self.style_stack else None
        how = ending(top) if top is not None else None
        if how:
            self.close_style(self.style_stack.pop(), how[0])
            return None
        if top is None:
            self.error(f"{encount}を閉じようとしましたが、{encount}中ではありません")
        else:
            self.error(f"{encount}を終了しようとしましたが、{top}中です")
        for i in range(len(self.style_stack) - 2, -1, -1):
            how = ending(self.style_stack[i][0])
            if how:
                while len(self.style_stack) > i + 1:  # close the styles opened inside it first
                    self.close_style(self.style_stack.pop(), forced=True)
                self.close_style(self.style_stack.pop(), how[0])
                return None
        return self.apply_rest_notes(command)

    def exec_img_command(self, command: str, raw: str):
        m = _IMG.search(raw)
        if not m:
            return self.apply_rest_notes(command)
        alt, src, _wh, width, height = m.groups()
        # t2hs.rb writes the raw text into alt="": a " in a caption ended the attribute
        return _Img(self, src, "photo" if "写真" in alt else "illustration", _escape_html(alt), width, height)

    # front references
    def exec_frontref_command(self, command: str):
        m = _FRONTREF.search(command)
        if m:
            reference, spec1, spec2 = m.groups()
            spec = spec1 + spec2 if spec1 else spec2
            found = self.search_front_reference(reference)
            if found:
                tmp = self.exec_style(found, spec)
                if tmp is not None:
                    return tmp
                self.recovery_front_reference(found)
        return self.apply_rest_notes(command)

    def search_front_reference(self, string: str):
        """Take the text that ends the buffers and reads string; a list of its parts, or a false value."""
        popped = []  # parts taken off for a partial match, put back on failure
        while True:
            if len(string) == 0:
                result = False
                break
            sb = self.ruby_buf if len(self.ruby_buf) != 0 else self.buffer
            last = sb[-1] if sb else None
            if isinstance(last, str):
                if last == "":
                    sb.pop()  # not put back on failure, as in t2hs.rb
                    continue
                if _rb_ends(last, string):
                    sb.pop()
                    sb.append(_rb_cut(last, string))
                    result = [string]
                    break
                if _rb_ends(string, last):
                    popped.append((sb, sb.pop()))
                    string = _rb_cut(string, last)
                    continue
                result = None
                break
            if isinstance(last, (_ReferenceMentioned, _Accent)):
                # The note quotes an accent letter as its image tag, as it reads it with the
                # same parser: t2hs.rb never matches the tag, and ［＃「〔ki:〕」は縦中横］ failed.
                inner = last.target_string() if isinstance(last, _ReferenceMentioned) else str(last)
                if inner == string:
                    sb.pop()
                    result = [last]
                    break
                if _rb_ends(string, inner):
                    popped.append((sb, sb.pop()))
                    string = _rb_cut(string, inner)
                    continue
                result = None
                break
            result = False  # a gaiji note or another tag ends the buffer
            break
        if result:
            return result + [tmp for _sb, tmp in reversed(popped)]
        for sb, tmp in reversed(popped):
            sb.append(tmp)
        return False if popped else result

    def recovery_front_reference(self, reference) -> None:
        for elt in reference:
            if len(self.ruby_buf) > 0:
                if isinstance(self.ruby_buf[-1], str) and isinstance(elt, str):
                    self.ruby_buf[-1] += elt
                else:
                    self.ruby_buf.append(elt)
            elif self.buffer and isinstance(self.buffer[-1], str):
                if isinstance(elt, str):
                    self.buffer[-1] += elt
                else:
                    self.buffer.append(elt)
            else:
                self.ruby_buf.append(elt)

    def rearrange_ruby(self, targets, upper_ruby, under_ruby=""):
        if not _include_ruby(targets):
            return targets, upper_ruby, under_ruby
        new_targets = []
        new_upper = upper_ruby if upper_ruby != "" else []
        new_under = under_ruby if under_ruby != "" else []
        if len(new_upper) > 1 and len(new_under) > 1:
            raise _RubyError(_TRIPLE_RUBY)
        for x in targets:
            if isinstance(x, _Ruby):
                if isinstance(x.target, list):
                    raise _RubyError(_DOUBLE_RUBY)  # inner ruby is already complex
                if x.ruby != "":
                    if not isinstance(new_upper, list):
                        raise _RubyError(_DOUBLE_RUBY)
                    new_upper.append(x.ruby)
                else:
                    if not isinstance(new_under, list):
                        raise _RubyError(_DOUBLE_RUBY)
                    new_under.append(x.under_ruby)
                new_targets.append(x.target)
            elif isinstance(x, _ReferenceMentioned) and isinstance(x.target, list):
                tar, up, un = self.rearrange_ruby(x.target, "", "")
                for y in tar:  # rotation: one copy of the tag for each part
                    tmp = copy.copy(x)
                    tmp.target = y
                    new_targets.append(tmp)
                for new, got in ((new_under, un), (new_upper, up)):
                    if isinstance(new, list):
                        if isinstance(got, list):
                            new.extend(got)
                    elif len(_s(got)) > 0:
                        raise _RubyError(_DOUBLE_RUBY)
            else:
                new_targets.append(x)
                if isinstance(new_under, list):
                    new_under.append("")
                if isinstance(new_upper, list):
                    new_upper.append("")
        return new_targets, new_upper, new_under

    def rearrange_ruby_tag(self, targets, upper_ruby, under_ruby=""):
        try:
            target, upper, under = self.rearrange_ruby(targets, upper_ruby, under_ruby)
        except _RubyError as e:
            self.error(str(e))
            return None
        return _Ruby(self, target, upper, under)

    def exec_style(self, targets, command: str):
        try_kuten = self.kuten2png(command)
        if not isinstance(try_kuten, str):
            return try_kuten
        if "縦中横" in command:
            return _Dir(self, targets)
        if "横組み" in command:
            return _InlineYokogumi(self, targets)
        if "罫囲み" in command:
            return _InlineKeigakomi(self, targets)
        if "キャプション" in command:
            return _InlineCaption(self, targets)
        if "返り点" in command:
            return _Kaeriten(self, targets)
        if "訓点送り仮名" in command:
            return _Okurigana(self, targets)
        if "見出し" in command:
            level = _midashi_level(command)
            if level is None:
                self.error("未定義な見出しです")
                return None
            mtype = "dogyo" if "同行" in command else "mado" if "窓" in command else "normal"
            if mtype == "normal":
                self.terprip = False
            return _Midashi(self, targets, *level, mtype)
        if m := re.search("(.*)段階(..)な文字", command):
            times = _to_i(_convert_japanese_number(m[1]))
            daisho = "sho" if "小" in m[2] else "dai"
            if _font_style(times, daisho) is None:
                self.error("文字サイズの指定が不正です")
                return None
            return _InlineFontSize(self, targets, times, daisho)
        if m := re.search("(左|下)に「([^」]*)」の(ルビ|注記)", command):
            if len(targets) == 1 and isinstance(targets[0], _Ruby):
                tag = targets[0]
                if tag.under_ruby == "":
                    tag.under_ruby = m[2]
                    return tag
                self.error(_TRIPLE_RUBY)
                return None
            return self.rearrange_ruby_tag(targets, "", m[2])
        if m := re.search("「(.+?)」の注記", command):
            return self.rearrange_ruby_tag(targets, m[1])
        if m := re.search("「(.)」の傍記", command):
            # aozora2html's fix: t2hs.rb crashes here
            return self.rearrange_ruby_tag(targets, "&nbsp;".join([m[1]] * len(_s(targets))))
        key, cls_filter = self.direction(command)
        found = _COMMAND_TABLE.get(key)
        if not found:
            return None
        if found[1] == "em":
            self.ctx.chuuki["em"] = True
        return _Decorate(self, targets, cls_filter(found[0]), found[1])

    def apply_dakuten_katakana(self, command: str):
        n = re.search("1-7-8([2345])", command)[1]
        frontref = {"2": "ワ゛", "3": "ヰ゛", "4": "ヱ゛", "5": "ヲ゛"}[n]
        found = self.search_front_reference(frontref)
        if found:
            return _DakutenKatakana(self, n, _s(found))
        return self.apply_rest_notes(command)

    def general_output(self):
        raise NotImplementedError


class _TagParser(_Parser):
    """Reads a nested note up to endchar and returns its text and the raw input."""

    def __init__(self, stream, ctx, endchar):
        super().__init__(stream, ctx, endchar)
        self.raw = ""

    def read_char(self):
        c = self.stream.read_char()
        if isinstance(c, str):
            self.raw += c
        return c

    def read_to_nest(self, endchar):
        ans = super().read_to_nest(endchar)
        self.raw += ans[1]
        return ans

    def parse(self) -> None:
        nxt = self.stream.peek_char(0)
        if nxt == "\r\n" or nxt is EOF:
            # t2hs.rb crashes here: keep what was read as text
            self.error(f"「{_OPENER.get(self.endchar, '')}」に対応する「{self.endchar}」がないまま行が終わりました")
            raise _Terminate
        self.parse_tail()

    def general_output(self):
        self.ruby_buf_dump()
        ans = ""
        for s in self.buffer:
            if isinstance(s, _UnEmbedGaiji) and not s.escaped:
                ans += "※"  # bring back the ※ of the gaiji note
            ans += _s(s)
        return ans, self.raw

    def process(self):
        try:
            while True:
                self.parse()
        except _Terminate:
            pass
        ans, raw = self.general_output()
        return ans, raw, self.closed


class _AccentParser(_Parser):
    """Reads an accent decomposition 〔…〕 up to 〕 or the line end; returns a list of parts."""

    def __init__(self, stream, ctx):
        super().__init__(stream, ctx, "〕")
        self.encount_accent = False

    def parse(self) -> None:
        first = self.read_char()
        found = _ACCENT_TABLE.get(first) if isinstance(first, str) else None
        if found:
            found2 = found.get(self.stream.peek_char(0))
            if isinstance(found2, dict):
                found3 = found2.get(self.stream.peek_char(1))
                if found3:
                    first = _Accent(self, *found3)
                    self.encount_accent = True
                    self.ctx.chuuki["accent"] = True
                    self.read_char()
                    self.read_char()
            elif found2:
                first = _Accent(self, *found2)
                self.encount_accent = True
                self.read_char()
                self.ctx.chuuki["accent"] = True
        if first == "※":
            first = self.dispatch_gaiji()
        elif first == "［":
            first = self.dispatch_aozora_command()
        elif first == _KU:
            self.assign_kunoji()
        elif first == "《":
            first = self.apply_ruby()
        if first == "\r\n":
            # the line end is taken: the next line goes on in the same output line
            if self.encount_accent:
                self.warn("アクセント分解の亀甲括弧の始めと終わりが、行中で揃っていません")
            raise _Terminate
        if first == "〕":
            self.closed = True
            raise _Terminate
        if first == "｜":
            self.ruby_buf_dump()
            self.ruby_buf_protected = True
        elif first is EOF:
            raise _Terminate
        elif first != "" and first is not None:
            self.illegal_char_check(first)
            self.push_chars(first)

    def general_output(self):
        self.ruby_buf_dump()
        if not self.encount_accent:
            self.buffer.insert(0, "〔")
        if self.closed and not self.encount_accent:
            self.buffer.append("〕")
        elif not self.closed:
            self.buffer.append("<br />\r\n")
        return self.buffer

    def process(self) -> list:
        try:
            while True:
                self.parse()
        except _Terminate:
            pass
        return self.general_output()


def _head(title: str, dc_title: str, dc_creator: str) -> str:
    return (
        '<?xml version="1.0" encoding="Shift_JIS"?>\r\n'
        '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN"\r\n'
        '    "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">\r\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ja" >\r\n'
        "<head>\r\n"
        '\t<meta http-equiv="Content-Type" content="text/html;charset=Shift_JIS" />\r\n'
        '\t<meta http-equiv="content-style-type" content="text/css" />\r\n'
        '\t<link rel="stylesheet" type="text/css" href="../../aozora.css" />\r\n'
        f"\t{title}\r\n"
        '\t<script type="text/javascript" src="../../jquery-1.4.2.min.js"></script>\r\n'
        '  <link rel="Schema.DC" href="http://purl.org/dc/elements/1.1/" />\r\n'
        f'\t<meta name="DC.Title" content="{dc_title}" />\r\n'
        f'\t<meta name="DC.Creator" content="{dc_creator}" />\r\n'
        '\t<meta name="DC.Publisher" content="青空文庫" />\r\n'
        "</head>\r\n"
        "<body>\r\n"
        '<div class="metadata">\r\n'
    )


def _gaiji_row(k: str, v: str) -> str:
    """A row of the gaiji table: t2hs.rb writes these lines with LF line ends."""
    return (
        "\t\t\t<tr>\n"
        "\t\t\t\t<td>\n"
        f"\t\t\t\t{k}\n"
        "\t\t\t\t</td>\n"
        "\t\t\t\t<td>&nbsp;&nbsp;</td>\n"
        "\t\t\t\t<td>\n"
        f"{v}\t\t\t\t</td>\n"
        "\t\t\t\t<!--\n"
        "\t\t\t\t<td>\n"
        f'\t\t\t\t\u3000\u3000<img src="../../../gaiji/others/xxxx.png" alt="{k}" width=32 height=32 />\n'
        "\t\t\t\t</td>\n"
        "\t\t\t\t-->\n"
        "\t\t\t</tr>\n"
    )


def _header_element_type(string: str) -> str | None:
    if string.startswith(("Translated by ", "Retold by ")):  # the English translations
        return "translator"
    original = True
    for ch in string:
        code = _sjis_hex(ch)
        if code is None or not ("00" <= code <= "7f" or "8140" <= code <= "8258" or "839f" <= code <= "8491"):
            original = False
            break
    if original:
        return "original"
    if re.search("[校訂|編|編集|編集校訂|校訂編集]$", string, re.M):  # a character class, as in t2hs.rb
        return "editor"
    if re.search("編訳$", string, re.M):
        return "henyaku"
    if re.search("訳$|[ 　]やく$", string, re.M):  # 「おおくぼゆう　やく」 in picture books
        return "translator"
    if re.search("(?:編纂|校注)$", string, re.M):  # 「鈴木行三校訂・編纂」「鵜月洋校注」
        return "editor"
    if re.search("訳[註注]$|訳[ 　]+[A-Za-z]", string, re.M):  # 「箭内亙訳註」「石波杏訳　Kyo Ishinami」
        return "translator"
    return None


class _Root(_Parser):
    """Aozora2Html: the whole document."""

    def __init__(self, stream, ctx):
        super().__init__(stream, ctx, EOF)
        self.section = "head"
        self.header: list[str] = []

    def process(self) -> None:
        try:
            while True:
                self.parse()
        except _Terminate:
            pass
        self.tail_output()  # final call
        self.hyoki()
        self.out.append('<div id="card">\r\n<hr />\r\n<br />\r\n')
        self.out.append('<a href="JavaScript:goLibCard();" id="goAZLibCard">●図書カード</a>')
        self.out.append('<script type="text/javascript" src="../../contents.js"></script>\r\n')
        self.out.append('<script type="text/javascript" src="../../golibcard.js"></script>\r\n')
        self.out.append("</div>")
        self.out.append("</body>\r\n</html>\r\n")

    def parse(self) -> None:
        section = self.section
        if section == "body":
            self.parse_body()
        elif section == "tail":
            self.parse_tail()
        elif section == "head":
            self.parse_header()
        elif section == "head_end":
            self.judge_chuuki()
        else:
            self.parse_chuuki()

    def read_line(self) -> tuple[str, bool]:
        buf = []
        while True:
            char = self.read_char()
            if char == "\r\n":
                break
            if char is EOF:
                return "".join(buf), True
            buf.append(char)
        self.buffer = []
        return "".join(buf), False

    # header
    def parse_header(self) -> None:
        string, eof = self.read_line()
        if eof:
            # t2hs.rb crashes when the file ends in the header
            self.warn("予期せぬファイル終端")
            if string:
                self.header.append(string)
            self.process_header()
            raise _Terminate
        if string == "":  # an empty line ends the header
            self.section = "head_end"
            self.process_header()
        elif self.header and re.fullmatch("-+", string):
            # no empty line before the legend: the line of dashes ends the header
            self.warn("ヘッダーの後に空行がありません")
            self.process_header()
            end = self.stream.dash_line_ahead()
            if end is not None and _is_legend(self.stream.ahead(end)):
                self.section = "chuuki_in"
            else:
                self.section = "body"
                self.out.append(f"<br />\r\n{string}<br />\r\n")
        else:
            # escaped like the body text (t2hs.rb writes the header lines raw)
            self.header.append(_escape_html(re.sub("《.*?》", "", string.replace("｜", ""))))

    def process_person(self, string: str, info: dict) -> str:
        kind = _header_element_type(string)
        if kind not in ("editor", "translator", "henyaku"):
            kind = "author"
        info[kind] = string
        return kind

    def process_header(self) -> None:
        h = self.header
        info: dict[str, str | None] = {"title": h[0] if h else None}
        extra: dict[str, list[tuple[str, str]]] = {}  # lines t2hs.rb has no slot for: (class, text) after an attr
        n = len(h)
        people = ("editor", "translator", "henyaku")
        if n == 2:
            self.process_person(h[1], info)
        elif n == 3:
            if _header_element_type(h[1]) == "original":
                info["original_title"] = h[1]
                self.process_person(h[2], info)
            elif self.process_person(h[2], info) == "author":
                info["subtitle"] = h[1]
            else:
                info["author"] = h[1]
        elif n == 4:
            if _header_element_type(h[1]) == "original":
                info["original_title"] = h[1]
            else:
                info["subtitle"] = h[1]
            if self.process_person(h[3], info) == "author":
                if "subtitle" not in info:
                    info["subtitle"] = h[2]
                else:  # t2hs.rb wrote the third line over the second: keep both
                    kind = "original_title" if _header_element_type(h[2]) == "original" else "subtitle"
                    extra["subtitle"] = [(kind, h[2])]
            else:
                info["author"] = h[2]
        elif n == 5 and _header_element_type(h[3]) in people and _header_element_type(h[4]) in people:
            # two people after the author (「海野十三訳」「大久保ゆう改訳」)
            info["original_title" if _header_element_type(h[1]) == "original" else "subtitle"] = h[1]
            info["author"] = h[2]
            self.process_person(h[3], info)
            kind = _header_element_type(h[4])
            if kind in info:
                extra[kind] = [("editor-translator" if kind == "henyaku" else kind, h[4])]
            else:
                info[kind] = h[4]
        elif n in (5, 6):
            info["original_title"] = h[1]
            info["subtitle"] = h[2]
            if n == 6:
                info["original_subtitle"] = h[3]
            info["author"] = h[n - 2]
            if self.process_person(h[n - 1], info) == "author":
                # t2hs.rb stops; keep the first author and list the second after it
                self.error("parser encounted author twice")
                info["author"] = h[n - 2]
                extra["author"] = [("author", h[n - 1])]

        title = "<title>" + _s(info.get("author")) + "".join(" " + t for _, t in extra.get("author", []))
        for attr in ("translator", "editor", "henyaku", "title", "original_title", "subtitle", "original_subtitle"):
            found = info.get(attr)
            if found is not None:
                title = title + " " + found if found != "" else found
            for _, text in extra.get(attr, []):
                title += " " + text
        title += "</title>"

        out = self.out
        out.append(_head(title, _s(info["title"]), _s(info.get("author"))))
        out.append(f'<h1 class="title">{_s(info["title"])}</h1>\r\n')
        for attr, cls in (("original_title", None), ("subtitle", None), ("original_subtitle", None),
                          ("author", None), ("editor", None), ("translator", None),
                          ("henyaku", "editor-translator")):
            found = info.get(attr)
            if found is not None:
                out.append(f'<h2 class="{cls or attr}">{found}</h2>\r\n')
            for kind, text in extra.get(attr, []):
                out.append(f'<h2 class="{kind}">{text}</h2>\r\n')
        out.append('<br />\r\n<br />\r\n</div>\r\n<div id="contents" style="display:none"></div><div class="main_text">')

    def judge_chuuki(self) -> None:
        """Is the header followed by the legend between lines of dashes?"""
        i = 0
        while True:
            c = self.stream.peek_char(i)
            if c == "-":
                i += 1
                continue
            if c == "\r\n":
                span = self.stream.legend_span()
                if span and span[1] is not None and _is_legend(self.stream.ahead(span[1])[span[0] + 1:]):
                    if i == 0:
                        self.warn("ヘッダーの後の空行から、二つ目の区切り線までを読み飛ばします", self.stream.line + 1)
                    self.section = "chuuki"
                    return
                # t2hs.rb skips to the second line of dashes, or reads to the end
                # of the file and crashes: read the lines as the body
                if span is None:
                    self.error("ヘッダーの後に空行が続き、区切り線がありません", self.stream.line + 1)
                elif span[1] is None:
                    self.error("記号の説明を閉じる区切り線がありません", self.stream.line + 1)
                else:
                    self.warn("区切り線の間が記号の説明ではないので、区切り線を本文として読みます",
                              self.stream.line + 1)
            self.section = "body"
            self.out.append("<br />\r\n")
            return

    def parse_chuuki(self) -> None:
        string, eof = self.read_line()
        if eof:
            raise _Terminate
        if re.search("^-+$", string, re.M):
            self.section = "chuuki_in" if self.section == "chuuki" else "body"

    # body
    def parse_body(self) -> None:
        char = self.read_char()
        check = True
        if char == "〔":
            check = False
            char = self.read_accent()
        elif char == "底":
            if len(self.buffer) == 0:
                self.ending_check()
        elif char == "※":
            char = self.dispatch_gaiji()
        elif char == "［":
            char = self.dispatch_aozora_command()
        elif char == _KU:
            self.assign_kunoji()
        elif char == "《":
            char = self.apply_ruby()
        if char == "\r\n":
            self.general_output()
        elif char == "｜":
            self.ruby_buf_dump()
            self.ruby_buf_protected = True
        elif char is EOF:
            self.warn("予期せぬファイル終端")
            raise _Terminate
        elif char is not None:
            if check:
                self.illegal_char_check(char)
            self.push_chars(char)

    def ending_check(self) -> None:
        if self.stream.peek_char(0) == "本" and self.stream.peek_char(1) == "：":
            self.section = "tail"
            self.ensure_close()
            self.out.append('</div>\r\n<div class="bibliographical_information">\r\n<hr />\r\n<br />\r\n')

    def general_output(self) -> None:
        if self.style_stack:
            self.error(f"{self.style_stack[-1][0]}中に改行されました。改行をまたぐ要素にはブロック表記を用いてください")
            while self.style_stack:  # close them at the line end
                self.close_style(self.style_stack.pop(), forced=True)
        # a line that only holds an indent note is not printed
        if self.noprint:
            self.noprint = False
            return
        self.ruby_buf_dump()
        buf = self.buffer
        self.ruby_buf = [""]
        self.buffer = []
        tail = []
        indent_type = _buf_is_blank(buf)
        terprip = _terpri(buf) and self.terprip
        self.terprip = True
        out = self.out
        burasage = self.indent_stack[-1] if self.indent_stack and isinstance(self.indent_stack[-1], _Burasage) else None
        if burasage and not indent_type:
            out.append(burasage.tag)
        for s in buf:
            if isinstance(s, _OnelineIndent):
                tail.insert(0, s.close_tag())
            elif isinstance(s, _UnEmbedGaiji) and not s.escaped:
                out.append("※")  # bring back the ※ of the gaiji note
            out.append(_s(s))
        if burasage:
            out.extend(tail)
            if indent_type == "inline":
                out.append("\r\n")
            elif indent_type and terprip:
                out.append("<br />\r\n")
            elif indent_type:  # nothing opened on this line (a heading): t2hs.rb wrote a stray </div>
                out.append("\r\n")
            else:
                out.append("</div>\r\n")
        elif tail:
            out.extend(tail)
            out.append("\r\n")
        elif terprip:
            out.append("<br />\r\n")
        else:
            out.append("\r\n")

    def hyoki(self) -> None:
        out = self.out
        table = self.ctx.chuuki
        out.append('<br />\r\n</div>\r\n<div class="notation_notes">\r\n<hr />\r\n<br />\r\n●表記について<br />\r\n<ul>\r\n')
        out.append("\t<li>このファイルは W3C 勧告 XHTML1.1 にそった形式で作成されています。</li>\r\n")
        if table.get("chuki"):
            out.append("\t<li>［＃…］は、入力者による注を表す記号です。</li>\r\n")
        if table.get("kunoji"):
            if table.get("dakutenkunoji"):
                out.append(f"\t<li>「くの字点」は「{_KU}{_NOJI}」で、「濁点付きくの字点」は「{_KU}{_DAKUTEN}{_NOJI}」で表しました。</li>\r\n")
            else:
                out.append(f"\t<li>「くの字点」は「{_KU}{_NOJI}」で表しました。</li>\r\n")
        elif table.get("dakutenkunoji"):
            out.append(f"\t<li>「濁点付きくの字点」は「{_KU}{_DAKUTEN}{_NOJI}」で表しました。</li>\r\n")
        if table.get("newjis"):
            out.append("\t<li>「くの字点」をのぞくJIS X 0213にある文字は、画像化して埋め込みました。</li>\r\n")
        if table.get("accent"):
            out.append("\t<li>アクセント符号付きラテン文字は、画像化して埋め込みました。</li>\r\n")
        if self.ctx.images:
            out.append("\t<li>この作品には、JIS X 0213にない、以下の文字が用いられています。（数字は、底本中の出現「ページ-行」数。）"
                       "これらの文字は本文内では「※［＃…］」の形で示しました。</li>\r\n</ul>\r\n<br />\r\n"
                       '\t\t<table class="gaiji_list">\r\n')
            for k, *v in self.ctx.images:
                out.append(_gaiji_row(_s(k), "、".join(_s(x) for x in v)))
            out.append("\t\t</table>\r\n")
        else:
            out.append("</ul>\r\n")
        out.append("</div>\r\n")
