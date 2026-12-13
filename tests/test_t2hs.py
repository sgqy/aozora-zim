"""Tests for aozora_zim.t2hs.

Most cases are ported from the tests of aozorahack/aozora2html (CC0-1.0) and
keep their expected strings. Where aozora2html stops with an error, the port
records a warning and goes on, so those cases check the warning and the
recovered output. Where t2hs.rb, the reference of the port, differs from
aozora2html, the expectation follows t2hs.rb and a comment says why. Personal
names in the original texts are replaced by placeholders. The cases for numeric
character references (use_unicode, use_jisx0213) are left out: t2hs.rb writes
none.
"""

from __future__ import annotations

import pytest

from aozora_zim import t2hs
from aozora_zim.t2hs import to_xhtml

HEADER = "作品名\r\n作者名\r\n\r\n"
COLOPHON = "底本：「作品集」出版社\r\n"
MAIN_START = '<div class="main_text"><br />\r\n'
MAIN_END = '</div>\r\n<div class="bibliographical_information">'


def body(snippet: str) -> tuple[str, list[str]]:
    """Wrap a body snippet (with its line ends) in a header and a colophon.

    Returns the converted body lines and the warnings. The snippet starts on line 4.
    """
    res = to_xhtml(HEADER + snippet + COLOPHON)
    start = res.xhtml.index(MAIN_START) + len(MAIN_START)
    return res.xhtml[start:res.xhtml.index(MAIN_END)], res.warnings


def _lines(src: str) -> list[str]:
    lines = src.split("\n")
    if lines[-1] == "":
        lines.pop()
    return [s.removesuffix("\r") for s in lines]


def stream(src: str) -> t2hs._Stream:
    return t2hs._Stream(_lines(src))


def root(src: str) -> t2hs._Root:
    """A parser over src, as Aozora2Html.new(StringIO.new(src)) in the Ruby tests."""
    return t2hs._Root(stream(src), t2hs._Context())


def tail(src: str) -> tuple[str, list[str]]:
    """parse_text of the Ruby tests: src is parsed as the colophon section."""
    parser = root(src)
    parser.section = "tail"
    try:
        while True:
            parser.parse()
    except t2hs._Terminate:
        pass
    return "".join(parser.out), parser.ctx.warnings


class StubParser:
    """The stub parser of the Ruby tag tests."""

    def block_allowed_context(self) -> bool:
        return True

    def new_midashi_id(self, inc: int) -> int:
        return 2

    def error(self, msg: str) -> None:
        raise AssertionError(msg)


@pytest.fixture
def g_dir(monkeypatch):
    """The gaiji folder of the Ruby tests."""
    monkeypatch.setattr(t2hs, "_GAIJI_DIR", "g_dir/")


# ---------------------------------------------------------------------------
# test_command_parse.rb and test_ruby_parse.rb: one line parsed as the colophon

