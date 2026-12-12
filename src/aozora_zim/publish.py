"""Publish a built ZIM as a GitHub release, unless its inputs equal those of the last one.

The release holds the ZIM, a .sha256 file and the build report. It is a draft
unless ``public`` is set: a draft is visible only to people with push access,
so the CI can be tried out before anything is published.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any

from .github import GitHub

TAG_PREFIX = "zim-"


def zim_for(report_path: Path) -> Path:
    """build writes ``x.report.json`` next to ``x.zim``."""
    return report_path.with_name(report_path.name.removesuffix(".report.json") + ".zim")


def previous_report(gh: GitHub, name: str, tmp: Path, scan: int = 10) -> tuple[dict, dict] | None:
    """The newest ZIM release with the same Name (all or sample), and its build report."""
    seen = 0
    for release in gh.releases():  # newest first
        if not release["tag_name"].startswith(TAG_PREFIX):
            continue
        seen += 1
        if seen > scan:
            break
        asset = next((a for a in gh.assets(release) if a["name"].endswith(".report.json")), None)
        if asset is None:
            continue
        dest = tmp / f"previous-{release['id']}.report.json"
        gh.download(asset, dest)
        report = json.loads(dest.read_text(encoding="utf-8"))
        if report.get("options", {}).get("name") == name:
            return release, report
    return None


def publish(gh: GitHub, report_path: Path, public: bool = False, force: bool = False) -> dict[str, Any]:
    report = json.loads(report_path.read_text(encoding="utf-8"))
    zim = zim_for(report_path)
    if not zim.is_file():
        raise FileNotFoundError(f"{zim} not found")
    name = report["options"]["name"]
    with tempfile.TemporaryDirectory(prefix="aozora-publish-") as tmpdir:
        tmp = Path(tmpdir)
        previous = previous_report(gh, name, tmp)
        if previous and previous[1].get("inputs") == report["inputs"] and not force:
            return {"published": False, "reason": "inputs unchanged", "previous": previous[0]["tag_name"]}

        tags = {r["tag_name"] for r in gh.releases()}
        tag = base = f"{TAG_PREFIX}{report['date']}"
        n = 1
        while tag in tags:
            n += 1
            tag = f"{base}-{n}"
        sample = name.endswith("_sample")
        sha = _sha256(zim)
        sha_file = tmp / f"{zim.name}.sha256"
        sha_file.write_text(f"{sha}  {zim.name}\n", encoding="utf-8")
        title = f"青空文庫 ZIM {report['date']}" + (" (sample)" if sample else "")
        release = gh.create_release(tag, title, notes(report, zim, sha), draft=not public, prerelease=sample)
        for path, content_type in ((zim, "application/octet-stream"), (sha_file, "text/plain"),
                                   (report_path, "application/json")):
            gh.upload(release, path, path.name, content_type)
    return {"published": True, "tag": tag, "draft": not public, "url": release["html_url"], "sha256": sha,
            "previous": previous[0]["tag_name"] if previous else None}


def notes(report: dict[str, Any], zim: Path, sha: str) -> str:
    counts = report.get("counts", {})
    licenses = report.get("licenses", {})
    free = ", ".join(f"{n:,} under {label}" for label, n in sorted(licenses.items()))
    rows = [
        ("Works", f"{counts.get('included', 0):,}" + (f" ({free})" if free else "")),
        ("Works listed only (their text is on other websites)", f"{counts.get('external', 0):,}"),
        ("Authors", f"{counts.get('persons', 0):,}"),
        ("File", f"`{zim.name}`, {zim.stat().st_size / 1e6:.1f} MB"),
        ("SHA-256", f"`{sha}`"),
        ("Inputs hash", f"`{report.get('inputs', {}).get('files_sha256', '')[:16]}`"),
    ]
    table = "\n".join(["| | |", "|---|---|", *(f"| {k} | {v} |" for k, v in rows)])
    return (
        f"Built by aozora-zim {report.get('version', '')} on GitHub Actions; zimcheck passed.\n\n{table}\n\n"
        "The works are out of copyright, or under a free license (such as CC BY) stated in their colophon. "
        "Catalog data: Aozora Bunko, CC BY 4.0. This is not an official release of Aozora Bunko.\n\n"
        "青空文庫の作品をオフラインで読むための非公式の ZIM ファイルです。青空文庫の公式配布物ではありません。\n"
    )


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()
