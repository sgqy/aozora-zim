"""Snapshots: what they carry, what they leave out, and what a push uploads."""

from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from aozora_zim import snapshot
from aozora_zim.fetcher import PoliteClient
from aozora_zim.mirror import Mirror
from aozora_zim.snapshot import LocalStore, SnapshotError
from aozora_zim.state import State
from aozora_zim.sync import Syncer, SyncOptions

from test_incremental import make_catalog, make_work
from test_fetcher import without_robots

COLOPHON = "<p>本文</p><p>底本：「全集」筑摩書房<br>{extra}</p>"
CC_BY = "この作品は「クリエイティブ・コモンズ 表示 2.1 日本」（http://creativecommons.org/licenses/by/2.1/jp/）で公開されています。"


def xhtml_only(w):
    """A work whose only file is its XHTML: the snapshots of these tests hold XHTML files."""
    return replace(w, text=replace(w.text, url=""))


def page(extra: str = "") -> bytes:
    return f"<html><body>{COLOPHON.format(extra=extra)}</body></html>".encode("cp932")


@pytest.fixture
def work_dir(tmp_path: Path):
    """Four work files: public domain, copyrighted, copyrighted with CC BY, and one no longer listed."""
    root = tmp_path / "work"
    catalog = make_catalog(
        xhtml_only(make_work(1)),
        replace(xhtml_only(make_work(2)), copyrighted=True),
        replace(xhtml_only(make_work(3, pid=2)), copyrighted=True),
    )
    mirror, state = Mirror(root / "mirror"), State(root / "state.sqlite")
    bodies = {1: page(), 2: page(), 3: page(CC_BY), 4: page()}
    for wid, body in bodies.items():
        url = catalog.works[wid].html.url if wid in catalog.works else make_work(4, pid=3).html.url
        mirror.write(url, body)
        state.upsert_resource(url, kind="xhtml", work_id=wid, sha256=f"h{wid}", etag=f'"e{wid}"')
    index = "https://www.aozora.gr.jp/index_pages/whatsnew1.html"
    mirror.write(index, b"<html>new</html>")
    state.upsert_resource(index, kind="index", sha256="hi")
    state.close()
    return root, catalog


def test_round_trip_leaves_out_what_may_not_be_shared(work_dir, tmp_path):
    root, catalog = work_dir
    store = LocalStore(tmp_path / "store")
    result = snapshot.push(root, store, catalog=catalog, log=lambda _: None)
    assert (result["files"], result["withheld"]) == (3, 2)

    restored = tmp_path / "restored"
    manifest = snapshot.pull(restored, store, log=lambda _: None)
    assert manifest["seq"] == 1
    mirror = Mirror(restored / "mirror")
    assert [wid for wid in (1, 2, 3) if mirror.exists(catalog.works[wid].html.url)] == [1, 3]
    assert not mirror.exists(make_work(4, pid=3).html.url)
    assert mirror.read(catalog.works[3].html.url) == page(CC_BY)
    st = State(restored / "state.sqlite")
    flags = {r["work_id"]: r["withheld"] for r in st.resources("xhtml")}
    st.close()
    assert flags == {1: 0, 2: 1, 3: 0, 4: 1}
    local = State(root / "state.sqlite")  # the local state keeps its files and flags
    assert {r["withheld"] for r in local.resources()} == {0}
    local.close()


def test_push_uploads_only_what_changed_and_prunes_old_snapshots(work_dir, tmp_path):
    root, catalog = work_dir
    store = LocalStore(tmp_path / "store")
    quiet = {"catalog": catalog, "log": lambda _: None, "keep": 2}
    first = snapshot.push(root, store, **quiet)
    assert first["shards_uploaded"] == first["shards"] == 3  # cards (two buckets) and index

    second = snapshot.push(root, store, **quiet)
    assert second["shards_uploaded"] == 0  # only the state and the manifest travel

    Mirror(root / "mirror").write("https://www.aozora.gr.jp/index_pages/whatsnew1.html", b"<html>newer</html>")
    third = snapshot.push(root, store, **quiet)
    assert third["shards_uploaded"] == 1

    names = set(store.names())
    assert {n for n in names if n.startswith("manifest-")} == {"manifest-000002.json", "manifest-000003.json"}
    assert {n for n in names if n.startswith("state-")} == {"state-000002.sqlite.xz", "state-000003.sqlite.xz"}
    assert len([n for n in names if n.startswith("shard-index-")]) == 2  # both kept snapshots need theirs
    assert third["removed"] == 2  # manifest 1 and state 1