TAIL_CASES = {
    # The Ruby test reads back U+2014 for the Shift_JIS dash 0x815C; cp932 gives U+2015.
    "command1": (
        "テスト―※［＃濁点付き片仮名ワ、1-7-82］テスト\r\n",
        'テスト―<img src="../../../gaiji/1-07/1-07-82.png" alt="※(濁点付き片仮名ワ、1-7-82)" class="gaiji" />テスト<br />\r\n',
    ),
    "command2": (
        "繁雑な日本の 〔e'tiquette〕 も、\r\n",
        '繁雑な日本の <img src="../../../gaiji/1-09/1-09-63.png" alt="※(アキュートアクセント付きE小文字)" class="gaiji" />tiquette も、<br />\r\n',
    ),
    "command3": (
        "〔Sito^t qu'on le touche il re'sonne.〕\r\n",
        'Sit<img src="../../../gaiji/1-09/1-09-74.png" alt="※(サーカムフレックスアクセント付きO小文字)" class="gaiji" />t q<img src="../../../gaiji/1-09/1-09-79.png" alt="※(アキュートアクセント付きU小文字)" class="gaiji" />on le touche il r<img src="../../../gaiji/1-09/1-09-63.png" alt="※(アキュートアクセント付きE小文字)" class="gaiji" />sonne.<br />\r\n',
    ),
    "command4": (
        "presqu'〔i^le〕\r\n",
        'presqu\'<img src="../../../gaiji/1-09/1-09-68.png" alt="※(サーカムフレックスアクセント付きI小文字)" class="gaiji" />le<br />\r\n',
    ),
    "command5": (
        "［二十歳の 〔E'tude〕］\r\n",
        '［二十歳の <img src="../../../gaiji/1-09/1-09-32.png" alt="※(アキュートアクセント付きE)" class="gaiji" />tude］<br />\r\n',
    ),
    "command6": ("責［＃「責」に白ゴマ傍点］空文庫\r\n", '<em class="white_sesame_dot">責</em>空文庫<br />\r\n'),
    "command7": (
        "［＃丸傍点］青空文庫で読書しよう［＃丸傍点終わり］。\r\n",
        '<em class="black_circle">青空文庫で読書しよう</em>。<br />\r\n',
    ),
    "command8": (
        "この形は傍線［＃「傍線」に傍線］と書いてください。\r\n",
        'この形は<em class="underline_solid">傍線</em>と書いてください。<br />\r\n',
    ),
    "command9": (
        "［＃左に鎖線］青空文庫で読書しよう［＃左に鎖線終わり］。\r\n",
        '<em class="overline_dotted">青空文庫で読書しよう</em>。<br />\r\n',
    ),
    "command10": (
        "「クリス、宇宙航行委員会が選考［＃「選考」は太字］するんだ。きみは志願できない。待つ［＃「待つ」は太字］んだ」\r\n",
        '「クリス、宇宙航行委員会が<span class="futoji">選考</span>するんだ。きみは志願できない。<span class="futoji">待つ</span>んだ」<br />\r\n',
    ),
    "command11": (
        "Which, teaching us, hath this exordium: Nothing from nothing ever yet was born.［＃「Nothing from nothing ever yet was born.」は斜体］\r\n",
        'Which, teaching us, hath this exordium: <span class="shatai">Nothing from nothing ever yet was born.</span><br />\r\n',
    ),
    "warichu": (
        "［＃割り注］価は四百円であった。［＃割り注終わり］\r\n",
        '<span class="warichu">（価は四百円であった。）</span><br />\r\n',
    ),
    "warichu2": (
        "飽海郡南平田村大字飛鳥［＃割り注］東は字大林四三七［＃改行］西は字神内一一一ノ一［＃割り注終わり］\r\n",
        '飽海郡南平田村大字飛鳥<span class="warichu">（東は字大林四三七<span class="notes">［＃改行］</span>西は字神内一一一ノ一）</span><br />\r\n',
    ),
    "teisei1": (
        "吹喋［＃「喋」に「ママ」の注記］\r\n",
        "吹<ruby><rb>喋</rb><rp>（</rp><rt>ママ</rt><rp>）</rp></ruby><br />\r\n",
    ),
    "teisei2": (
        "紋附だとか［＃「紋附だとか」は底本では「絞附だとか」］\r\n",
        '紋附だとか<span class="notes">［＃「紋附だとか」は底本では「絞附だとか」］</span><br />\r\n',
    ),
    "teisei3": (
        "私は籠《ざる》［＃ルビの「ざる」は底本では「さる」］をさげ\r\n",
        '私は<ruby><rb>籠</rb><rp>（</rp><rt>ざる</rt><rp>）</rp></ruby><span class="notes">［＃ルビの「ざる」は底本では「さる」］</span>をさげ<br />\r\n',
    ),
    "teisei4": (
        "広場へに［＃「広場へに」はママ］店でもだそう。\r\n",
        '広場へに<span class="notes">［＃「広場へに」はママ］</span>店でもだそう。<br />\r\n',
    ),
    "teisei5": (
        "お湯《ゆう》［＃ルビの「ゆう」はママ］\r\n",
        'お<ruby><rb>湯</rb><rp>（</rp><rt>ゆう</rt><rp>）</rp></ruby><span class="notes">［＃ルビの「ゆう」はママ］</span><br />\r\n',
    ),
    "tcy": ("米機Ｂ29［＃「29」は縦中横］の編隊は、\r\n", '米機Ｂ<span dir="ltr">29</span>の編隊は、<br />\r\n'),
    "tcy2": (
        "［＃縦中横］（※［＃ローマ数字1、1-13-21］）［＃縦中横終わり］\r\n",
        '<span dir="ltr">（<img src="../../../gaiji/1-13/1-13-21.png" alt="※(ローマ数字1、1-13-21)" class="gaiji" />）</span><br />\r\n',
    ),
    "kogaki": (
        "それ以上である。（５）［＃「（５）」は行右小書き］\r\n",
        'それ以上である。<sup class="superscript">（５）</sup><br />\r\n',
    ),
    "uetsuki": ("22［＃「2」は上付き小文字］\r\n", '2<sup class="superscript">2</sup><br />\r\n'),
    "bouki": (
        "支部長の顔にさっと血が流れ［＃「血が流れ」に「×」の傍記］た\r\n",
        "支部長の顔にさっと<ruby><rb>血が流れ</rb><rp>（</rp><rt>×&nbsp;×&nbsp;×&nbsp;×</rt><rp>）</rp></ruby>た<br />\r\n",
    ),
    "chuuki_with_tortoise_brackets": (
        "二万五千六百尺［＃「尺」に「〔呎〕」の注記］の雪峰\r\n",
        "二万五千六百<ruby><rb>尺</rb><rp>（</rp><rt>〔呎〕</rt><rp>）</rp></ruby>の雪峰<br />\r\n",
    ),
    "ruby": (
        "グリーンランドの中央部八千尺の氷河地帯にあるといわれる、［＃横組み］“Ser-mik-Suah《セルミク・シュアー》”［＃横組み終わり］の冥路《よみじ》の国。\r\n",
        'グリーンランドの中央部八千尺の氷河地帯にあるといわれる、<span class="yokogumi">“<ruby><rb>Ser-mik-Suah</rb><rp>（</rp><rt>セルミク・シュアー</rt><rp>）</rp></ruby>”</span>の<ruby><rb>冥路</rb><rp>（</rp><rt>よみじ</rt><rp>）</rp></ruby>の国。<br />\r\n',
    ),
    "ruby1": (
        "青空文庫《あおぞらぶんこ》\r\n",
        "<ruby><rb>青空文庫</rb><rp>（</rp><rt>あおぞらぶんこ</rt><rp>）</rp></ruby><br />\r\n",
    ),
    "ruby1b": ("身装《みなり》\r\n", "<ruby><rb>身装</rb><rp>（</rp><rt>みなり</rt><rp>）</rp></ruby><br />\r\n"),
    "ruby2": (
        "霧の｜ロンドン警視庁《スコットランドヤード》\r\n",
        "霧の<ruby><rb>ロンドン警視庁</rb><rp>（</rp><rt>スコットランドヤード</rt><rp>）</rp></ruby><br />\r\n",
    ),
    "ruby2b": (
        "いかにも最｜猛者《もさ》のように\r\n",
        "いかにも最<ruby><rb>猛者</rb><rp>（</rp><rt>もさ</rt><rp>）</rp></ruby>のように<br />\r\n",
    ),
    "ruby3": (
        "〆切《しめきり》を逃れるために、市ヶ谷《いちがや》から転々《てんてん》と、居を移した。\r\n",
        "<ruby><rb>〆切</rb><rp>（</rp><rt>しめきり</rt><rp>）</rp></ruby>を逃れるために、<ruby><rb>市ヶ谷</rb><rp>（</rp><rt>いちがや</rt><rp>）</rp></ruby>から<ruby><rb>転々</rb><rp>（</rp><rt>てんてん</rt><rp>）</rp></ruby>と、居を移した。<br />\r\n",
    ),
    "ruby4": (
        "水鉢を置いた※［＃「木＋靈」、第3水準1-86-29］子窓《れんじまど》の下には\r\n",
        '水鉢を置いた<ruby><rb><img src="../../../gaiji/1-86/1-86-29.png" alt="※(「木＋靈」、第3水準1-86-29)" class="gaiji" />子窓</rb><rp>（</rp><rt>れんじまど</rt><rp>）</rp></ruby>の下には<br />\r\n',
    ),
    "ruby5": (
        "それが彼の 〔E'tude〕《エチュード》 だった。\r\n",
        'それが彼の <ruby><rb><img src="../../../gaiji/1-09/1-09-32.png" alt="※(アキュートアクセント付きE)" class="gaiji" />tude</rb><rp>（</rp><rt>エチュード</rt><rp>）</rp></ruby> だった。<br />\r\n',
    ),
    "ruby6": (
        "青空文庫［＃「青空文庫」の左に「あおぞらぶんこ」のルビ］\r\n",
        '青空文庫<span class="notes">［＃「青空文庫」の左に「あおぞらぶんこ」のルビ］</span><br />\r\n',
    ),
    "ruby7": (
        "青空文庫《あおぞらぶんこ》［＃「青空文庫」の左に「aozora bunko」のルビ］\r\n",
        '<ruby><rb>青空文庫</rb><rp>（</rp><rt>あおぞらぶんこ</rt><rp>）</rp></ruby><span class="notes">［＃「青空文庫」の左に「aozora bunko」のルビ］</span><br />\r\n',
    ),
    "ruby8": (
        "大空文庫［＃「大空文庫」に「ママ」の注記］\r\n",
        "<ruby><rb>大空文庫</rb><rp>（</rp><rt>ママ</rt><rp>）</rp></ruby><br />\r\n",
    ),
    "ruby9": (
        "大空文庫［＃「大空文庫」の左に「ママ」の注記］\r\n",
        '大空文庫<span class="notes">［＃「大空文庫」の左に「ママ」の注記］</span><br />\r\n',
    ),
    "ruby10": (
        "大空文庫《あおぞらぶんこ》［＃「大空文庫」の左に「ママ」の注記］\r\n",
        '<ruby><rb>大空文庫</rb><rp>（</rp><rt>あおぞらぶんこ</rt><rp>）</rp></ruby><span class="notes">［＃「大空文庫」の左に「ママ」の注記］</span><br />\r\n',
    ),
    "ruby12": (
        "［＃注記付き］名※［＃二の字点、1-2-22］［＃「（銘々）」の注記付き終わり］\r\n",
        '<ruby><rb>名<img src="../../../gaiji/1-02/1-02-22.png" alt="※(二の字点、1-2-22)" class="gaiji" /></rb><rp>（</rp><rt>（銘々）</rt><rp>）</rp></ruby><br />\r\n',
    ),
}


@pytest.mark.parametrize("src,expected", TAIL_CASES.values(), ids=TAIL_CASES.keys())
def test_parse_tail(src, expected):
    assert tail(src) == (expected, [])


def test_parse_ruby11_double_ruby():
    # aozora2html stops; here the second ruby becomes an editor note
    out, warnings = tail("大空文庫《あおぞらぶんこ》［＃「大空文庫」に「ママ」の注記］\r\n")
    assert warnings == ["エラー(1行目):同じ箇所に2つのルビはつけられません"]
    assert out == ('<ruby><rb>大空文庫</rb><rp>（</rp><rt>あおぞらぶんこ</rt><rp>）</rp></ruby>'
                   '<span class="notes">［＃「大空文庫」に「ママ」の注記］</span><br />\r\n')


def test_parse_command_bouten_on_unembed_gaiji():
    # The published files show t2hs.rb's output (aozora2html before PR #118): a front
    # reference cannot match a gaiji note, so the note stays an editor note.
    out, _ = body("※［＃「てへん＋夸」、37-下-12］［＃「※［＃「てへん＋夸」、37-下-12］」に傍点］門は崩れ\r\n")
    assert out == ('※<span class="notes">［＃「てへん＋夸」、37-下-12］</span>'
                   '<span class="notes">［＃「※<span class="notes">［＃「てへん＋夸」、37-下-12］</span>」に傍点］</span>'
                   "門は崩れ<br />\r\n")


