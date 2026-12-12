"""Site constants and crawler defaults."""

from __future__ import annotations

import os

from . import __version__

# Where this program lives (the about page of every ZIM links to it).
HOMEPAGE = "https://github.com/sgqy/aozora-zim"

# 旧館: the canonical site. New works are still published here first.
OLD_BASE = "https://www.aozora.gr.jp/"
# 新館: the renewal site (same paths, separate database export).
RENEWAL_BASE = "https://www.aozora-renewal.cloud/"

ALL_BASES = (OLD_BASE, RENEWAL_BASE)
AOZORA_HOSTS = ("www.aozora.gr.jp", "aozora.gr.jp", "www.aozora-renewal.cloud")

CSV_PATH = "index_pages/list_person_all_extended_utf8.zip"
WHATSNEW_PATH = "index_pages/whatsnew1.html"
PERSON_PATH = "index_pages/person{pid}.html"

# Politeness defaults. One connection, at least DEFAULT_MIN_INTERVAL seconds between
# request starts, and after a request that took t seconds at least LATENCY_FACTOR x t
# seconds of idle time before the next one.
DEFAULT_MIN_INTERVAL = 1.0
LATENCY_FACTOR = 1.0


def user_agent(contact: str | None = None) -> str:
    """Return the crawler User-Agent. A contact is added only when given."""
    contact = contact or os.environ.get("AOZORA_ZIM_CONTACT")
    ua = f"aozora-zim/{__version__} (offline Kiwix ZIM builder; 1 req/s; conditional GET)"
    if contact:
        ua += f" contact: {contact}"
    return ua
