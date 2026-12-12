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
        raise FileNotFoundError(f"找不到 {zim}")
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
        title = f"青空文庫 ZIM {report['date']}" + ("（样本）" if sample else "")
        release = gh.create_release(tag, title, notes(report, zim, sha), draft=not public, prerelease=sample)
        for path, content_type in ((zim, "application/octet-stream"), (sha_file, "text/plain"),
                                   (report_path, "application/json")):
            gh.upload(release, path, path.name, content_type)
    return {"published": True, "tag": tag, "draft": not public, "url": release["html_url"], "sha256": sha,
            "previous": previous[0]["tag_name"] if previous else None}


def notes(report: dict[str, Any], zim: Path, sha: str) -> str:
    counts = report.get("counts", {})
    licenses = report.get("licenses", {})
    free = "，".join(f"按 {label} 收录 {n} 部" for label, n in sorted(licenses.items()))
    rows = [
        ("作品", f"{counts.get('included', 0):,} 部" + (f"（其中{free}）" if free else "")),
        ("只有书目页的作品（正文在外部网站）", f"{counts.get('external', 0):,} 部"),
        ("作家", f"{counts.get('persons', 0):,} 人"),
        ("文件", f"`{zim.name}`，{zim.stat().st_size / 1e6:.1f} MB"),
        ("SHA-256", f"`{sha}`"),
        ("输入哈希", f"`{report.get('inputs', {}).get('files_sha256', '')[:16]}`"),
    ]
    table = "\n".join(["| 项目 | 内容 |", "|---|---|", *(f"| {k} | {v} |" for k, v in rows)])
    return (
        f"由 aozora-zim {report.get('version', '')} 在 GitHub Actions 上构建，zimcheck 已通过。\n\n{table}\n\n"
        "收录的作品是著作权已消灭的作品，以及文件末尾写明 CC BY 等自由许可的作品。"
        "书目数据来自青空文库，许可为 CC BY 4.0。这不是青空文库的官方发行物。\n"
    )


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()