def test_parse_command_gaiji_unicode():
    # test_parse_command_unicode without use_unicode: a gaiji note with no JIS X 0213 code
    res = to_xhtml(HEADER + "※［＃「衄のへん＋卩」、U+5379、287-2］\r\n" + COLOPHON)
    assert '<div class="main_text"><br />\r\n※<span class="notes">［＃「衄のへん＋卩」、U+5379、287-2］</span><br />\r\n' in res.xhtml
    assert "\t\t\t\t「衄のへん＋卩」、U+5379\n" in res.xhtml
    assert "\t\t\t\t<td>\n287-2\t\t\t\t</td>\n" in res.xhtml


# ---------------------------------------------------------------------------
# test_aozora2html.rb


def test_line_number():
    s = stream("a\r\nb\r\nc\r\n")
    assert s.line == 0
    assert (s.read_char(), s.line) == ("a", 1)
    assert (s.read_char(), s.line) == ("\r\n", 1)
    assert (s.read_char(), s.line) == ("b", 2)
    assert (s.read_char(), s.line) == ("\r\n", 2)
    assert (s.read_char(), s.line) == ("c", 3)


def test_read_line():
    assert root("ab\r\nc\r\n").read_line() == ("ab", False)


def test_char_type():
    assert t2hs._char_type(t2hs._EmbedGaiji(None, "foo", "1-2-3", "name")) == "kanji"
    assert t2hs._char_type(t2hs._UnEmbedGaiji(None, "foo")) == "kanji"
    assert t2hs._char_type(t2hs._Accent(None, "123", "abc")) == "hankaku"
    assert t2hs._char_type(t2hs._Okurigana(None, "abc")) == "else"
    assert t2hs._char_type(t2hs._InlineKeigakomi(None, "abc")) == "else"
    assert t2hs._char_type(t2hs._DakutenKatakana(None, "1", "abc")) == "katakana"
    for ch, kind in (("あ", "hiragana"), ("っ", "hiragana"), ("ヴ", "katakana"), ("ー", "katakana"),
                     ("Ａ", "zenkaku"), ("ｗ", "zenkaku"), ("z", "hankaku"), ("漢", "kanji"),
                     ("!", "hankaku_terminate"), ("？", "else"), ("Å", "else")):
        assert t2hs._char_type(ch) == kind, ch


def test_read_char():
    assert stream("／＼\r\n").read_char() == "／" == t2hs._KU


@pytest.mark.parametrize("char,message", [
    ("#", "警告(123行目):1バイトの「#」が使われています"),
    ("♯", "警告(123行目):注記記号の誤用の可能性がある、「♯」が使われています"),
    ("①", "警告(123行目):JIS外字「①」が使われています"),
    ("あ", None),
])
def test_illegal_char_check(char, message):
    parser = root("\r\n")
    parser.stream.line = 123
    parser.illegal_char_check(char)
    assert parser.ctx.warnings == ([message] if message else [])


@pytest.mark.parametrize("src,expected", [
    ("三字下げ", "3字下げ"), ("十字下げ", "10字下げ"), ("十二字下げ", "12字下げ"), ("二十字下げ", "20字下げ"),
    ("二〇字下げ", "20字下げ"), ("二十三字下げ", "23字下げ"), ("２字下げ", "2字下げ"),
    # test_utils.rb
    ("１", "1"), ("２", "2"), ("８", "8"), ("９", "9"), ("１０", "10"), ("１１", "11"), ("一", "1"), ("二", "2"),
    ("八", "8"), ("九", "9"), ("十", "10"), ("一〇", "10"), ("十一", "11"), ("一一", "11"), ("十三", "13"),
    ("十九", "19"), ("二十", "20"), ("二十四", "24"), ("二四", "24"),
])
def test_convert_japanese_number(src, expected):
    assert t2hs._convert_japanese_number(src) == expected


def test_kuten2png():
    parser = root("abc\r\n")
    assert str(parser.kuten2png("＃「てへん＋劣」、第3水準1-84-77")) == \
        '<img src="../../../gaiji/1-84/1-84-77.png" alt="※(「てへん＋劣」、第3水準1-84-77)" class="gaiji" />'
    assert str(parser.kuten2png("＃二の字点、1-2-22")) == \
        '<img src="../../../gaiji/1-02/1-02-22.png" alt="※(二の字点、1-2-22)" class="gaiji" />'
    assert str(parser.kuten2png("＃ファイナルシグマ、1-6-57")) == \
        '<img src="../../../gaiji/1-06/1-06-57.png" alt="※(ファイナルシグマ、1-6-57)" class="gaiji" />'
    assert parser.kuten2png("＃「口＋世」、151-23") == "＃「口＋世」、151-23"


def test_terpri():
    tag = t2hs._MultilineMidashi(root("abc\r\n"), "h5", 1, "normal")
    assert t2hs._terpri([]) is True
    assert t2hs._terpri([""]) is True
    assert t2hs._terpri(["a"]) is True
    assert t2hs._terpri([tag]) is False
    assert t2hs._terpri([tag, tag]) is False
    assert t2hs._terpri([tag, "", ""]) is False
    assert t2hs._terpri(["", tag, ""]) is False
    assert t2hs._terpri([tag, "a"]) is True
    assert t2hs._terpri(["a", tag]) is True


def test_new_midashi_id():
    parser = root("abc\r\n")
    midashi_id = parser.new_midashi_id(1)
    assert parser.new_midashi_id(1) == midashi_id + 1
    assert parser.new_midashi_id(t2hs._midashi_level("小")[1]) == midashi_id + 2
    assert parser.new_midashi_id(t2hs._midashi_level("中")[1]) == midashi_id + 12
    assert parser.new_midashi_id(t2hs._midashi_level("大")[1]) == midashi_id + 112
    assert t2hs._midashi_level("？") is None


def test_apply_midashi():
    out, warnings = body("［＃中見出し］見出し［＃中見出し終わり］\r\n［＃大見出し］見出し［＃大見出し終わり］\r\n")
    assert out == ('<h4 class="naka-midashi"><a class="midashi_anchor" id="midashi10">見出し</a></h4>\r\n'
                   '<h3 class="o-midashi"><a class="midashi_anchor" id="midashi110">見出し</a></h3>\r\n')
    assert warnings == []


def test_tcy():
    # aozora2html stops; here the note is closed at the line end
    out, warnings = body("［＃縦中横］（※［＃ローマ数字1、1-13-21］）\r\n")
    assert warnings == ["エラー(4行目):縦中横中に改行されました。改行をまたぐ要素にはブロック表記を用いてください"]
    assert out == ('<span dir="ltr">（<img src="../../../gaiji/1-13/1-13-21.png" alt="※(ローマ数字1、1-13-21)" '
                   'class="gaiji" />）</span><br />\r\n')


def test_ensure_close():
    # aozora2html stops; here the block is closed before the colophon
    res = to_xhtml(HEADER + "［＃ここから５字下げ］\r\n底本： test\r\n")
    assert res.warnings == ["エラー(5行目):字下げ中に本文が終了しました"]
    assert ('<div class="main_text"><br />\r\n<div class="jisage_5" style="margin-left: 5em">\r\n</div>\r\n'
            '</div>\r\n<div class="bibliographical_information">\r\n<hr />\r\n<br />\r\n底本： test<br />\r\n') in res.xhtml


def test_ending_check():
    parser = root("本文\r\n\r\n底本：test\r\n")
    for _ in range(5):
        parser.parse_body()
    assert "".join(parser.out) == \
        '本文<br />\r\n<br />\r\n</div>\r\n<div class="bibliographical_information">\r\n<hr />\r\n<br />\r\n'


def test_invalid_closing():
    # aozora2html stops; here the note is kept as an editor note
    out, warnings = body("［＃ここで太字終わり］\r\n")
    assert warnings == ["エラー(4行目):太字を閉じようとしましたが、太字中ではありません"]
    assert out == '<span class="notes">［＃ここで太字終わり］</span><br />\r\n'


