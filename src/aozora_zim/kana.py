"""Gojūon grouping for the author and title indexes."""

from __future__ import annotations

ROWS: list[tuple[str, str, str]] = [
    # (slug, label, members)
    ("a", "あ行", "あいうえおぁぃぅぇぉゔ"),
    ("ka", "か行", "かきくけこがぎぐげごゕゖ"),
    ("sa", "さ行", "さしすせそざじずぜぞ"),
    ("ta", "た行", "たちつてとだぢづでどっ"),
    ("na", "な行", "なにぬねの"),
    ("ha", "は行", "はひふへほばびぶべぼぱぴぷぺぽ"),
    ("ma", "ま行", "まみむめも"),
    ("ya", "や行", "やゆよゃゅょ"),
    ("ra", "ら行", "らりるれろ"),
    ("wa", "わ行", "わゐゑをんゎ"),
]
OTHER = ("zz", "他")

# Base kana for the per-letter title index, and URL-safe slugs for them.
LETTERS = "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
_ROMAJI = (
    "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no "
    "ha hi fu he ho ma mi mu me mo ya yu yo ra ri ru re ro wa wo n"
).split()
LETTER_SLUGS = dict(zip(LETTERS, _ROMAJI))

_BASE = str.maketrans(
    "ぁぃぅぇぉゔがぎぐげござじずぜぞだぢづでどっばびぶべぼぱぴぷぺぽゃゅょゎゐゑゕゖ",
    "あいうえおうかきくけこさしすせそたちつてとつはひふへほはひふへほやゆよわいえかけ",
)


def to_hiragana(text: str) -> str:
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)


def base_letter(reading: str) -> str | None:
    """First kana of a reading reduced to its plain form, or None if it is not kana."""
    if not reading:
        return None
    ch = to_hiragana(reading.strip()[:1]).translate(_BASE)
    return ch if ch in LETTER_SLUGS else None


def row_of(reading: str) -> tuple[str, str]:
    """(slug, label) of the gojūon row a reading belongs to."""
    ch = base_letter(reading)
    if ch:
        for slug, label, members in ROWS:
            if ch in members:
                return slug, label
    return OTHER


def letter_slug(reading: str) -> tuple[str, str]:
    """(slug, label) of the per-letter title index page."""
    ch = base_letter(reading)
    if ch:
        return LETTER_SLUGS[ch], ch
    return OTHER
