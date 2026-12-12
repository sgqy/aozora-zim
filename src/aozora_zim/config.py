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

# A run stops before it acts on an index that changed more than this since the
# last run: (at least this many works, or this share of the known works).
INDEX_GUARD = {"withdrawn": (50, 0.01), "changed": (500, 0.05), "new": (500, 0.05)}
# More files than this to download whole (not in the mirror yet) need --fresh.
BULK_LIMIT = 500
# A URL that failed waits 1, 2, 4, ... days before it is asked for again, at most this many.
BACKOFF_MAX_DAYS = 30
# The 新館 regenerates its index (3 MB) every day. It is read again only when the 旧館
# index changed, or after this many days; other runs check against the mirrored copy.
RENEWAL_EVERY_DAYS = 7


def default_contact() -> str | None:
    """Who runs the crawl, for the User-Agent, when --contact is not given.

    In order: the environment variable AOZORA_ZIM_CONTACT; in GitHub Actions,
    the address of the repository the workflow runs in, so a fork names
    itself; on a local machine, CONTACT in _local.py next to this file, which
    git ignores. None when there is none.
    """
    if value := os.environ.get("AOZORA_ZIM_CONTACT", "").strip():
        return value
    if os.environ.get("GITHUB_ACTIONS") == "true" and (repo := os.environ.get("GITHUB_REPOSITORY")):
        return f"{os.environ.get('GITHUB_SERVER_URL') or 'https://github.com'}/{repo}"
    try:
        from ._local import CONTACT
    except ImportError:
        return None
    return str(CONTACT).strip() or None


def user_agent(contact: str | None = None) -> str:
    """Return the crawler User-Agent, with a contact if there is one (see default_contact)."""
    contact = contact or default_contact()
    ua = f"aozora-zim/{__version__} (offline Kiwix ZIM builder; 1 req/s; conditional GET)"
    if contact:
        ua += f" contact: {contact}"
    return ua