def test_invalid_nest():
    # aozora2html stops; here the inner style is closed first
    out, warnings = body("［＃太字］［＃傍線］あ［＃太字終わり］\r\n")
    assert warnings == ["エラー(4行目):太字を終了しようとしましたが、傍線中です"]
    assert out == '<span class="futoji"><em class="underline_solid">あ</em></span><br />\r\n'


def test_command_do():
    out, warnings = body("［＃ここから太字］\r\nテスト。\r\n［＃ここで太字終わり］\r\n")
    assert out == '<div class="futoji">\r\nテスト。<br />\r\n</div>\r\n'
    assert warnings == []


# ---------------------------------------------------------------------------
# test_header.rb

HEAD = (
    '<?xml version="1.0" encoding="Shift_JIS"?>\r\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN"\r\n'
    '    "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">\r\n<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ja" >\r\n'
    '<head>\r\n\t<meta http-equiv="Content-Type" content="text/html;charset=Shift_JIS" />\r\n'
    '\t<meta http-equiv="content-style-type" content="text/css" />\r\n'
    '\t<link rel="stylesheet" type="text/css" href="../../aozora.css" />\r\n\t{title}\r\n'
    '\t<script type="text/javascript" src="../../jquery-1.4.2.min.js"></script>\r\n'
    '  <link rel="Schema.DC" href="http://purl.org/dc/elements/1.1/" />\r\n'
    '\t<meta name="DC.Title" content="{dc_title}" />\r\n\t<meta name="DC.Creator" content="{dc_creator}" />\r\n'
    '\t<meta name="DC.Publisher" content="青空文庫" />\r\n</head>\r\n<body>\r\n<div class="metadata">\r\n'
)


def head(title: str, dc_title: str, dc_creator: str) -> str:
    return HEAD.replace("{title}", title).replace("{dc_title}", dc_title).replace("{dc_creator}", dc_creator)


def test_header_to_html():
    res = to_xhtml("武装せる市街\r\n作者名\r\n\r\n本文\r\n")
    expected = (head("<title>作者名 武装せる市街</title>", "武装せる市街", "作者名")
                + '<h1 class="title">武装せる市街</h1>\r\n<h2 class="author">作者名</h2>\r\n<br />\r\n<br />\r\n'
                + '</div>\r\n<div id="contents" style="display:none"></div><div class="main_text">')
    assert res.xhtml.startswith(expected)


def test_build_title2():
    res = to_xhtml("題名\r\n副題の文\r\n作者名　Author Name\r\n訳者名訳\r\n\r\n本文\r\n")
    assert "\t<title>作者名　Author Name 訳者名訳 題名 副題の文</title>\r\n" in res.xhtml
    assert ('<h1 class="title">題名</h1>\r\n<h2 class="subtitle">副題の文</h2>\r\n'
            '<h2 class="author">作者名　Author Name</h2>\r\n<h2 class="translator">訳者名訳</h2>\r\n') in res.xhtml


# ---------------------------------------------------------------------------
# test_tag_parser.rb and test_aozora_accent_parser.rb


def tag_parse(src: str, endchar: str) -> str:
    command, _raw, _closed = t2hs._TagParser(stream(src), t2hs._Context(), endchar).process()
    return command


def test_tag_parser_katakana():
    assert tag_parse("テスト！あいうえお\r\n", "！") == "テスト"


def test_tag_parser_bouten():
    src = "腹がへっても［＃「腹がへっても」に傍点］、ひもじゅうない［＃「ひもじゅうない」に傍点］とかぶりを振っている…\r\n"
    assert tag_parse(src, "…") == \
        '<em class="sesame_dot">腹がへっても</em>、<em class="sesame_dot">ひもじゅうない</em>とかぶりを振っている'


def test_tag_parser_gaiji(g_dir):
    assert tag_parse("※［＃「てへん＋劣」、第3水準1-84-77］…\r\n", "…") == \
        '<img src="g_dir/1-84/1-84-77.png" alt="※(「てへん＋劣」、第3水準1-84-77)" class="gaiji" />'
    assert tag_parse("※［＃「口＋世」、ページ数-行数］…\r\n", "…") == \
        '※<span class="notes">［＃「口＋世」、ページ数-行数］</span>'
    assert tag_parse("※［＃二の字点、1-2-22］…\r\n", "…") == \
        '<img src="g_dir/1-02/1-02-22.png" alt="※(二の字点、1-2-22)" class="gaiji" />'


def test_tag_parser_kaeriten():
    assert tag_parse("自［＃二］女王國［＃一］東度［＃レ］海千餘里。…\r\n", "…") == \
        '自<sub class="kaeriten">二</sub>女王國<sub class="kaeriten">一</sub>東度<sub class="kaeriten">レ</sub>海千餘里。'


def test_accent_parser(g_dir):
    parsed = t2hs._AccentParser(stream("〔e'tiquette〕\r\n"), t2hs._Context()).process()
    assert t2hs._s(parsed) == '〔<img src="g_dir/1-09/1-09-63.png" alt="※(アキュートアクセント付きE小文字)" class="gaiji" />tiquette'


def test_accent_parser_invalid():
    ctx = t2hs._Context()
    t2hs._AccentParser(stream("〔e'tiquette\r\n"), ctx).process()
    assert ctx.warnings == ["警告(1行目):アクセント分解の亀甲括弧の始めと終わりが、行中で揃っていません"]


# ---------------------------------------------------------------------------
# test_jstream.rb


def test_jstream_read_char():
    s = stream("aあ５\r\n％\\b\r\n")
    for expected in ("a", "あ", "５", "\r\n", "％", "\\", "b", "\r\n"):
        assert s.read_char() == expected
    assert s.read_char() is t2hs.EOF
    # t2hs.rb's Jstream goes on with "\r\n" and :eof in turn (aozora2html: :eof only)
    assert s.read_char() == "\r\n"
    assert s.read_char() is t2hs.EOF


def test_jstream_peek_char():
    s = stream("aあ５\r\n％\\b\r\n")
    assert [s.peek_char(i) for i in range(4)] == ["a", "あ", "５", "\r\n"]
    assert s.read_char() == "a"
    assert s.peek_char(0) == "あ"
    assert s.read_char() == "あ"
    assert s.read_char() == "５"
    assert s.read_char() == "\r\n"
    assert [s.peek_char(i) for i in range(4)] == ["％", "\\", "b", "\r\n"]


# ---------------------------------------------------------------------------
# test_utils.rb


def test_create_font_size():
    assert t2hs._font_style(1, "sho") == "small"
    assert t2hs._font_style(1, "dai") == "large"
    assert t2hs._font_style(2, "sho") == "x-small"
    assert t2hs._font_style(2, "dai") == "x-large"
    assert t2hs._font_style(3, "sho") == "xx-small"
    assert t2hs._font_style(4, "sho") == "xx-small"
    assert t2hs._font_style(0, "sho") is None


def test_create_midashi_tag():
    assert t2hs._midashi_level("小")[0] == "h5"
    assert t2hs._midashi_level("中")[0] == "h4"
    assert t2hs._midashi_level("大")[0] == "h3"
    assert t2hs._midashi_level("標準") is None


# ---------------------------------------------------------------------------
# The tests of the tags (test_*_tag.rb)

P = StubParser()


def test_decorate_tag():
    tag = t2hs._Decorate(P, "テスト", "foo", "span")
    assert isinstance(tag, t2hs._ReferenceMentioned)
    assert str(tag) == '<span class="foo">テスト</span>'


def test_dir_tag():
    assert str(t2hs._Dir(P, "テスト")) == '<span dir="ltr">テスト</span>'


def test_editor_note_tag():
    assert str(t2hs._EditorNote(None, "注記のテスト")) == '<span class="notes">［＃注記のテスト］</span>'


@pytest.mark.parametrize("times,daisho,expected", [
    (1, "dai", '<div class="dai1" style="font-size: large;">'),
    (2, "dai", '<div class="dai2" style="font-size: x-large;">'),
    (3, "sho", '<div class="sho3" style="font-size: xx-small;">'),
])
def test_font_size_tag(times, daisho, expected):
    tag = t2hs._FontSize(P, times, daisho)
    assert isinstance(tag, t2hs._Block) and isinstance(tag, t2hs._Multiline)
    assert str(tag) == expected


