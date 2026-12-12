"""Compare two ZIM files entry by entry.

    uv run python scripts/zimdiff.py out/a.zim out/b.zim

Prints the entries whose title, mimetype or content differ, and the metadata
keys that differ. The two Xapian indexes (fulltext/xapian, title/xapian) are
binary databases that differ between any two builds, so they are reported
apart. The exit status is 0 when nothing else differs.
"""

from __future__ import annotations

import sys

from libzim.reader import Archive

INDEXES = {"fulltext/xapian", "title/xapian"}


def entries(archive: Archive) -> dict[str, tuple]:
    out: dict[str, tuple] = {}
    for i in range(archive.all_entry_count):
        entry = archive.get_entry_by_id(i)
        if entry.is_redirect:
            out[entry.path] = ("redirect", entry.get_redirect_entry().path)
        else:
            item = entry.get_item()
            out[entry.path] = (entry.title, item.mimetype, bytes(item.content))
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    a, b = Archive(argv[0]), Archive(argv[1])
    ea, eb = entries(a), entries(b)
    ma = {k: bytes(a.get_metadata(k)) for k in a.metadata_keys}
    mb = {k: bytes(b.get_metadata(k)) for k in b.metadata_keys}
    differ = sorted(p for p in ea.keys() | eb.keys() if ea.get(p) != eb.get(p))
    content = [p for p in differ if p not in INDEXES]
    meta = sorted(k for k in ma.keys() | mb.keys() if ma.get(k) != mb.get(k))
    print(f"entries: {len(ea)} / {len(eb)}")
    print(f"differing entries: {len(content)}" + (f"  {content[:20]}" if content else ""))
    print(f"differing indexes: {[p for p in differ if p in INDEXES]}")
    print(f"differing metadata: {meta}")
    return 1 if content or meta else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
