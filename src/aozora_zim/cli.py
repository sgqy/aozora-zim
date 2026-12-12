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
    p = argparse.ArgumentParser(prog="aozora-zim", description="Build an unofficial, text-only Kiwix ZIM of Aozora Bunko")
    p.add_argument("--work", type=Path, default=Path(os.environ.get("AOZORA_ZIM_WORK", "work")),
                   help="directory of the mirror and the state database (default ./work, or $AOZORA_ZIM_WORK)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("sync", help="check the indexes, then gently fetch only new or changed files")
    s.add_argument("--interval", type=float, default=1.0, help="seconds between the starts of two requests, at least (default 1.0)")
    s.add_argument("--contact", help="contact for the User-Agent. Default: $AOZORA_ZIM_CONTACT, then the repository URL "
                   "in GitHub Actions, then CONTACT in src/aozora_zim/_local.py")
    s.add_argument("--no-persons", action="store_true", help="do not fetch the author pages (biographies)")
    s.add_argument("--cards", action="store_true", help="also fetch the book cards (work descriptions and notes)")
    s.add_argument("--xhtml", action="store_true",
                   help="also fetch the XHTML of works that have a text zip, to check the text conversion against "
                        "it; the build reads an XHTML only when the text cannot be had")
    s.add_argument("--no-renewal", action="store_true", help="do not read the index of the renewal site (aozora-renewal.cloud)")
    s.add_argument("--revalidate", type=float, default=0.0, metavar="FRACTION",
                   help="recheck this fraction of the known files with a conditional GET, least recently checked first")
    s.add_argument("--only-persons", type=_ids, metavar="IDS", help="only the works of these person IDs (comma-separated)")
    s.add_argument("--limit", type=int, help="fetch at most this many files")
    s.add_argument("--max-minutes", type=float, metavar="MINUTES",
                   help="start no download after this many minutes; the rest is left to the next run")
    s.add_argument("--dry-run", action="store_true", help="only show the checks and the plan")
    s.add_argument("--fresh", action="store_true",
                   help="allow a bulk download: fetch even more than 500 files the mirror lacks "
                        "(the first full sync, say), until all are there")
    s.add_argument("--accept-index", action="store_true",
                   help="take the new index although it changed too much since the last run (once you have checked it)")

    b = sub.add_parser("build", help="build the ZIM from the mirror")
    b.add_argument("--out", type=Path, default=Path("out"), help="output directory (default ./out)")
    b.add_argument("--output", type=Path, help="output file name")
    b.add_argument("--name", help="Name metadata (default aozorabunko_ja_all; aozorabunko_ja_sample for a partial build)")
    b.add_argument("--flavour", help="Flavour metadata (default nopic; nopic-private with --include-copyrighted)")
    b.add_argument("--title", default="青空文庫", help="Title metadata (default 青空文庫)")
    b.add_argument("--publisher", default=os.environ.get("AOZORA_ZIM_PUBLISHER", "aozora-zim"),
                   help="Publisher metadata (default aozora-zim, or $AOZORA_ZIM_PUBLISHER)")
    b.add_argument("--include-copyrighted", action="store_true",
                   help="include works still under copyright (for private use only: do not share the result)")
    b.add_argument("--no-external", action="store_true", help="no pages for the works whose text is on other websites")
    b.add_argument("--only-persons", type=_ids, metavar="IDS", help="only the works of these person IDs (comma-separated; for trial builds)")
    b.add_argument("--limit", type=int, help="include at most this many works (for trial builds)")
    b.add_argument("--no-fulltext", action="store_true", help="no full-text index")
    b.add_argument("--no-fonts", action="store_true",
                   help="do not embed the reading fonts (then the build downloads nothing)")
    b.add_argument("--date", help="Date metadata (YYYY-MM-DD, default today)")
    b.add_argument("--workers", type=int, help="conversion processes (default: CPU cores minus 1)")

    sv = sub.add_parser("serve", help="serve the ZIMs with kiwix-serve in Docker (for local checks)")
    sv.add_argument("--out", type=Path, default=Path("out"), help="directory of the ZIMs (default ./out; every .zim in it is served)")
    sv.add_argument("--port", type=int, default=8080, help="local port (default 8080, on 127.0.0.1 only)")
    sv.add_argument("--image", default=KIWIX_IMAGE, help=f"kiwix-serve image (default {KIWIX_IMAGE})")
    sv.add_argument("--stop", action="store_true", help="stop the running kiwix-serve")

    ck = sub.add_parser("check", help="check a ZIM with zimcheck in Docker")
    ck.add_argument("zim", type=Path, help="the ZIM file to check")
    ck.add_argument("--image", default=ZIMTOOLS_IMAGE, help=f"zim-tools image (default {ZIMTOOLS_IMAGE})")

    sub.add_parser("report", help="show the summary, checks and events of the last sync")

    cv = sub.add_parser("convert", help="convert one work of the mirror to an HTML file (for checks)")
    cv.add_argument("work_id", type=int, help="work ID (the number of its book card)")
    cv.add_argument("-o", "--output", type=Path, help="output HTML file (default book-<work ID>.html)")

    sn = sub.add_parser("snapshot", help="store the mirror and the state database, or fetch them back (the state CI keeps between runs)")
    sn.add_argument("action", choices=["pull", "push", "info"],
                    help="pull: fetch the latest snapshot; push: upload a new one; info: describe the latest one")
    where = sn.add_mutually_exclusive_group()
    where.add_argument("--repo", help="keep them in a draft release of this GitHub repository (OWNER/NAME; default $GITHUB_REPOSITORY or origin)")
    where.add_argument("--dir", type=Path, help="keep them in this local directory instead")
    sn.add_argument("--tag", default="mirror-snapshot", help="tag of the draft release (default mirror-snapshot)")
    sn.add_argument("--keep", type=int, default=3, help="snapshots to keep after a push, newest first (default 3)")
    sn.add_argument("--force", action="store_true", help="on pull, overwrite the state database and mirror in --work")
    sn.add_argument("--allow-empty", action="store_true",
                    help="on pull, succeed when there is no snapshot yet (for the first run; otherwise exit code 3)")

    pb = sub.add_parser("publish", help="publish a built ZIM as a GitHub release; skipped when its inputs are those of the last one")
    pb.add_argument("report", type=Path, help="the .report.json of the build, next to its ZIM")
    pb.add_argument("--repo", help="GitHub repository (OWNER/NAME; default $GITHUB_REPOSITORY or origin)")
    pb.add_argument("--public", action="store_true", help="publish at once (default: a draft that only collaborators see)")
    pb.add_argument("--force", action="store_true", help="publish even when the inputs are those of the last release")
    return p


def cmd_sync(a: argparse.Namespace) -> int:
    from .sync import SyncOptions, sync

    summary = sync(SyncOptions(
        work_dir=a.work, min_interval=a.interval, contact=a.contact, persons=not a.no_persons, cards=a.cards,
        xhtml=a.xhtml, renewal=not a.no_renewal, revalidate=a.revalidate, only_persons=a.only_persons, limit=a.limit,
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
        only_persons=a.only_persons, limit=a.limit, fulltext=not a.no_fulltext, date=a.date, fonts=not a.no_fonts,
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
        sys.exit("docker not found")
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
    print(f"kiwix-serve {verb}: {', '.join(zims)} in {out}", file=stream)
    print(f"http://127.0.0.1:{port}/  (to stop it: aozora-zim serve --stop)", file=stream)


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
        print(f"kiwix-serve did not restart: {(exc.stderr or '').strip()}. Run aozora-zim serve.", file=sys.stderr)
        return
    if zims:
        _announce("restarted", out, zims, server.port, sys.stderr)
    else:
        print(f"kiwix-serve stopped: no ZIM file in {out}", file=sys.stderr)


def cmd_serve(a: argparse.Namespace) -> int:
    docker = _docker()
    if a.stop:
        subprocess.run([docker, "rm", "-f", CONTAINER], capture_output=True)
        print("stopped")
        return 0
    out = a.out.resolve()
    try:
        zims = _start_server(docker, out, a.port, a.image)
    except subprocess.CalledProcessError as exc:
        sys.exit(f"kiwix-serve did not start: {(exc.stderr or '').strip()}")
    if not zims:
        sys.exit(f"no ZIM file in {out}")
    _announce("started", out, zims, a.port, sys.stdout)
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
        print("no sync yet")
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
    files = [(kind, str(mirror.path_for(ref.url)), ref.url) for kind, ref in w.files() if mirror.exists(ref.url)]
    if not files:
        sys.exit("the mirror has no file of this work")
    b._init_worker({"listed": set(catalog.works), "persons": set(catalog.persons), "by_file": {}})
    _, kind, conv, error = b._convert((w.id, files))
    if conv is None or kind is None:
        sys.exit(error)
    if error:
        print(f"read from the {kind} instead: {error}", file=sys.stderr)
    ref = w.html if kind == "xhtml" else w.text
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
                print("No snapshot yet.", file=sys.stderr)
                return 0 if a.allow_empty else 3
            result = {k: v for k, v in result.items() if k != "shards"}
        else:
            result = snapshot.info(store)
            if result is None:
                print("No snapshot yet.", file=sys.stderr)
                return 0
            result = {k: v for k, v in result.items() if k != "shards"}
    except (snapshot.SnapshotError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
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
        print(f"error: {exc}", file=sys.stderr)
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
    logging.getLogger("fontTools").setLevel(logging.WARNING)  # it logs every step of the subsetting
    a = _parser().parse_args(argv)
    return {
        "sync": cmd_sync, "build": cmd_build, "serve": cmd_serve, "check": cmd_check,
        "report": cmd_report, "convert": cmd_convert, "snapshot": cmd_snapshot, "publish": cmd_publish,
    }[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