def test_font_size_invalid():
    # aozora2html stops; here the note is kept as an editor note
    out, warnings = body("［＃ここから０段階小さな文字］\r\nテスト\r\n")
    assert warnings == ["エラー(4行目):文字サイズの指定が不正です"]
    assert out == '<span class="notes">［＃ここから０段階小さな文字］</span><br />\r\nテスト<br />\r\n'


def test_img_tag():
    tag = t2hs._Img(P, "foo.png", "img1", "alt img1", 40, 50)
    assert str(tag) == '<img class="img1" width="40" height="50" src="foo.png" alt="alt img1" />'


@pytest.mark.parametrize("cls,expected", [
    (t2hs._InlineCaption, '<span class="caption">テスト</span>'),
    (t2hs._InlineKeigakomi, '<span class="keigakomi">テスト</span>'),
    (t2hs._InlineYokogumi, '<span class="yokogumi">テスト</span>'),
    (t2hs._Kaeriten, '<sub class="kaeriten">テスト</sub>'),
    (t2hs._Okurigana, '<sup class="okurigana">テスト</sup>'),
])
def test_inline_tags(cls, expected):
    tag = cls(P, "テスト")
    assert isinstance(tag, t2hs._Inline)
    assert str(tag) == expected


@pytest.mark.parametrize("times,daisho,expected", [
    (1, "dai", '<span class="dai1" style="font-size: large;">テスト</span>'),
    (2, "sho", '<span class="sho2" style="font-size: x-small;">テスト</span>'),
    (3, "sho", '<span class="sho3" style="font-size: xx-small;">テスト</span>'),
])
def test_inline_font_size_tag(times, daisho, expected):
    assert str(t2hs._InlineFontSize(P, "テスト", times, daisho)) == expected


@pytest.mark.parametrize("tag,expected", [
    (t2hs._Jizume(P, "50"), '<div class="jizume_50" style="width: 50em">'),
    (t2hs._Keigakomi(P), '<div class="keigakomi" style="border: solid 1px">'),
    (t2hs._Keigakomi(P, 2), '<div class="keigakomi" style="border: solid 2px">'),
    (t2hs._MultilineCaption(P), '<div class="caption">'),
    (t2hs._MultilineStyle(P, "s1"), '<div class="s1">'),
    (t2hs._MultilineYokogumi(P), '<div class="yokogumi">'),
])
def test_block_tags(tag, expected):
    assert isinstance(tag, t2hs._Block) and isinstance(tag, t2hs._Multiline)
    assert str(tag) == expected
    assert tag.close_tag() == "</div>"


@pytest.mark.parametrize("mtype,expected", [
    ("normal", '<h5 class="ko-midashi"><a class="midashi_anchor" id="midashi2">テスト見出し</a></h5>'),
    ("mado", '<h5 class="mado-ko-midashi"><a class="midashi_anchor" id="midashi2">テスト見出し</a></h5>'),
])
def test_midashi_tag(mtype, expected):
    tag = t2hs._Midashi(P, "テスト見出し", *t2hs._midashi_level("小"), mtype)
    assert isinstance(tag, t2hs._Inline)
    assert str(tag) == expected
    assert t2hs._midashi_level("あ") is None


@pytest.mark.parametrize("size,mtype,expected,closing", [
    ("小", "normal", '<h5 class="ko-midashi"><a class="midashi_anchor" id="midashi2">', "</a></h5>"),
    ("中", "dogyo", '<h4 class="dogyo-naka-midashi"><a class="midashi_anchor" id="midashi2">', "</a></h4>"),
    ("大", "mado", '<h3 class="mado-o-midashi"><a class="midashi_anchor" id="midashi2">', "</a></h3>"),
])
def test_multiline_midashi_tag(size, mtype, expected, closing):
    tag = t2hs._MultilineMidashi(P, *t2hs._midashi_level(size), mtype)
    assert str(tag) == expected
    assert tag.close_tag() == closing


def test_ruby_tag():
    assert str(t2hs._Ruby(P, "テスト", "てすと")) == "<ruby><rb>テスト</rb><rp>（</rp><rt>てすと</rt><rp>）</rp></ruby>"


def test_gaiji_tags(g_dir):
    assert str(t2hs._EmbedGaiji(None, "foo", "1-2-3", "name")) == '<img src="g_dir/foo/1-2-3.png" alt="※(name)" class="gaiji" />'
    tag = t2hs._UnEmbedGaiji(None, "テストtest")
    assert str(tag) == '<span class="notes">［テストtest］</span>'
    assert tag.escaped is False


def test_dakuten_katakana_tag(g_dir):
    # t2hs.rb puts "/" after the gaiji folder, which ends with "/" (aozora2html: g_dir/1-07/...)
    tag = t2hs._DakutenKatakana(P, "1", "ア")
    assert str(tag) == '<img src="g_dir//1-07/1-07-81.png" alt="※(濁点付き片仮名「ア」、1-07-81)" class="gaiji" />'


# ---------------------------------------------------------------------------
# Whole documents and t2hs.rb's line ends

CARD = ('<div id="card">\r\n<hr />\r\n<br />\r\n<a href="JavaScript:goLibCard();" id="goAZLibCard">●図書カード</a>'
        '<script type="text/javascript" src="../../contents.js"></script>\r\n'
        '<script type="text/javascript" src="../../golibcard.js"></script>\r\n</div></body>\r\n</html>\r\n')
NOTES_START = ('<br />\r\n</div>\r\n<div class="notation_notes">\r\n<hr />\r\n<br />\r\n●表記について<br />\r\n<ul>\r\n'
               "\t<li>このファイルは W3C 勧告 XHTML1.1 にそった形式で作成されています。</li>\r\n")


def test_document():
    text = ("作品名\r\n作者名\r\n\r\n本文です。\r\n\r\n底本：「作品集」出版社\r\n"
            "このファイルは、インターネットの図書館、青空文庫（http://www.aozora.gr.jp/）で作られました。\r\n")
    res = to_xhtml(text)
    assert res.warnings == []
    assert res.xhtml == (
        head("<title>作者名 作品名</title>", "作品名", "作者名")
        + '<h1 class="title">作品名</h1>\r\n<h2 class="author">作者名</h2>\r\n<br />\r\n<br />\r\n</div>\r\n'
        + '<div id="contents" style="display:none"></div><div class="main_text"><br />\r\n'
        + "本文です。<br />\r\n<br />\r\n"
        + '</div>\r\n<div class="bibliographical_information">\r\n<hr />\r\n<br />\r\n'
        + "底本：「作品集」出版社<br />\r\n"
        + 'このファイルは、インターネットの図書館、<a href="http://www.aozora.gr.jp/">青空文庫（http://www.aozora.gr.jp/）</a>で作られました。<br />\r\n'
        + "<br />\r\n" + NOTES_START + "</ul>\r\n</div>\r\n" + CARD
    )
    # LF line ends give the same page
    assert to_xhtml(text.replace("\r\n", "\n")) == res


def test_colophon_links_the_https_home_too():
    # as the pages made since 2019 do
    res = to_xhtml(HEADER + "本文\r\n" + COLOPHON
                   + "このファイルは、インターネットの図書館、青空文庫（https://www.aozora.gr.jp/）で作られました。\r\n")
    assert ('<a href="https://www.aozora.gr.jp/">青空文庫（https://www.aozora.gr.jp/）</a>で作られました。<br />\r\n'
            in res.xhtml)


def test_cr_line_ends():
    # one text in the library ends its lines in CR alone (old Mac files)
    lf = to_xhtml(HEADER.replace("\r\n", "\n") + "一行目\n二行目\n" + COLOPHON.replace("\r\n", "\n"))
    cr = to_xhtml(HEADER.replace("\r\n", "\r") + "一行目\r二行目\r" + COLOPHON.replace("\r\n", "\r"))
    assert cr.xhtml == lf.xhtml
    assert "一行目<br />\r\n二行目<br />\r\n" in cr.xhtml