def test_pull_needs_force_to_overwrite_and_reports_an_empty_store(work_dir, tmp_path):
    root, catalog = work_dir
    store = LocalStore(tmp_path / "store")
    assert snapshot.pull(tmp_path / "fresh", store) is None
    snapshot.push(root, store, catalog=catalog, log=lambda _: None)
    with pytest.raises(SnapshotError):
        snapshot.pull(root, store, log=lambda _: None)
    assert snapshot.pull(root, store, force=True, log=lambda _: None)["seq"] == 1


def test_a_corrupt_shard_is_refused(work_dir, tmp_path):
    root, catalog = work_dir
    store = LocalStore(tmp_path / "store")
    snapshot.push(root, store, catalog=catalog, log=lambda _: None)
    shard = next(p for p in (tmp_path / "store").iterdir() if p.name.startswith("shard-index-"))
    shard.write_bytes(shard.read_bytes()[:-1] + b"\0")
    with pytest.raises(SnapshotError):
        snapshot.pull(tmp_path / "restored", store, log=lambda _: None)


def test_sync_treats_withheld_files_as_known(work_dir, tmp_path):
    root, catalog = work_dir
    store = LocalStore(tmp_path / "store")
    snapshot.push(root, store, catalog=catalog, log=lambda _: None)
    restored = tmp_path / "restored"
    snapshot.pull(restored, store, log=lambda _: None)

    s = Syncer(SyncOptions(work_dir=restored, persons=False))
    st = s.state
    for wid in (1, 2, 3):  # the index dates the previous run saw
        ref = catalog.works[wid].html
        st.upsert_resource(ref.url, kind="xhtml", csv_date=ref.date, csv_revision=ref.revision)
    assert s.plan(catalog, set()) == []  # nothing missing: work 2 is withheld, not lost

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("if-none-match"))
        if request.headers.get("if-none-match"):
            return httpx.Response(304)
        return httpx.Response(200, content=b'<html><div class="main_text">2</div></html>', headers={"ETag": '"e3"'})

    s.client.close()
    s.client = PoliteClient("test", transport=without_robots(handler), min_interval=0)
    status, body, changed, _ = s.get(catalog.works[2].html.url, "xhtml", work_id=2)
    assert (status, body, changed, seen) == (304, None, False, ['"e2"'])
    assert not s.mirror.exists(catalog.works[2].html.url)

    # if the work leaves copyright, the withheld file is fetched like a missing one: whole, without validators
    catalog.works[2] = replace(catalog.works[2], copyrighted=False)
    tasks = s.plan(catalog, set())
    assert [(t.work_id, t.reasons, t.need_body) for t in tasks] == [(2, ["missing"], True)]
    s.run_task(tasks[0], catalog)
    assert seen[-1] is None and s.mirror.exists(catalog.works[2].html.url)
    assert (st.resource(catalog.works[2].html.url)["withheld"], st.resource(catalog.works[2].html.url)["etag"]) == (0, '"e3"')
    st.close()
    s.client.close()


def test_bucket_keeps_an_author_together():
    assert snapshot.bucket("www.aozora.gr.jp/cards/000148/files/789_14547.html") == "cards20"
    assert snapshot.bucket("www.aozora.gr.jp/cards/000148/card789.html") == "cards20"
    assert snapshot.bucket("www.aozora.gr.jp/index_pages/person148.html") == "persons0"
    assert snapshot.bucket("www.aozora.gr.jp/index_pages/list_person_all_extended_utf8.zip") == "index"
    assert snapshot.bucket("www.aozora-renewal.cloud/index.html") == "index"
