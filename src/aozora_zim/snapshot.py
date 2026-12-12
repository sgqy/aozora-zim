"""Mirror snapshots: the permanent state that carries one CI run to the next.

A CI runner starts empty. Before a sync it pulls the newest snapshot and after
the sync it pushes a new one, so the crawler keeps its validators and never
has to fetch the whole site again. A snapshot is a set of files in a store,
normally the assets of one draft release (visible only to people with push
access to the repository):

    manifest-000042.json            what belongs to snapshot 42; the highest number wins
    state-000042.sqlite.xz          the state database
    shard-cards07-<digest>.tar.xz   the mirror, in shards
    ...

A shard is named after its content (the paths and hashes of its files), so a
push uploads only the shards that changed, and a day without changes costs one
small state file. A push uploads shards and state first and the manifest last,
and deletes old files only after that: an interrupted push leaves the previous
snapshot whole.

Work files the ZIM may not carry stay out of every snapshot: works the index no
longer lists (withdrawn, often at a rights holder's request) and copyrighted
works whose colophon grants no free license. Their state rows keep the
validators and get ``withheld = 1``, so the next sync asks the server with
If-None-Match instead of downloading them again.
"""

from __future__ import annotations

import hashlib
import io
import json
import lzma
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from . import __version__
from .aozoratext import work_license
from .catalog import FREE_LICENSES, Catalog
from .github import GitHub
from .mirror import Mirror
from .state import State, now

FORMAT = 1
SNAPSHOT_TAG = "mirror-snapshot"
CARD_BUCKETS = 32
PERSON_BUCKETS = 4
MANIFEST = re.compile(r"manifest-(\d{6})\.json")
OURS = re.compile(r"manifest-\d{6}\.json|state-\d{6}\.sqlite\.xz|shard-[a-z0-9]+-[0-9a-f]{16}\.tar\.xz")
RELEASE_BODY = (
    "Working state of the aozora-zim CI (mirror and state database). "
    "Kept as a draft and updated by the update workflow; do not publish or edit."
)


class SnapshotError(RuntimeError):
    pass


def _log(message: str) -> None:
    print(message, file=sys.stderr)


# ----------------------------------------------------------------------------
# stores
# ----------------------------------------------------------------------------
class Store(Protocol):
    def names(self) -> dict[str, int]: ...
    def download(self, name: str, dest: Path) -> None: ...
    def upload(self, src: Path, name: str) -> None: ...
    def delete(self, name: str) -> None: ...


class LocalStore:
    """A directory as a store: for tests, or for snapshots kept on a local disk."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def names(self) -> dict[str, int]:
        if not self.root.is_dir():
            return {}
        return {p.name: p.stat().st_size for p in self.root.iterdir() if p.is_file() and not p.name.endswith(".part")}

    def download(self, name: str, dest: Path) -> None:
        shutil.copyfile(self.root / name, dest)

    def upload(self, src: Path, name: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / (name + ".part")
        shutil.copyfile(src, tmp)
        os.replace(tmp, self.root / name)

    def delete(self, name: str) -> None:
        (self.root / name).unlink(missing_ok=True)


class ReleaseStore:
    """The assets of one draft release on GitHub."""

    def __init__(self, gh: GitHub, tag: str = SNAPSHOT_TAG) -> None:
        self.gh = gh
        self.tag = tag
        self.release = gh.release(tag)
        if self.release is not None and not self.release["draft"]:
            raise SnapshotError(f"release {tag} is published. Snapshots go only in a draft release: make it a draft again, "
                                    "or use another --tag")
        self._assets = {a["name"]: a for a in gh.assets(self.release)} if self.release else {}

    def names(self) -> dict[str, int]:
        return {name: a["size"] for name, a in self._assets.items() if a.get("state", "uploaded") == "uploaded"}

    def download(self, name: str, dest: Path) -> None:
        self.gh.download(self._assets[name], dest)

    def upload(self, src: Path, name: str) -> None:
        if self.release is None:
            self.release = self.gh.create_release(self.tag, "Mirror snapshot (CI state)", RELEASE_BODY, draft=True)
        self._assets[name] = self.gh.upload(self.release, src, name)

    def delete(self, name: str) -> None:
        asset = self._assets.pop(name, None)
        if asset is not None:
            self.gh.delete_asset(asset)


# ----------------------------------------------------------------------------
# what goes in
# ----------------------------------------------------------------------------
def bucket(rel: str) -> str:
    """The shard of a mirror path: one author's files travel together, index pages (which change most) apart."""
    parts = rel.split("/")
    if len(parts) >= 4 and parts[1] == "cards" and parts[2].isdigit():
        return f"cards{int(parts[2]) % CARD_BUCKETS:02d}"
    m = re.fullmatch(r"person(\d+)\.html", parts[-1])
    if m and len(parts) == 3 and parts[1] == "index_pages":
        return f"persons{int(m[1]) % PERSON_BUCKETS}"
    return "index"


@dataclass
class Selection:
    files: dict[str, Path]  # mirror path -> file on disk
    withheld: list[str]  # URLs whose body stays out


