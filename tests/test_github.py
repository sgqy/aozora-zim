"""The GitHub release client, the release store and publish, against a fake API."""

import json
import re
from pathlib import Path

import httpx
import pytest

from aozora_zim import publish as pub
from aozora_zim import snapshot
from aozora_zim.github import GitHub
from aozora_zim.snapshot import ReleaseStore, SnapshotError

API = "https://api.test"
UPLOADS = "https://uploads.test"


class FakeGitHub:
    """Just enough of the releases API: listing with pagination, drafts, assets, uploads."""

    def __init__(self) -> None:
        self.releases: list[dict] = []
        self.assets: dict[int, dict] = {}  # id -> asset (with "release" and "data")
        self.next_id = 100
        self.fail_next_upload = False
        self.calls: list[str] = []

    def add_release(self, tag: str, draft: bool = True, **kw) -> dict:
        self.next_id += 1
        rel = {"id": self.next_id, "tag_name": tag, "draft": draft, "name": kw.get("name", tag),
               "body": kw.get("body", ""), "prerelease": kw.get("prerelease", False),
               "html_url": f"https://github.test/r/{tag}",
               "upload_url": f"{UPLOADS}/repos/o/r/releases/{self.next_id}/assets{{?name,label}}"}
        self.releases.insert(0, rel)  # newest first, like GitHub
        return rel

    def add_asset(self, release_id: int, name: str, data: bytes) -> dict:
        self.next_id += 1
        asset = {"id": self.next_id, "name": name, "size": len(data), "state": "uploaded",
                 "release": release_id, "data": data}
        self.assets[self.next_id] = asset
        return asset

    @staticmethod
    def public(asset: dict) -> dict:
        return {k: v for k, v in asset.items() if k not in ("release", "data")}

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, method = request.url, request.method
        self.calls.append(f"{method} {url.path}")
        if url.host == "uploads.test":
            rid = int(url.path.split("/")[-2])
            name = url.params["name"]
            if self.fail_next_upload:  # GitHub keeps a broken asset around after a failed upload
                self.fail_next_upload = False
                self.add_asset(rid, name, b"")
                return httpx.Response(502)
            if any(a["release"] == rid and a["name"] == name for a in self.assets.values()):
                return httpx.Response(422, json={"errors": [{"code": "already_exists"}]})
            return httpx.Response(201, json=self.public(self.add_asset(rid, name, request.read())))
        if m := re.fullmatch(r"/repos/o/r/releases/assets/(\d+)", url.path):
            asset = self.assets.get(int(m[1]))
            if method == "DELETE":
                self.assets.pop(int(m[1]), None)
                return httpx.Response(204)
            return httpx.Response(200, content=asset["data"])
        if m := re.fullmatch(r"/repos/o/r/releases/(\d+)/assets", url.path):
            items = [self.public(a) for a in self.assets.values() if a["release"] == int(m[1])]
            return httpx.Response(200, json=items)
        if url.path == "/repos/o/r/releases":
            if method == "POST":
                body = json.loads(request.content)
                return httpx.Response(201, json=self.add_release(body.pop("tag_name"), body.pop("draft"), **body))
            page = int(url.params.get("page", "1"))  # one release per page, to exercise pagination
            headers = {}
            if page < len(self.releases):
                headers["Link"] = f'<{API}/repos/o/r/releases?per_page=100&page={page + 1}>; rel="next"'
            return httpx.Response(200, json=self.releases[page - 1:page], headers=headers)
        return httpx.Response(404)


@pytest.fixture
def fake():
    return FakeGitHub()


@pytest.fixture
def gh(fake):
    client = GitHub("o/r", "token", api=API, transport=httpx.MockTransport(fake.handler), pause=0)
    yield client
    client.close()


def test_drafts_are_found_by_listing(fake, gh):
    fake.add_release("mirror-snapshot")
    fake.add_release("zim-2026-12-01", draft=False)
    fake.add_release("zim-2026-12-12")
    assert gh.release("mirror-snapshot")["draft"] is True  # on the last of three pages
    assert gh.release("nothing") is None


def test_release_store_refuses_a_published_release(fake, gh):
    fake.add_release("mirror-snapshot", draft=False)
    with pytest.raises(SnapshotError):
        ReleaseStore(gh)


def test_snapshot_round_trip_through_a_release(fake, gh, tmp_path):
    from test_snapshot import page
    from aozora_zim.mirror import Mirror
    from aozora_zim.state import State
    from test_incremental import make_catalog, make_work

    root = tmp_path / "work"
    catalog = make_catalog(make_work(1))
    Mirror(root / "mirror").write(catalog.works[1].html.url, page())
    st = State(root / "state.sqlite")
    st.upsert_resource(catalog.works[1].html.url, kind="xhtml", work_id=1, sha256="h")
    st.close()

    snapshot.push(root, ReleaseStore(gh), catalog=catalog, log=lambda _: None)
    assert fake.releases[0]["tag_name"] == "mirror-snapshot" and fake.releases[0]["draft"]
    fake.fail_next_upload = True  # the next push meets a broken upload and replaces it
    snapshot.push(root, ReleaseStore(gh), catalog=catalog, log=lambda _: None)
    names = sorted(a["name"] for a in fake.assets.values())
    assert [n for n in names if n.startswith("manifest-")] == ["manifest-000001.json", "manifest-000002.json"]
    assert all(a["size"] > 0 for a in fake.assets.values())

    manifest = snapshot.pull(tmp_path / "restored", ReleaseStore(gh), log=lambda _: None)
    assert manifest["seq"] == 2
    assert Mirror(tmp_path / "restored" / "mirror").read(catalog.works[1].html.url) == page()


def _report(out: Path, files_sha: str, name: str = "aozorabunko_ja_sample") -> Path:
    zim = out / f"{name}_nopic_2026-12.zim"
    zim.write_bytes(b"ZIM\x04fake")
    report = {"zim": str(zim), "date": "2026-12-12", "version": "0.1.0", "options": {"name": name},
              "counts": {"included": 451, "external": 4, "persons": 4}, "licenses": {"CC BY 2.1 JP": 19},
              "inputs": {"works": 451, "files_sha256": files_sha, "old_csv_sha256": "c"}}
    path = zim.with_suffix(".report.json")
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def test_publish_skips_unchanged_inputs_and_drafts_by_default(fake, gh, tmp_path):
    first = pub.publish(gh, _report(tmp_path, "aaa"))
    assert first["published"] and first["draft"] and first["tag"] == "zim-2026-12-12"
    rel = fake.releases[0]
    assert rel["draft"] and rel["prerelease"]  # a sample is marked as a pre-release
    assert sorted(a["name"] for a in fake.assets.values()) == [
        "aozorabunko_ja_sample_nopic_2026-12.report.json",
        "aozorabunko_ja_sample_nopic_2026-12.zim",
        "aozorabunko_ja_sample_nopic_2026-12.zim.sha256",
    ]
    assert "| Works | 451 (19 under CC BY 2.1 JP) |" in rel["body"]

    again = pub.publish(gh, _report(tmp_path, "aaa"))
    assert again == {"published": False, "reason": "inputs unchanged", "previous": "zim-2026-12-12"}

    changed = pub.publish(gh, _report(tmp_path, "bbb"), public=True)
    assert changed["tag"] == "zim-2026-12-12-2" and changed["draft"] is False
    assert fake.releases[0]["draft"] is False and fake.releases[0]["tag_name"] == "zim-2026-12-12-2"