def test_missing_last_line_end():
    res = to_xhtml(HEADER + "本文\r\n" + "底本：「作品集」出版社")
    assert res.warnings == ["エラー(5行目):改行コードを、「CR+LF」にあらためてください"]
    assert "底本：「作品集」出版社<br />\r\n" in res.xhtml


def test_title_without_author():
    res = to_xhtml("作品名\r\n\r\n本文\r\n")
    assert "\t<title> 作品名</title>\r\n" in res.xhtml
    assert '<h1 class="title">作品名</h1>\r\n<br />\r\n' in res.xhtml


def test_legend_is_skipped():
    legend = ("-------------------------------------------------------\r\n【テキスト中に現れる記号について】\r\n\r\n"
              "《》：ルビ\r\n（例）青空《あおぞら》\r\n-------------------------------------------------------\r\n")
    res = to_xhtml(HEADER + legend + "\r\n本文\r\n" + COLOPHON)
    assert res.warnings == []
    assert '<div class="main_text"><br />\r\n本文<br />\r\n</div>' in res.xhtml
    assert "記号" not in res.xhtml


def test_legend_without_closing_line():
    res = to_xhtml(HEADER + "-----\r\n【テキスト中に現れる記号について】\r\n本文\r\n" + COLOPHON)
    assert res.warnings == ["エラー(4行目):記号の説明を閉じる区切り線がありません"]
    assert '<div class="main_text"><br />\r\n-----<br />\r\n' in res.xhtml


def test_dash_lines_that_divide_sections():
    # a text from 1999 divides its sections with lines of dashes, the first right
    # after the header; t2hs.rb skips everything up to the second one
    sections = "".join(f"第{n}節<br />\r\n" for n in range(1, 120))
    res = to_xhtml(HEADER + "-----\r\n" + sections.replace("<br />", "") + "-----\r\n後記\r\n" + COLOPHON)
    assert res.warnings == ["警告(4行目):区切り線の間が記号の説明ではないので、区切り線を本文として読みます"]
    assert '<div class="main_text"><br />\r\n-----<br />\r\n第1節<br />\r\n' in res.xhtml
    assert "第119節<br />\r\n-----<br />\r\n後記<br />\r\n" in res.xhtml


def test_a_short_section_between_dash_lines_is_no_legend():
    # 664: a preface of 15 lines between the first two lines of dashes
    res = to_xhtml(HEADER + "-----\r\n\r\n序\r\n\r\n\u3000二十年も前に詩を書き初めた。\r\n\r\n（入力者注）\r\n"
                   "底本には別の序がある。\r\n\r\n-----\r\n\r\n通信詩集\r\n" + COLOPHON)
    assert res.warnings == ["警告(4行目):区切り線の間が記号の説明ではないので、区切り線を本文として読みます"]
    assert '<div class="main_text"><br />\r\n-----<br />\r\n<br />\r\n序<br />\r\n' in res.xhtml
    assert "二十年も前に詩を書き初めた。" in res.xhtml and "-----<br />\r\n<br />\r\n通信詩集<br />" in res.xhtml


def test_blank_lines_after_header_then_body():
    # another text from 1999: two blank lines after the header, dashes far below
    res = to_xhtml(HEADER + "\r\n本文\r\n-----\r\n中\r\n-----\r\n後\r\n" + COLOPHON)
    assert res.warnings == ["エラー(4行目):ヘッダーの後に空行が続き、区切り線がありません"]
    assert "本文<br />\r\n-----<br />\r\n中<br />\r\n-----<br />\r\n後<br />\r\n" in res.xhtml


def test_blank_lines_after_header_then_legend():
    legend = "-----\r\n《》：ルビ\r\n-----\r\n"
    res = to_xhtml(HEADER + "\r\n" + legend + "\r\n本文\r\n" + COLOPHON)
    assert res.warnings == ["警告(4行目):ヘッダーの後の空行から、二つ目の区切り線までを読み飛ばします"]
    assert "ルビ" not in res.xhtml
    assert "本文<br />\r\n" in res.xhtml


def test_jisage_lines():
    out, warnings = body("［＃ここから２字下げ］\r\n本文\r\n［＃ここで字下げ終わり］\r\n［＃３字下げ］一行\r\n［＃この行２字下げ］一行\r\n")
    assert warnings == []
    assert out == ('<div class="jisage_2" style="margin-left: 2em">\r\n本文<br />\r\n</div>\r\n'
                   '<div class="jisage_3" style="margin-left: 3em">一行</div>\r\n'
                   '<div class="jisage_2" style="margin-left: 2em">一行</div>\r\n')


def test_jisage_alone():
    # A note alone on its line opens a block. t2hs.rb keeps no closing tag for it,
    # so its div stayed open to the end of the text; the port closes it.
    out, warnings = body("［＃２字下げ］\r\n本文\r\n［＃字下げ終わり］\r\n"
                         "［＃ここより３字下げ］\r\n詩\r\n［＃ここで字下げ終わり］\r\n")
    assert warnings == []
    assert out == ('<div class="jisage_2" style="margin-left: 2em">\r\n本文<br />\r\n</div><br />\r\n'
                   '<div class="jisage_3" style="margin-left: 3em">\r\n詩<br />\r\n</div>\r\n')


def test_jisage_alone_closed_by_the_next_one():
    out, warnings = body("［＃次行は三字下げ］\r\n一\r\n［＃次行は四字下げ］\r\n二\r\n［＃字下げここまで］\r\n")
    assert warnings == []
    assert out == ('<div class="jisage_3" style="margin-left: 3em">\r\n一<br />\r\n'
                   '</div><div class="jisage_4" style="margin-left: 4em">\r\n二<br />\r\n</div><br />\r\n')


def test_jisage_alone_in_a_block():
    # The closing tags stay paired with their blocks: the frame closes too.
    out, warnings = body("［＃ここから罫囲み］\r\n［＃２字下げ］\r\n本文\r\n［＃字下げ終わり］\r\n［＃ここで罫囲み終わり］\r\n")
    assert warnings == []
    assert out == ('<div class="keigakomi" style="border: solid 1px">\r\n'
                   '<div class="jisage_2" style="margin-left: 2em">\r\n本文<br />\r\n</div><br />\r\n</div>\r\n')


def test_jisage_alone_open_at_colophon():
    out, warnings = body("［＃２字下げ］\r\n本文\r\n")
    assert warnings == ["エラー(6行目):字下げ中に本文が終了しました"]
    assert out == '<div class="jisage_2" style="margin-left: 2em">\r\n本文<br />\r\n</div>\r\n'


def test_jisage_block_with_text():
    out, warnings = body("［＃ここから２字下げ］本文\r\n［＃ここで字下げ終わり］\r\n")
    assert warnings == ["エラー(4行目):「ここから２字下げ」の後に本文があります"]
    assert out == '<div class="jisage_2" style="margin-left: 2em">本文<br />\r\n</div>\r\n'


def test_burasage():
    out, warnings = body("［＃ここから２字下げ、折り返して３字下げ］\r\n一行目\r\n\r\n［＃ここで字下げ終わり］\r\n本文\r\n")
    assert warnings == []
    assert out == ('<div class="burasage" style="margin-left: 3em; text-indent: -1em;">一行目</div>\r\n'
                   '<br />\r\n本文<br />\r\n')


def test_chitsuki():
    out, _ = body("終わり［＃地付き］\r\n［＃地から２字上げ］署名\r\n［＃ここから地付き］\r\n一行\r\n［＃ここで地付き終わり］\r\n")
    assert out == ('終わり<div class="chitsuki_0" style="text-align:right; margin-right: 0em"></div>\r\n'
                   '<div class="chitsuki_2" style="text-align:right; margin-right: 2em">署名</div>\r\n'
                   '<div class="chitsuki_0" style="text-align:right; margin-right: 0em">\r\n一行<br />\r\n</div>\r\n')


