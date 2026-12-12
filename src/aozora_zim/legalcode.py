"""The full text of the Creative Commons licences, for pages of their own in the ZIM.

A reader who is offline cannot follow the link to a licence. The texts are kept
in data/legalcode/, made by scripts/fetch_legalcode.py from the pages of
creativecommons.org: CC dedicates the text of its licences to the public domain
(CC0). Each ZIM holds the ones its works and its credits need.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class Legalcode:
    label: str  # as catalog.cc_license gives it, e.g. "CC BY 2.1 JP"
    slug: str  # the page is license/<slug>, the texts data/legalcode/<slug>.<lang>.html
    urls: dict[str, str]  # by language: Japanese first, then the English original if there is one


TEXTS = {t.label: t for t in (
    Legalcode("CC BY 2.1 JP", "by-2.1-jp", {"ja": "https://creativecommons.org/licenses/by/2.1/jp/legalcode.ja"}),
    Legalcode("CC BY-SA 2.1 JP", "by-sa-2.1-jp",
              {"ja": "https://creativecommons.org/licenses/by-sa/2.1/jp/legalcode.ja"}),
    Legalcode("CC BY 4.0", "by-4.0", {"ja": "https://creativecommons.org/licenses/by/4.0/legalcode.ja",
                                      "en": "https://creativecommons.org/licenses/by/4.0/legalcode.en"}),
    Legalcode("CC BY-SA 4.0", "by-sa-4.0", {"ja": "https://creativecommons.org/licenses/by-sa/4.0/legalcode.ja",
                                            "en": "https://creativecommons.org/licenses/by-sa/4.0/legalcode.en"}),
    Legalcode("CC0 1.0", "cc0-1.0", {"ja": "https://creativecommons.org/publicdomain/zero/1.0/legalcode.ja",
                                     "en": "https://creativecommons.org/publicdomain/zero/1.0/legalcode.en"}),
)}

# The catalog data of Aozora Bunko is under this one: every ZIM credits it.
CATALOG_LICENSE = "CC BY 4.0"


def text(slug: str, lang: str) -> str:
    """The legal code as HTML: h2, h3, p, ol, li, emphasis and links within the text only."""
    path = resources.files("aozora_zim").joinpath("data", "legalcode", f"{slug}.{lang}.html")
    return path.read_text(encoding="utf-8")


def pages_for(labels: set[str]) -> dict[str, str]:
    """The path of the page for each of these licences that has a text here."""
    return {label: f"license/{TEXTS[label].slug}" for label in sorted(labels) if label in TEXTS}
