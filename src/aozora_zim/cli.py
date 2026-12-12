"""Command line: sync, build, serve, check, report, convert, snapshot, publish."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple, TextIO

KIWIX_IMAGE = "ghcr.io/kiwix/kiwix-serve:3.8.2"
ZIMTOOLS_IMAGE = "ghcr.io/openzim/zim-tools:3.8.0"
CONTAINER = "aozora-zim-kiwix"


def _ids(text: str) -> set[int]:
    return {int(x) for x in text.split(",") if x.strip()}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aozora-zim", description="把青空文库做成纯文本的 Kiwix ZIM（非官方）")
    p.add_argument("--work", type=Path, default=Path(os.environ.get("AOZORA_ZIM_WORK", "work")),
                   help="存放镜像和状态库的目录（默认 ./work）")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sync", help="核对索引，只温和地抓取新增或更新的文件")
    s.add_argument("--interval", type=float, default=1.0, help="两次请求开始之间的最小间隔（秒，默认 1.0）")
    s.add_argument("--contact", help="附在 User-Agent 里的联系方式。不给时依次取环境变量 AOZORA_ZIM_CONTACT、"
                   "GitHub Actions 所在仓库的地址、本机 src/aozora_zim/_local.py 里的 CONTACT")
    s.add_argument("--no-persons", action="store_true", help="不抓作家页（人物介绍）")
    s.add_argument("--cards", action="store_true", help="同时抓图书卡片（作品介绍、备注）")
    s.add_argument("--no-renewal", action="store_true", help="不核对新馆（aozora-renewal.cloud）的索引")
    s.add_argument("--revalidate", type=float, default=0.0, metavar="FRACTION",
                   help="按上次确认时间从旧到新，取这个比例的已知文件做条件 GET 复查")
    s.add_argument("--only-persons", type=_ids, metavar="IDS", help="只处理这些人物 ID 的作品（逗号分隔）")
    s.add_argument("--limit", type=int, help="本次最多抓取的文件数")
    s.add_argument("--max-minutes", type=float, metavar="MINUTES",
                   help="运行这么久以后不再开始新的下载，剩下的留给下次运行")
    s.add_argument("--dry-run", action="store_true", help="只显示核对结果和抓取计划")
    s.add_argument("--fresh", action="store_true",
                   help="允许大批下载：镜像里没有的文件超过 500 个（如首次全量抓取）也照常抓取，直到抓完")
    s.add_argument("--accept-index", action="store_true",
                   help="索引和上次相比变化太大时，确认无误，照常采用新索引")

    b = sub.add_parser("build", help="从镜像生成 ZIM")
    b.add_argument("--out", type=Path, default=Path("out"), help="输出目录（默认 ./out）")
    b.add_argument("--output", type=Path, help="指定输出文件名")
    b.add_argument("--name", help="ZIM 的 Name 元数据（默认 aozorabunko_ja_all；只收部分作品时默认 aozorabunko_ja_sample）")
    b.add_argument("--flavour", help="ZIM 的 Flavour 元数据（默认 nopic；加 --include-copyrighted 时为 nopic-private）")
    b.add_argument("--title", default="青空文庫", help="ZIM 的 Title 元数据（默认 青空文庫）")
    b.add_argument("--publisher", default=os.environ.get("AOZORA_ZIM_PUBLISHER", "aozora-zim"),
                   help="ZIM 的 Publisher 元数据（默认 aozora-zim，也可用环境变量 AOZORA_ZIM_PUBLISHER）")
    b.add_argument("--include-copyrighted", action="store_true",
                   help="收入仍受著作权保护的作品（仅限私人使用，不要分发）")
    b.add_argument("--no-external", action="store_true", help="不为外部网站发布的作品生成书目页")
    b.add_argument("--only-persons", type=_ids, metavar="IDS", help="只收这些人物 ID 的作品（逗号分隔，试做用）")
    b.add_argument("--limit", type=int, help="最多收录的作品数（试做用）")
    b.add_argument("--no-fulltext", action="store_true", help="不建全文索引")
    b.add_argument("--date", help="ZIM 的 Date 元数据（YYYY-MM-DD，默认今天）")
    b.add_argument("--workers", type=int, help="转换用的进程数（默认 CPU 核数减 1）")

    sv = sub.add_parser("serve", help="用 Docker 里的 kiwix-serve 打开 ZIM（本机检查用）")
    sv.add_argument("--out", type=Path, default=Path("out"), help="放 ZIM 的目录（默认 ./out，目录里的 .zim 全部提供）")
    sv.add_argument("--port", type=int, default=8080, help="本机端口（默认 8080，只监听 127.0.0.1）")
    sv.add_argument("--image", default=KIWIX_IMAGE, help=f"kiwix-serve 镜像（默认 {KIWIX_IMAGE}）")
    sv.add_argument("--stop", action="store_true", help="停止正在运行的 kiwix-serve")

    ck = sub.add_parser("check", help="用 Docker 里的 zimcheck 检查 ZIM")
    ck.add_argument("zim", type=Path, help="要检查的 ZIM 文件")
    ck.add_argument("--image", default=ZIMTOOLS_IMAGE, help=f"zim-tools 镜像（默认 {ZIMTOOLS_IMAGE}）")

    sub.add_parser("report", help="显示上次同步的摘要和核对事件")

    cv = sub.add_parser("convert", help="把镜像里的一部作品转换成 HTML 文件（检查用）")
    cv.add_argument("work_id", type=int, help="作品 ID（图书卡片编号）")
    cv.add_argument("-o", "--output", type=Path, help="输出的 HTML 文件（默认 book-<作品 ID>.html）")

    sn = sub.add_parser("snapshot", help="把镜像和状态库存进永久存储，或从那里取回（CI 的跨次状态）")
    sn.add_argument("action", choices=["pull", "push", "info"],
                    help="pull：取回最新快照；push：上传新快照；info：显示最新快照的概况")
    where = sn.add_mutually_exclusive_group()
    where.add_argument("--repo", help="存在这个 GitHub 仓库的草稿 release 里（OWNER/NAME，默认取 GITHUB_REPOSITORY 或 origin）")
    where.add_argument("--dir", type=Path, help="改存在本机这个目录里")
    sn.add_argument("--tag", default="mirror-snapshot", help="草稿 release 的标签（默认 mirror-snapshot）")
    sn.add_argument("--keep", type=int, default=3, help="push 后保留最新的几份快照（默认 3）")
    sn.add_argument("--force", action="store_true", help="pull 时覆盖 --work 里已有的状态库和镜像")
    sn.add_argument("--allow-empty", action="store_true",
                    help="pull 时还没有任何快照也算成功（第一次运行时用；否则退出码为 3）")

    pb = sub.add_parser("publish", help="把构建好的 ZIM 发布成 GitHub release；输入和上次相同时跳过")
    pb.add_argument("report", type=Path, help="build 写出的 .report.json，ZIM 要在同一个目录里")
    pb.add_argument("--repo", help="GitHub 仓库（OWNER/NAME，默认取 GITHUB_REPOSITORY 或 origin）")
    pb.add_argument("--public", action="store_true", help="直接公开发布（默认是只有协作者能看到的草稿）")
    pb.add_argument("--force", action="store_true", help="输入和上次相同也发布")
    return p


def cmd_sync(a: argparse.Namespace) -> int:
    from .sync import SyncOptions, sync

    summary = sync(SyncOptions(
        work_dir=a.work, min_interval=a.interval, contact=a.contact, persons=not a.no_persons, cards=a.cards,
        renewal=not a.no_renewal, revalidate=a.revalidate, only_persons=a.only_persons, limit=a.limit,
        dry_run=a.dry_run, max_minutes=a.max_minutes, fresh=a.fresh, accept_index=a.accept_index,
    ))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if summary.get("stopped") else 0


def cmd_build(a: argparse.Namespace) -> int:
    from .build import BuildOptions, build

    flavour = a.flavour or ("nopic-private" if a.include_copyrighted else "nopic")
    opts = BuildOptions(
        work_dir=a.work, out_dir=a.out, output=a.output, name=a.name, flavour=flavour, title=a.title,
        publisher=a.publisher, include_copyrighted=a.include_copyrighted, include_external=not a.no_external,
        only_persons=a.only_persons, limit=a.limit, fulltext=not a.no_fulltext, date=a.date,
    )
    if a.workers:
        opts.workers = a.workers
    report = build(opts)
    report.pop("options", None)
    print(json.dumps({k: v for k, v in report.items() if k != "failures"} | {"failures": len(report["failures"])},
                     ensure_ascii=False, indent=2))
    _refresh_server(Path(report["zim"]).parent, shutil.which("docker"))
    return 0


def _docker() -> str:
    exe = shutil.which("docker")
    if not exe:
        sys.exit("找不到 docker")
    return exe


class _Server(NamedTuple):
    out: Path  # the directory mounted at /data
    port: int
    image: str


def _start_server(docker: str, out: Path, port: int, image: str) -> list[str]:
    """Replace our kiwix-serve container with one that serves every ZIM in `out`; return their names."""
    subprocess.run([docker, "rm", "-f", CONTAINER], capture_output=True)
    zims = sorted(p.name for p in out.glob("*.zim"))
    if zims:
        cmd = [docker, "run", "-d", "--rm", "--name", CONTAINER, "-p", f"127.0.0.1:{port}:8080",
               "--mount", f"type=bind,source={out},target=/data,readonly", image, *zims]
        subprocess.run(cmd, check=True, capture_output=True, encoding="utf-8", errors="replace")
    return zims


def _server_from_inspect(text: str) -> _Server | None:
    """Read `docker inspect` output for our container: what it serves, if it is running."""
    try:
        c = json.loads(text)[0]
        source = [m["Source"] for m in c["Mounts"] if m["Destination"] == "/data"]
        port = int(c["HostConfig"]["PortBindings"]["8080/tcp"][0]["HostPort"])
        return _Server(Path(source[0]), port, c["Config"]["Image"]) if c["State"]["Running"] else None
    except (ValueError, LookupError, TypeError):
        return None


def _running_server(docker: str) -> _Server | None:
    try:
        r = subprocess.run([docker, "inspect", CONTAINER], capture_output=True, encoding="utf-8",
                           errors="replace", timeout=20)
    except (OSError, subprocess.TimeoutExpired):  # e.g. Docker Desktop is not running
        return None
    return _server_from_inspect(r.stdout) if r.returncode == 0 else None


def _announce(verb: str, out: Path, zims: list[str], port: int, stream: TextIO) -> None:
    print(f"kiwix-serve {verb}：{out} 里的 {'、'.join(zims)}", file=stream)
    print(f"http://127.0.0.1:{port}/  （停止：aozora-zim serve --stop）", file=stream)


def _refresh_server(out: Path, docker: str | None) -> None:
    """kiwix-serve keeps the ZIM it opened at start, even after a build deletes or replaces the file.
    When it serves the directory a build just wrote to, start it again, same port and image, on the new files."""
    if docker is None:  # nothing to restart: CI, the Docker image, a machine without Docker
        return
    server = _running_server(docker)
    out = out.resolve()
    if server is None or server.out.resolve() != out:
        return
    try:
        zims = _start_server(docker, out, server.port, server.image)
    except subprocess.CalledProcessError as exc:
        print(f"kiwix-serve 没能重启：{(exc.stderr or '').strip()}。请运行 aozora-zim serve。", file=sys.stderr)
        return
    if zims:
        _announce("已重启", out, zims, server.port, sys.stderr)
    else:
        print(f"kiwix-serve 已停止：{out} 里没有 ZIM 文件", file=sys.stderr)


def cmd_serve(a: argparse.Namespace) -> int:
    docker = _docker()
    if a.stop:
        subprocess.run([docker, "rm", "-f", CONTAINER], capture_output=True)
        print("已停止")
        return 0
    out = a.out.resolve()
    try:
        zims = _start_server(docker, out, a.port, a.image)
    except subprocess.CalledProcessError as exc:
        sys.exit(f"kiwix-serve 没能启动：{(exc.stderr or '').strip()}")
    if not zims:
        sys.exit(f"{out} 里没有 ZIM 文件")
    _announce("已启动", out, zims, a.port, sys.stdout)
    return 0


def cmd_check(a: argparse.Namespace) -> int:
    docker = _docker()
    zim = a.zim.resolve()
    cmd = [docker, "run", "--rm", "--mount", f"type=bind,source={zim.parent},target=/data,readonly",
           a.image, "zimcheck", f"/data/{zim.name}"]
    return subprocess.run(cmd).returncode


def cmd_report(a: argparse.Namespace) -> int:
    from .state import State

    st = State(a.work / "state.sqlite")
    run = st.last_run()
    if run is None:
        print("还没有同步记录")
        return 0
    print(f"run {run['run_id']}  {run['started']} → {run['finished']}")
    print(json.dumps(json.loads(run["summary"] or "{}"), ensure_ascii=False, indent=2))
    for label, value in st.get_meta("checks", []):
        print(f"  {label}: {value}")
    rows = [r for r in st.run_events(run["run_id"]) if r["level"] != "info"]
    for r in rows[:100]:
        print(f"  [{r['level']}] {r['code']} work={r['work_id']} {r['url'] or ''} {r['detail'] or ''}"[:400])
    st.close()
    return 0


def cmd_convert(a: argparse.Namespace) -> int:
    from . import build as b
    from .mirror import Mirror
    from .pages import Site, book_page
    from .sync import load_mirrored_catalog

    mirror = Mirror(a.work / "mirror")
    catalog, _ = load_mirrored_catalog(mirror)
    w = catalog.works[a.work_id]
    main = w.main_file()
    if not main or not mirror.exists(main[1].url):
        sys.exit("镜像里没有这部作品的文件")
    kind, ref = main
    b._init_worker({"listed": set(catalog.works), "persons": set(catalog.persons), "by_file": {}})
    _, conv, error = b._convert((w.id, kind, str(mirror.path_for(ref.url)), ref.url))
    if conv is None:
        sys.exit(error)
    site = Site(catalog, {w.id: w}, {}, catalog.persons)
    html_page = book_page(site, w, kind, conv)
    out = a.output or Path(f"book-{w.id}.html")
    out.write_text(html_page, encoding="utf-8")
    print(json.dumps({"output": str(out), "stats": dict(conv.stats), "toc": len(conv.toc),
                      "colophon_dates": conv.colophon_dates, "csv_date": ref.date}, ensure_ascii=False))
    return 0


def _store(a: argparse.Namespace):  # noqa: ANN202 - a snapshot.Store
    from . import snapshot
    from .github import GitHub, repo_from_env, token_from_env

    if a.dir is not None:
        return snapshot.LocalStore(a.dir)
    return snapshot.ReleaseStore(GitHub(a.repo or repo_from_env(), token_from_env()), a.tag)


def cmd_snapshot(a: argparse.Namespace) -> int:
    from . import snapshot

    try:
        store = _store(a)
        if a.action == "push":
            result = snapshot.push(a.work, store, keep=a.keep)
        elif a.action == "pull":
            result = snapshot.pull(a.work, store, force=a.force)
            if result is None:
                print("还没有快照。", file=sys.stderr)
                return 0 if a.allow_empty else 3
            result = {k: v for k, v in result.items() if k != "shards"}
        else:
            result = snapshot.info(store)
            if result is None:
                print("还没有快照。", file=sys.stderr)
                return 0
            result = {k: v for k, v in result.items() if k != "shards"}
    except (snapshot.SnapshotError, RuntimeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_publish(a: argparse.Namespace) -> int:
    from .github import GitHub, GitHubError, repo_from_env, token_from_env
    from .publish import publish

    try:
        gh = GitHub(a.repo or repo_from_env(), token_from_env())
        result = publish(gh, a.report, public=a.public, force=a.force)
    except (GitHubError, FileNotFoundError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[attr-defined]
        except AttributeError:
            pass
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too much
    a = _parser().parse_args(argv)
    return {
        "sync": cmd_sync, "build": cmd_build, "serve": cmd_serve, "check": cmd_check,
        "report": cmd_report, "convert": cmd_convert, "snapshot": cmd_snapshot, "publish": cmd_publish,
    }[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