def test_headings():
    out, _ = body("見出し［＃「見出し」は大見出し］\r\n見出し［＃「見出し」は同行中見出し］本文\r\n"
                  "見出し［＃「見出し」は窓小見出し］本文\r\n［＃ここから中見出し］\r\n見出し\r\n［＃ここで中見出し終わり］\r\n")
    assert out == ('<h3 class="o-midashi"><a class="midashi_anchor" id="midashi100">見出し</a></h3>\r\n'
                   '<h4 class="dogyo-naka-midashi"><a class="midashi_anchor" id="midashi110">見出し</a></h4>本文<br />\r\n'
                   '<h5 class="mado-ko-midashi"><a class="midashi_anchor" id="midashi111">見出し</a></h5>本文<br />\r\n'
                   '<h4 class="naka-midashi"><a class="midashi_anchor" id="midashi121">\r\n見出し<br />\r\n</a></h4>\r\n')


def test_illustration():
    out, _ = body("［＃挿絵（fig1_01.png、横200×縦100）入る］\r\n［＃写真（fig1_02.png）入る］\r\n")
    assert out == ('<img class="illustration" width="200" height="100" src="fig1_01.png" alt="挿絵" /><br />\r\n'
                   '<img class="photo" width="" height="" src="fig1_02.png" alt="写真" /><br />\r\n')


def test_kunoji_and_notes_list():
    res = to_xhtml(HEADER + "いろ／＼なこと、ぐ／″＼と［＃注記］\r\n" + COLOPHON)
    assert "いろ／＼なこと、ぐ／″＼と<span class=\"notes\">［＃注記］</span><br />\r\n" in res.xhtml
    assert NOTES_START + ("\t<li>［＃…］は、入力者による注を表す記号です。</li>\r\n"
                          "\t<li>「くの字点」は「／＼」で、「濁点付きくの字点」は「／″＼」で表しました。</li>\r\n"
                          "</ul>\r\n</div>\r\n") in res.xhtml


def test_gaiji_list():
    res = to_xhtml(HEADER + "※［＃「口＋世」、151-23］と※［＃「口＋世」、152-1］と※［＃「てへん＋劣」、第3水準1-84-77］\r\n"
                   + COLOPHON + "※［＃「口＋世」、151-23］\r\n")
    assert ('<div class="main_text"><br />\r\n※<span class="notes">［＃「口＋世」、151-23］</span>と'
            '※<span class="notes">［＃「口＋世」、152-1］</span>と'
            '<img src="../../../gaiji/1-84/1-84-77.png" alt="※(「てへん＋劣」、第3水準1-84-77)" class="gaiji" /><br />\r\n') in res.xhtml
    # the colophon does not bring back the ※ of a gaiji note
    assert '底本：「作品集」出版社<br />\r\n<span class="notes">［＃「口＋世」、151-23］</span><br />\r\n' in res.xhtml
    assert ("\t<li>「くの字点」をのぞくJIS X 0213にある文字は、画像化して埋め込みました。</li>\r\n"
            "\t<li>この作品には、JIS X 0213にない、以下の文字が用いられています。（数字は、底本中の出現「ページ-行」数。）"
            "これらの文字は本文内では「※［＃…］」の形で示しました。</li>\r\n</ul>\r\n<br />\r\n"
            '\t\t<table class="gaiji_list">\r\n'
            "\t\t\t<tr>\n\t\t\t\t<td>\n\t\t\t\t「口＋世」\n\t\t\t\t</td>\n\t\t\t\t<td>&nbsp;&nbsp;</td>\n"
            "\t\t\t\t<td>\n151-23、152-1、151-23\t\t\t\t</td>\n\t\t\t\t<!--\n\t\t\t\t<td>\n"
            '\t\t\t\t　　<img src="../../../gaiji/others/xxxx.png" alt="「口＋世」" width=32 height=32 />\n'
            "\t\t\t\t</td>\n\t\t\t\t-->\n\t\t\t</tr>\n\t\t</table>\r\n</div>\r\n" + CARD) in res.xhtml


def test_accent_notes_item():
    res = to_xhtml(HEADER + "〔cafe'〕\r\n" + COLOPHON)
    assert "\t<li>アクセント符号付きラテン文字は、画像化して埋め込みました。</li>\r\n" in res.xhtml


def test_frontref_gaiji_without_sharp():
    # 「1」はローマ数字、1-13-21: the image of t2hs.rb has an empty alt text
    out, _ = body("詩集1［＃「1」はローマ数字、1-13-21］\r\n")
    assert out == '詩集<img src="../../../gaiji/1-13/1-13-21.png" alt="※()" class="gaiji" /><br />\r\n'


def test_gaiji_note_in_a_gaiji_note():
    # t2hs.rb took the inner code (1-85-57) for the outer character and put the inner
    # <img> into alt="". Without a code of its own the outer one is unembedded.
    res = to_xhtml(HEADER + "※［＃「姉」の正字、「女＋※［＃第3水準1-85-57］のつくり」、80-6］《あね》\r\n" + COLOPHON)
    inner = '<img src="../../../gaiji/1-85/1-85-57.png" alt="※(第3水準1-85-57)" class="gaiji" />'
    assert ('<div class="main_text"><br />\r\n<ruby><rb>※</rb><rp>（</rp><rt>あね</rt><rp>）</rp></ruby>'
            f'<span class="notes">［＃「姉」の正字、「女＋{inner}のつくり」、80-6］</span><br />\r\n') in res.xhtml
    assert f"\t\t\t\t「姉」の正字、「女＋{inner}のつくり」\n" in res.xhtml  # the row of the gaiji table


def test_gaiji_note_in_a_gaiji_note_with_its_own_code():
    out, _ = body("※［＃「女＋※［＃第3水準1-85-57］」、第3水準1-15-40］\r\n")
    assert out == ('<img src="../../../gaiji/1-15/1-15-40.png" alt="※(「女＋※(第3水準1-85-57)」、第3水準1-15-40)" '
                   'class="gaiji" /><br />\r\n')


def test_warichu_written_as_a_block():
    # t2hs.rb made 「ここから割り注」 an editor note and still wrote the </span> of the end.
    out, warnings = body("本文［＃ここから割り注］注の文［＃割り注終わり］本文\r\n本文［＃ここから割り注］注［＃ここで割り注終わり］\r\n")
    assert warnings == []
    assert out == ('本文<span class="warichu">（注の文）</span>本文<br />\r\n'
                   '本文<span class="warichu">（注）</span><br />\r\n')


def test_warichu_opened_in_an_accent_block():
    # 〔 opens an accent block up to the first 〕: the warichu opens in a nested parser
    # and closes in the main one.
    out, warnings = body("本文〔［＃割り注］注〔Scho:pfer〕 続き［＃割り注終わり］〕本文\r\n")
    assert warnings == []
    assert out.count('<span class="warichu">') == 1 and out.count("</span>") == 1


def test_warichu_end_without_start():
    out, warnings = body("本文［＃割り注終わり］本文\r\n")
    assert warnings == ["警告(4行目):「割り注終わり」に対応する割り注の始まりがありません"]
    assert out == '本文<span class="notes">［＃割り注終わり］</span>本文<br />\r\n'


def test_block_of_several_kinds_closed_by_its_first():
    # how the texts close it; t2hs.rb wants the last kind (字詰め終わり) and left both divs open
    out, warnings = body("［＃ここから２字下げ、２０字詰め］\r\n歌\r\n［＃ここで字下げ終わり］\r\n後\r\n")
    assert warnings == []
    assert out == ('<div class="jisage_2" style="margin-left: 2em"><div class="jizume_20" style="width: 20em">\r\n'
                   '歌<br />\r\n</div></div>\r\n後<br />\r\n')


def test_block_of_several_kinds_closed_by_its_last():
    out, warnings = body("［＃ここから３字下げ、２０字詰め、罫囲み］\r\n札\r\n［＃ここで罫囲み終わり］\r\n後\r\n")
    assert warnings == []
    assert out == ('<div class="jisage_3" style="margin-left: 3em"><div class="jizume_20" style="width: 20em">'
                   '<div class="keigakomi" style="border: solid 1px">\r\n札<br />\r\n</div></div></div>\r\n後<br />\r\n')