def select(state: State, mirror: Mirror, catalog: Catalog) -> Selection:
    """The mirrored files a snapshot carries, and the work files it leaves out."""
    files: dict[str, Path] = {}
    withheld: list[str] = []
    for row in state.resources():
        path = mirror.path_for(row["url"])
        if not path.is_file():
            continue
        if row["kind"] in ("xhtml", "textzip") and not _may_carry(row, path, catalog):
            withheld.append(row["url"])
            continue
        files[path.relative_to(mirror.root).as_posix()] = path
    return Selection(files, sorted(withheld))


def _may_carry(row: sqlite3.Row, path: Path, catalog: Catalog) -> bool:
    work = catalog.works.get(row["work_id"])
    if work is None:
        return False  # no longer listed
    if not work.copyrighted:
        return True
    found = work_license(row["kind"], path.read_bytes())
    return found is not None and found[0] in FREE_LICENSES


# ----------------------------------------------------------------------------
# push / pull
# ----------------------------------------------------------------------------
def push(work_dir: Path, store: Store, keep: int = 3, catalog: Catalog | None = None,
         log: Callable[[str], None] = _log) -> dict[str, Any]:
    """Upload the mirror and the state as a new snapshot; keep the newest ``keep`` snapshots."""
    mirror = Mirror(work_dir / "mirror")
    state_path = work_dir / "state.sqlite"
    if not state_path.is_file():
        raise SnapshotError(f"{state_path} does not exist: nothing to upload")
    state = State(state_path)
    try:
        if catalog is None:
            from .sync import load_mirrored_catalog

            catalog, _ = load_mirrored_catalog(mirror)
        sel = select(state, mirror, catalog)
    finally:
        state.close()

    names = store.names()
    seqs = sorted(int(m[1]) for n in names if (m := MANIFEST.fullmatch(n)))
    seq = seqs[-1] + 1 if seqs else 1
    uploaded = sent = 0
    with tempfile.TemporaryDirectory(prefix="aozora-snapshot-") as tmpdir:
        tmp = Path(tmpdir)
        manifests: dict[int, dict[str, Any]] = {}
        for s in seqs:
            try:
                manifests[s] = _read_manifest(store, s, tmp)
            except (OSError, ValueError) as exc:  # unreadable: pruned below like any old snapshot
                log(f"  skipping manifest-{s:06d}.json, which cannot be read: {exc}")
        known = {e["name"]: e for m in manifests.values() for e in m["shards"]}

        groups: dict[str, list[tuple[str, Path]]] = defaultdict(list)
        for rel, path in sorted(sel.files.items()):
            groups[bucket(rel)].append((rel, path))
        shards = []
        for b in sorted(groups):
            files = groups[b]
            digest = _digest([(rel, _sha256(path)) for rel, path in files])
            name = f"shard-{b}-{digest[:16]}.tar.xz"
            entry = known.get(name)
            if entry is None or name not in names:
                dest = tmp / name
                _write_shard(dest, files)
                store.upload(dest, name)
                entry = {"name": name, "bucket": b, "files": len(files),
                         "bytes": sum(p.stat().st_size for _, p in files),
                         "sha256": _sha256(dest), "size": dest.stat().st_size}
                uploaded += 1
                sent += entry["size"]
                dest.unlink()
                log(f"  uploading {name} ({entry['files']} files, {entry['size'] / 1e6:.1f} MB)")
            shards.append(entry)

        state_name = f"state-{seq:06d}.sqlite.xz"
        db = tmp / "state.sqlite"
        _copy_state(state_path, db, sel.withheld)
        packed = tmp / state_name
        _xz(db, packed)
        store.upload(packed, state_name)
        sent += packed.stat().st_size

        manifest = {
            "format": FORMAT,
            "seq": seq,
            "created": now(),
            "tool": f"aozora-zim {__version__}",
            "origin": {key: os.environ[env] for key, env in (
                ("repository", "GITHUB_REPOSITORY"), ("run_id", "GITHUB_RUN_ID"), ("commit", "GITHUB_SHA"),
            ) if os.environ.get(env)},
            "files": len(sel.files),
            "bytes": sum(e["bytes"] for e in shards),
            "withheld": len(sel.withheld),
            "state": {"name": state_name, "sha256": _sha256(packed), "size": packed.stat().st_size},
            "shards": shards,
        }
        manifest_path = tmp / f"manifest-{seq:06d}.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        store.upload(manifest_path, manifest_path.name)  # last: from here on the new snapshot is complete
        manifests[seq] = manifest

    removed = _prune(store, manifests, keep)
    return {"seq": seq, "files": len(sel.files), "withheld": len(sel.withheld), "shards": len(shards),
            "shards_uploaded": uploaded, "bytes_uploaded": sent, "removed": len(removed)}


