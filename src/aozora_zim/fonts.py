"""The fonts embedded in the ZIM (see docs/reading.md).

The reading text is set in Noto Serif JP, or in Noto Sans JP when the reader
picks the gothic face. In the font stacks of style.css they come after the
Japanese fonts that systems install under a name, so Windows, macOS, iOS and
most Linux desktops keep their own. Android, and any system without Japanese
fonts, get these instead of a fallback that may draw kanji in Chinese forms
or not at all.

Each font is cut down to the characters the pages use: about 5,200 for the
sample build, more for the whole library. The originals come from the
Google Fonts repository at a fixed commit and must match their SHA-256. They
are kept in <work>/fonts with the cut-down copies, so a rebuild with the same
characters does not cut them again.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from urllib.parse import quote

import httpx

from . import __version__
from .config import HOMEPAGE

GOOGLE_FONTS_COMMIT = "97b86ff6f36da243cc5de16185f9e82eebec2970"
GOOGLE_FONTS_RAW = f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/"
# Bump when the way the fonts are cut changes, so cached copies are made again.
SUBSET_VERSION = 1


class FontError(RuntimeError):
    pass


@dataclass(frozen=True)
class FontSource:
    role: str  # "serif" or "sans": the file _/fonts/<role>.woff2 and the CSS family
    family: str  # the name style.css asks for
    name: str  # the font's own name, for the about page
    path: str  # in the Google Fonts repository
    sha256: str
    weight: int  # the instance taken from the variable font
    # The same design under the names a system may have installed it with,
    # tried before the embedded file: Noto CJK on Android and Linux.
    local: tuple[str, ...]


SOURCES = (
    FontSource("serif", "AZ Serif", "Noto Serif JP", "ofl/notoserifjp/NotoSerifJP[wght].ttf",
               "2fd527ba12b6a44ec30d796d633360da0aeba6c5d4af1304ce12bb4dc15a7dfc", 400,
               ("Noto Serif CJK JP", "Noto Serif CJK JP Regular", "NotoSerifCJKjp-Regular",
                "Noto Serif JP Regular", "NotoSerifJP-Regular")),
    FontSource("sans", "AZ Sans", "Noto Sans JP", "ofl/notosansjp/NotoSansJP[wght].ttf",
               "c2f3b4d463500a2ddcd3849cded1fceeb9fd6d1c32e6cbecd568453ba50fc68f", 400,
               ("Noto Sans CJK JP", "Noto Sans CJK JP Regular", "NotoSansCJKjp-Regular",
                "Noto Sans JP Regular", "NotoSansJP-Regular")),
)

# Layout features to keep beyond the subsetter's defaults: vertical forms,
# vertical kerning and the half-width punctuation that text-spacing-trim uses.
VERTICAL_FEATURES = {"vert", "vrt2", "vkrn", "vhal", "vchw", "halt", "chws"}


def fetch(cache: Path) -> dict[str, Path]:
    """The original fonts, downloaded into the cache when they are not there yet."""
    cache.mkdir(parents=True, exist_ok=True)
    found = {}
    for src in SOURCES:
        dest = cache / Path(src.path).name
        if not (dest.exists() and _sha256(dest.read_bytes()) == src.sha256):
            url = GOOGLE_FONTS_RAW + quote(src.path)
            try:
                with httpx.Client(timeout=120, follow_redirects=True,
                                  headers={"User-Agent": f"aozora-zim/{__version__} (+{HOMEPAGE})"}) as client:
                    response = client.get(url)
                    response.raise_for_status()
            except httpx.HTTPError as exc:
                raise FontError(f"could not download {url}: {exc}") from exc
            if _sha256(response.content) != src.sha256:
                raise FontError(f"{url} does not match its SHA-256; the file may have been replaced")
            part = dest.with_name(dest.name + ".part")
            part.write_bytes(response.content)
            part.replace(dest)
        found[src.role] = dest
    return found


def subsets(originals: dict[str, Path], chars: Iterable[str], cache: Path) -> dict[str, bytes]:
    """WOFF2 copies of the fonts with only the given characters, made once per set of characters."""
    from fontTools import version as fonttools_version

    wanted = "".join(sorted(set(chars)))
    cache.mkdir(parents=True, exist_ok=True)
    out = {}
    for src in SOURCES:
        key = _sha256(f"{src.sha256}|{src.weight}|{SUBSET_VERSION}|{fonttools_version}|{wanted}".encode())[:16]
        dest = cache / f"{src.role}-{key}.woff2"
        if not dest.exists():
            data = subset(originals[src.role], src.weight, wanted)
            for old in cache.glob(f"{src.role}-*.woff2"):
                old.unlink()
            part = dest.with_name(dest.name + ".part")
            part.write_bytes(data)
            part.replace(dest)
        out[src.role] = dest.read_bytes()
    return out


def subset(path: Path, weight: int, chars: str) -> bytes:
    """One weight of a font, with the glyphs of chars only, as WOFF2. The same input gives the
    same bytes: the timestamp in the font is left as it is."""
    from fontTools import subset as ftsubset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    font = TTFont(path, recalcTimestamp=False)
    if "fvar" in font:
        font = instancer.instantiateVariableFont(font, {"wght": weight}, updateFontNames=True)
    opts = ftsubset.Options()
    opts.flavor = "woff2"
    opts.layout_features = sorted(set(opts.layout_features) | VERTICAL_FEATURES)
    opts.name_IDs = ["*"]  # keep the copyright and licence notices
    opts.name_languages = ["*"]
    opts.hinting = False
    opts.notdef_outline = True
    subsetter = ftsubset.Subsetter(opts)
    subsetter.populate(unicodes=sorted({ord(c) for c in chars}))
    subsetter.subset(font)
    font.flavor = "woff2"
    buf = io.BytesIO()
    font.save(buf)
    return buf.getvalue()


def font_face_css() -> str:
    """The @font-face rules that go in front of style.css (which is _/style.css; the fonts are in _/fonts/)."""
    rules = []
    for src in SOURCES:
        local = ", ".join(f'local("{name}")' for name in src.local)
        rules.append(
            f'@font-face {{ font-family: "{src.family}"; src: {local}, url("fonts/{src.role}.woff2") format("woff2"); '
            "font-weight: normal; font-display: block; }"
        )
    return ("/* Embedded fonts, cut down to the characters of these pages: "
            + ", ".join(s.name for s in SOURCES) + " (SIL Open Font License 1.1). */\n"
            + "\n".join(rules) + "\n\n")


def license_text() -> str:
    return resources.files("aozora_zim").joinpath("assets", "OFL.txt").read_text(encoding="utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
