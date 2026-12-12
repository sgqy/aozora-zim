"""The planning side of sync: what gets fetched, and why."""

from dataclasses import replace
from pathlib import Path

from aozora_zim.catalog import Catalog, Credit, FileRef, Person, Work
from aozora_zim.config import OLD_BASE
from aozora_zim.sync import Syncer, SyncOptions, merge_catalogs


def make_work(wid: int, file_id: int = 1, date: str = "2020-01-01", rev: str = "0", pid: int = 1) -> Work:
    url = f"{OLD_BASE}cards/{pid:06d}/files/{wid}_{file_id}.html"
    return Work(
        id=wid, title=f"作品{wid}", title_yomi="さくひん", sort_yomi="さくひん", subtitle="", subtitle_yomi="",
        original_title="", first_appearance="", ndc="NDC 913", kana_type="新字新仮名", copyrighted=False,
        published="2020-01-01", updated=date, card_url=f"{OLD_BASE}cards/{pid:06d}/card{wid}.html",
        inputter="", proofreader="",
        text=FileRef(f"{OLD_BASE}cards/{pid:06d}/files/{wid}_ruby_{file_id}.zip", date, "ShiftJIS", "JIS X 0208", rev),
        html=FileRef(url, date, "ShiftJIS", "JIS X 0208", rev),
        credits=[Credit(pid, "著者")],
    )


def make_catalog(*works: Work) -> Catalog:
    person = Person(1, "夏目", "漱石", "なつめ", "そうせき", "なつめ", "そうせき", "Natsume", "Soseki", "", "", False)
    return Catalog(works={w.id: w for w in works}, persons={1: person})


def syncer(tmp_path: Path) -> Syncer:
    return Syncer(SyncOptions(work_dir=tmp_path, persons=False))


def test_merge_prefers_old_site_and_adds_renewal_only_works():
    old = make_catalog(make_work(1), make_work(2, file_id=5))
    new = make_catalog(make_work(1), make_work(2, file_id=6), make_work(3))
    merged, info = merge_catalogs(old, new)
    assert sorted(merged.works) == [1, 2, 3]
    assert merged.works[2].html.basename == "2_5.html"  # 旧館 wins
    assert info["only_secondary"] == [3] and info["file_mismatch"] == [2]


def test_plan_fetches_missing_and_changed_files_only(tmp_path):
    s = syncer(tmp_path)
    cat = make_catalog(make_work(1), make_work(2), make_work(3))
    # pretend 1 and 2 were fetched before with the dates the index had then
    for wid in (1, 2):
        ref = cat.works[wid].text
        s.mirror.write(ref.url, b"x")
        s.state.upsert_resource(ref.url, kind="textzip", work_id=wid, sha256="h", csv_date=ref.date, csv_revision="0")
    cat.works[2] = make_work(2, date="2021-05-05", rev="1")  # the index now declares a revision
    tasks = {t.work_id: (t.kind, t.reasons) for t in s.plan(cat, set())}
    assert tasks == {2: ("textzip", ["index_changed"]), 3: ("textzip", ["missing"])}
    s.state.close()
    s.client.close()


def test_xhtml_brings_the_official_pages_last(tmp_path):
    cat = make_catalog(make_work(1), make_work(2), replace(make_work(3), text=replace(make_work(3).text, url="")))
    s = syncer(tmp_path)
    assert [(t.kind, t.work_id) for t in s.plan(cat, set())] == [("textzip", 1), ("textzip", 2), ("xhtml", 3)]
    s.state.close()
    s.client.close()
    s = Syncer(SyncOptions(work_dir=tmp_path, persons=False, xhtml=True))
    ref = cat.works[2].html
    s.mirror.write(ref.url, b"x")
    s.state.upsert_resource(ref.url, kind="xhtml", work_id=2, sha256="h", csv_date=ref.date, csv_revision="0")
    tasks = s.plan(cat, set())
    assert [(t.kind, t.work_id, t.reasons) for t in tasks] == [
        ("textzip", 1, ["missing"]), ("textzip", 2, ["missing"]), ("xhtml", 3, ["missing"]), ("xhtml", 1, ["missing"])]
    assert tasks[3].url == cat.works[1].html.url
    s.state.close()
    s.client.close()


def test_the_xhtml_stands_in_for_a_text_that_failed(tmp_path):
    cat = make_catalog(make_work(1), make_work(2))
    s = syncer(tmp_path)
    s.state.upsert_resource(cat.works[1].text.url, kind="textzip", work_id=1, failures=1, retry_after="2999-01-01")
    tasks = s.plan(cat, set())
    assert [(t.kind, t.work_id, t.reasons) for t in tasks] == [
        ("xhtml", 1, ["missing", "textzip_unavailable"]), ("textzip", 2, ["missing"])]
    s.state.close()
    s.client.close()


def test_revalidation_picks_oldest_checked_files(tmp_path):
    s = Syncer(SyncOptions(work_dir=tmp_path, persons=False, revalidate=0.5))
    cat = make_catalog(*(make_work(i) for i in range(1, 5)))
    for wid in range(1, 5):
        ref = cat.works[wid].text
        s.mirror.write(ref.url, b"x")
        s.state.upsert_resource(ref.url, kind="textzip", work_id=wid, sha256="h", csv_date=ref.date,
                                csv_revision="0", validated_at=f"2026-01-0{wid}T00:00:00Z")
    tasks = s.plan(cat, set())
    assert [(t.work_id, t.reasons) for t in tasks] == [(1, ["revalidate"]), (2, ["revalidate"])]
    s.state.close()
    s.client.close()