def pull(work_dir: Path, store: Store, force: bool = False,
         log: Callable[[str], None] = _log) -> dict[str, Any] | None:
    """Restore the newest snapshot into ``work_dir``. Returns its manifest, or None when there is none."""
    seqs = sorted(int(m[1]) for n in store.names() if (m := MANIFEST.fullmatch(n)))
    if not seqs:
        return None
    state_path = work_dir / "state.sqlite"
    mirror_root = work_dir / "mirror"
    if state_path.exists() or (mirror_root.is_dir() and any(mirror_root.iterdir())):
        if not force:
            raise SnapshotError(f"{work_dir} already has a state database or mirror. To overwrite them with the snapshot, add --force")
        for suffix in ("", "-wal", "-shm"):
            state_path.with_name(state_path.name + suffix).unlink(missing_ok=True)
        shutil.rmtree(mirror_root, ignore_errors=True)
    mirror_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="aozora-snapshot-") as tmpdir:
        tmp = Path(tmpdir)
        manifest = _read_manifest(store, seqs[-1], tmp)
        if manifest.get("format") != FORMAT:
            raise SnapshotError(f"snapshot format {manifest.get('format')} is not {FORMAT}, the one this version reads")
        for entry in manifest["shards"]:
            path = _fetch(store, entry, tmp)
            with lzma.open(path) as xz, tarfile.open(fileobj=xz, mode="r|") as tar:
                tar.extractall(mirror_root, filter="data")
            path.unlink()
        path = _fetch(store, manifest["state"], tmp)
        _unxz(path, state_path)
    log(f"Restored snapshot {manifest['seq']} ({manifest['created']}): {manifest['files']:,} files, "
        f"{manifest['bytes'] / 1e6:.1f} MB, {manifest['withheld']} kept as validators only")
    return manifest


def info(store: Store) -> dict[str, Any] | None:
    """The newest manifest, plus what the store holds in total."""
    names = store.names()
    seqs = sorted(int(m[1]) for n in names if (m := MANIFEST.fullmatch(n)))
    if not seqs:
        return None
    with tempfile.TemporaryDirectory(prefix="aozora-snapshot-") as tmpdir:
        manifest = _read_manifest(store, seqs[-1], Path(tmpdir))
    manifest["store"] = {"snapshots": len(seqs), "assets": len(names), "bytes": sum(names.values())}
    return manifest


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def _digest(entries: list[tuple[str, str]]) -> str:
    h = hashlib.sha256()
    for rel, sha in entries:
        h.update(f"{rel}\t{sha}\n".encode())
    return h.hexdigest()


def _write_shard(dest: Path, files: list[tuple[str, Path]]) -> None:
    """A tar.xz with fixed metadata: the same files always give the same bytes."""
    with lzma.open(dest, "wb", preset=6) as xz, tarfile.open(fileobj=xz, mode="w", format=tarfile.PAX_FORMAT) as tar:
        for rel, path in files:
            data = path.read_bytes()
            item = tarfile.TarInfo(rel)
            item.size, item.mtime, item.mode = len(data), 0, 0o644
            tar.addfile(item, io.BytesIO(data))


def _copy_state(src: Path, dest: Path, withheld: list[str]) -> None:
    """A consistent, compacted copy of the state, with the withheld rows marked."""
    con = sqlite3.connect(src)
    try:
        con.execute("VACUUM INTO ?", (str(dest),))
    finally:
        con.close()
    con = sqlite3.connect(dest)
    try:
        con.executemany("UPDATE resources SET withheld = 1 WHERE url = ?", [(u,) for u in withheld])
        con.commit()
        con.execute("PRAGMA journal_mode = DELETE")  # one self-contained file
    finally:
        con.close()


def _xz(src: Path, dest: Path) -> None:
    with src.open("rb") as fi, lzma.open(dest, "wb", preset=6) as fo:
        shutil.copyfileobj(fi, fo, 1 << 20)


def _unxz(src: Path, dest: Path) -> None:
    tmp = dest.with_name(dest.name + ".part")
    with lzma.open(src) as fi, tmp.open("wb") as fo:
        shutil.copyfileobj(fi, fo, 1 << 20)
    os.replace(tmp, dest)


def _read_manifest(store: Store, seq: int, tmp: Path) -> dict[str, Any]:
    name = f"manifest-{seq:06d}.json"
    store.download(name, tmp / name)
    return json.loads((tmp / name).read_text(encoding="utf-8"))


def _fetch(store: Store, entry: dict[str, Any], tmp: Path) -> Path:
    dest = tmp / entry["name"]
    store.download(entry["name"], dest)
    if dest.stat().st_size != entry["size"] or _sha256(dest) != entry["sha256"]:
        raise SnapshotError(f"{entry['name']} has the wrong size or checksum: the snapshot may be damaged")
    return dest


def _prune(store: Store, manifests: dict[int, dict[str, Any]], keep: int) -> list[str]:
    """Delete snapshots older than the newest ``keep``, and any file no kept snapshot refers to."""
    live: set[str] = set()
    for seq in sorted(manifests)[-max(keep, 1):]:
        m = manifests[seq]
        live.add(f"manifest-{seq:06d}.json")
        live.add(m["state"]["name"])
        live.update(e["name"] for e in m["shards"])
    removed = []
    for name in sorted(store.names()):
        if OURS.fullmatch(name) and name not in live:
            store.delete(name)
            removed.append(name)
    return removed