def test_block_of_several_kinds_with_an_indent_inside():
    out, warnings = body("［＃ここから２字下げ、罫囲み］\r\n［＃ここから１字下げ］\r\n歌\r\n［＃ここで字下げ終わり］\r\n"
                         "［＃ここで字下げ終わり］\r\n後\r\n")
    assert warnings == []
    assert out == ('<div class="jisage_2" style="margin-left: 2em"><div class="keigakomi" style="border: solid 1px">\r\n'
                   '<div class="jisage_1" style="margin-left: 1em">\r\n歌<br />\r\n</div>\r\n</div></div>\r\n後<br />\r\n')


def test_a_note_that_mentions_warichu():
    # t2hs.rb opened a warichu for any note with 割り注 in it, and it never closed
    out, warnings = body("解説――細字の部分［＃「細字の部分」は割り注で処理］――は\r\n")
    assert warnings == []
    assert out == '解説――細字の部分<span class="notes">［＃「細字の部分」は割り注で処理］</span>――は<br />\r\n'


def test_heading_in_a_hanging_indent():
    # the heading line opens no <div class="burasage">, so it closes none (t2hs.rb wrote a stray </div>)
    out, warnings = body("［＃ここから２字下げ、折り返して３字下げ］\r\n本文\r\n見出し［＃「見出し」は中見出し］\r\n"
                         "次の文\r\n［＃ここで字下げ終わり］\r\n")
    assert warnings == []
    assert out == ('<div class="burasage" style="margin-left: 3em; text-indent: -1em;">本文</div>\r\n'
                   '<h4 class="naka-midashi"><a class="midashi_anchor" id="midashi10">見出し</a></h4>\r\n'
                   '<div class="burasage" style="margin-left: 3em; text-indent: -1em;">次の文</div>\r\n')


def test_front_reference_to_accent_notation():
    out, warnings = body("音は〔ki:〕［＃「〔ki:〕」は縦中横］で、〔condamne'〕［＃「〔condamne'〕」は斜体］\r\n")
    assert warnings == []
    assert out == ('音は<span dir="ltr">k<img src="../../../gaiji/1-09/1-09-69.png" alt="※(ダイエレシス付きI小文字)" class="gaiji" />'
                   '</span>で、<span class="shatai">condamn<img src="../../../gaiji/1-09/1-09-63.png" alt="※(アキュートアクセント付きE小文字)" '
                   'class="gaiji" /></span><br />\r\n')


def test_ruby_in_tatechuyoko():
    # t2hs.rb counted the pushed <span dir="ltr"> as half-width letters, part of the ruby base
    out, _ = body("“［＃縦中横］i《アイ》［＃縦中横終わり］”\r\n")
    assert out == '“<span dir="ltr"><ruby><rb>i</rb><rp>（</rp><rt>アイ</rt><rp>）</rp></ruby></span>”<br />\r\n'


def test_translator_in_kana():
    res = to_xhtml("ピーターラビットのおはなし\r\nベアトリクス・ポッター　Beatrix Potter\r\nおおくぼゆう　やく\r\n\r\n本文\r\n" + COLOPHON)
    assert ('<h2 class="author">ベアトリクス・ポッター　Beatrix Potter</h2>\r\n'
            '<h2 class="translator">おおくぼゆう　やく</h2>') in res.xhtml


def h2s(xhtml: str) -> list[tuple[str, str]]:
    import re
    return re.findall(r'<h2 class="([a-z_-]+)">(.*?)</h2>', xhtml)


@pytest.mark.parametrize("person, kind", [
    ("箭内亙訳註", "translator"), ("石波杏訳　Kyo Ishinami", "translator"), ("Translated by OKUBO Yu", "translator"),
    ("Retold by OKUBO Yu", "translator"), ("鈴木行三校訂・編纂", "editor"), ("鵜月洋校注", "editor"),
])
def test_more_ways_to_name_translators_and_editors(person, kind):
    res = to_xhtml(f"題名\r\n副題\r\n作者名\r\n{person}\r\n\r\n本文\r\n" + COLOPHON)
    assert h2s(res.xhtml) == [("subtitle", "副題"), ("author", "作者名"), (kind, person)]


def test_no_header_line_is_lost():
    # four lines that end in an author: t2hs.rb wrote the third over the second
    res = to_xhtml("題名\r\n――副題その一――\r\n副題その二\r\n作者名\r\n\r\n本文\r\n" + COLOPHON)
    assert h2s(res.xhtml) == [("subtitle", "――副題その一――"), ("subtitle", "副題その二"), ("author", "作者名")]
    res = to_xhtml("題名\r\n訳者の言葉\r\nWALDEN\r\n作者名\r\n\r\n本文\r\n" + COLOPHON)
    assert h2s(res.xhtml) == [("subtitle", "訳者の言葉"), ("original_title", "WALDEN"), ("author", "作者名")]


def test_two_people_after_the_author():
    res = to_xhtml("まだらのひも\r\nTHE SPECKLED BAND\r\nアーサー・コナン・ドイル\r\n海野十三訳\r\n大久保ゆう改訳\r\n\r\n"
                   "本文\r\n" + COLOPHON)
    assert h2s(res.xhtml) == [("original_title", "THE SPECKLED BAND"), ("author", "アーサー・コナン・ドイル"),
                              ("translator", "海野十三訳"), ("translator", "大久保ゆう改訳")]
    assert "<title>アーサー・コナン・ドイル 海野十三訳 大久保ゆう改訳 まだらのひも THE SPECKLED BAND</title>" in res.xhtml


def test_a_legend_right_after_the_header():
    # 658: no empty line between the header and the legend
    res = to_xhtml("小熊秀雄全集\r\n詩集２\r\n小熊秀雄\r\n-------\r\n［表記について］\r\n●ルビの説明\r\n-------\r\n"
                   "●目次\r\n" + COLOPHON)
    assert h2s(res.xhtml) == [("subtitle", "詩集２"), ("author", "小熊秀雄")]
    assert "●ルビの説明" not in res.xhtml and '<div class="main_text">●目次<br />' in res.xhtml
    assert res.warnings == ["警告(4行目):ヘッダーの後に空行がありません"]


def test_header_and_caption_are_escaped():
    res = to_xhtml('題名\r\nTHE "BOOK"\r\nA & B\r\n\r\n'
                   '［＃「Fig 1 from "X"」のキャプション付きの図（fig1_1.png、横10×縦20）入る］\r\n' + COLOPHON)
    assert '<h2 class="original_title">THE &quot;BOOK&quot;</h2>\r\n<h2 class="author">A &amp; B</h2>' in res.xhtml
    assert 'alt="「Fig 1 from &quot;X&quot;」のキャプション付きの図" />' in res.xhtml


def test_escaping():
    out, _ = body("a<b & \"c\" 'd'\r\n")
    assert out == "a&lt;b &amp; &quot;c&quot; 'd'<br />\r\n"


def test_unclosed_notes():
    out, warnings = body("本文［＃注記\r\n《るび\r\n次の行\r\n")
    assert warnings == ["エラー(4行目):「［」に対応する「］」がないまま行が終わりました",
                        "エラー(5行目):「《」に対応する「》」がないまま行が終わりました"]
    assert out == "本文［＃注記<br />\r\n《るび<br />\r\n次の行<br />\r\n"


def test_block_open_at_colophon():
    out, warnings = body("［＃ここから罫囲み］\r\n本文\r\n")
    assert warnings == ["エラー(6行目):罫囲み中に本文が終了しました"]
    assert out == '<div class="keigakomi" style="border: solid 1px">\r\n本文<br />\r\n</div>\r\n'


def test_convert_work_html():
    from aozora_zim.convert import convert_work_html

    res = to_xhtml(HEADER + "本文《ほんもん》です。\r\n" + COLOPHON)
    conv = convert_work_html(res.xhtml.encode("cp932"), "https://www.aozora.gr.jp/cards/000001/files/1_1.html",
                             lambda url: None)
    assert conv.title
    assert "本文" in conv.body_html and "作品集" in conv.colophon_html
