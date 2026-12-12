"""Make the table that gives the character for a gaiji description.

    uv run python scripts/make_gaiji_table.py <aozora-proof checkout>

The source is the index that aozora-proof extracts from Aozora Bunko's official
gaiji dictionary (外字注記辞書, 第八版訂正版, 2011-08-06): 8,162 entries, each
with the note the dictionary prints, such as ※［＃「てへん＋劣」、第3水準1-84-77］,
and the character it stands for. Older work files often give the description
only, ※［＃「てへん＋劣」、176-8］; the table maps the description to the
character. A description that the dictionary gives for more than one character
is left out of the table and listed apart, so nothing is guessed.

The checkout must have no changes in its data, so its commit names the data.
Writes src/aozora_zim/data/gaiji_descriptions.json.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from aozora_zim import gaiji

OUT = Path(__file__).resolve().parents[1] / "src" / "aozora_zim" / "data" / "gaiji_descriptions.json"
REPOSITORY = "https://github.com/sgqy/aozora-proof"
INDEX = "src/data/official-gaiji.json"
MANIFEST = "data/manifest.json"
PAGES = "data/aozora/pages.json"
PDF = "data/aozora/gaiji_chuki.pdf"
# The terms on page 220 (奥付) of the dictionary.
TERMS = "この資料は自由に使ってください。加工・再配布に際しても編集者への連絡は必要ありません。"
# How the dictionary ends a note: the code, and for Unicode a place to fill in.
CODE_END = re.compile(r"、(?:U\+[0-9A-F]{4,6}、ページ数-行数|第[34]水準[12]-\d{1,2}-\d{1,2}|[12]-\d{1,2}-\d{1,2})$")


def git(proof: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(proof), *args], check=True, capture_output=True, text=True).stdout.strip()


def main(proof: Path) -> int:
    if git(proof, "status", "--porcelain", "--", INDEX, MANIFEST, PAGES, PDF):
        print(f"{proof}: the data has uncommitted changes", file=sys.stderr)
        return 1
    commit = git(proof, "rev-parse", "HEAD")
    raw = (proof / INDEX).read_bytes()
    manifest = json.loads((proof / MANIFEST).read_text(encoding="utf-8"))
    pages = json.loads((proof / PAGES).read_text(encoding="utf-8"))
    colophon = next(p["text"] for p in pages if p["page"] == 220)
    if TERMS not in colophon:
        print("page 220 no longer gives the terms this table relies on", file=sys.stderr)
        return 1
    edition, date = manifest["dictionaryEdition"].split()
    pdf_sha = next(i["sha256"] for i in manifest["inputs"] if i["file"] == PDF)

    chars: dict[str, list[str]] = {}
    disagree = []
    entries = json.loads(raw)
    for e in entries:
        note = e["annotation"]
        if not (note.startswith("※［＃") and note.endswith("］")):
            raise SystemExit(f"not a gaiji note: {note}")
        inner = note[3:-1]
        m = CODE_END.search(inner)
        if m is None:
            raise SystemExit(f"no code at the end: {note}")
        desc = inner[: m.start()]
        if gaiji.description(inner) != desc:
            raise SystemExit(f"gaiji.description() reads {note} differently")
        chars.setdefault(desc, [])
        if e["char"] not in chars[desc]:
            chars[desc].append(e["char"])
        if gaiji.from_note(inner) != e["char"]:
            disagree.append(note)

    table = {d: c[0] for d, c in sorted(chars.items()) if len(c) == 1}
    ambiguous = {d: c for d, c in sorted(chars.items()) if len(c) > 1}
    data = {
        "about": "外字注記の説明から文字を引く表。辞書が二つ以上の文字に同じ説明を与えている場合は ambiguous に分け、表には入れない。",
        "source": {
            "title": "外字注記辞書",
            "edition": edition,
            "date": date,
            "editor": "青空文庫外字注記辞書編集グループ",
            "url": manifest["sources"]["dictionary"],
            "sha256": pdf_sha,
            "terms": f"{TERMS}（原本 220 ページ）",
        },
        "extracted_by": {
            "repository": REPOSITORY,
            "commit": commit,
            "file": INDEX,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "entries": len(entries),
        },
        "made_by": "scripts/make_gaiji_table.py",
        "count": len(table),
        "ambiguous": ambiguous,
        "entries": table,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    print(f"{len(entries):,} entries, {len(table):,} descriptions in the table, {len(ambiguous)} left out as ambiguous")
    for note in disagree:
        print(f"the code in {note} decodes to another character than the dictionary gives", file=sys.stderr)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(main(Path(sys.argv[1])))
