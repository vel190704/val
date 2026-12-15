"""J1: watched folders → draft projects. Fake byte files, never real media; no ingest is run."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from studio import watch
from studio.db.models import Job, MediaAsset, Project, WatchedFile

T0 = datetime(2026, 12, 14, 20, 0, tzinfo=UTC)


@pytest.fixture
def clips(storage, tmp_path, monkeypatch):
    from studio.config import get_settings

    root = tmp_path / "clips"
    (root / "obs").mkdir(parents=True)
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(root))
    get_settings.cache_clear()
    return root


@pytest.fixture
def s(clips):
    from studio.db.session import session_scope

    with session_scope() as sess:
        yield sess


def write(p, size=2 * 1024 * 1024, at=T0, fill=b"\x01"):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "wb") as f:
        f.write(fill * size)
    os.utime(p, (at.timestamp(), at.timestamp()))
    return p


def watch_on(s, folder, added=T0 - timedelta(hours=1), **kw):
    cfg = watch.set_config(s, {"enabled": True, "folders": [{"path": str(folder)}],
                               "settle_s": 30, **kw}, now=added)
    return cfg


def test_folder_must_be_under_source_roots(s, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    with pytest.raises(watch.WatchError, match="outside"):
        watch.set_config(s, {"folders": [{"path": str(outside)}]})
    with pytest.raises(watch.WatchError, match="not found"):
        watch.set_config(s, {"folders": [{"path": str(tmp_path / "nope")}]})


def test_off_by_default(s):
    assert watch.get_config(s)["enabled"] is False
    assert watch.maybe_scan(s) is None


def test_a_recording_is_imported_only_after_it_settles(s, clips):
    watch_on(s, clips / "obs")
    f = write(clips / "obs" / "2026-12-14 20-00-00.mkv", at=T0)
    r1 = watch.scan(s, now=T0 + timedelta(seconds=5))
    assert r1["new"] == 1 and not r1["imported"]
    row = s.exec(select(WatchedFile)).one()
    assert row.status == "settling"
    # second scan, unchanged, but the file is only 10 s old: OBS may still be writing
    watch.scan(s, now=T0 + timedelta(seconds=10))
    assert row.status == "settling"
    # still growing: the stability count resets
    write(f, size=3 * 1024 * 1024, at=T0 + timedelta(seconds=40))
    watch.scan(s, now=T0 + timedelta(seconds=80))
    s.refresh(row)
    assert row.status == "settling" and row.stable_scans == 0
    r = watch.scan(s, now=T0 + timedelta(seconds=120))
    s.refresh(row)
    assert row.status == "imported" and len(r["imported"]) == 1
    p = s.get(Project, row.project_id)
    assert p.origin == "watch" and p.title.startswith("Draft")
    a = s.get(MediaAsset, row.asset_id)
    assert a.source_mode == "reference" and a.source_path == str(f)
    assert s.exec(select(Job).where(Job.project_id == p.id)).first() is not None
    # the original is untouched
    assert f.stat().st_size == 3 * 1024 * 1024
    # scanning again imports nothing new
    assert not watch.scan(s, now=T0 + timedelta(seconds=200))["imported"]
    assert len(s.exec(select(Project)).all()) == 1


def test_files_already_there_are_listed_not_imported(s, clips):
    write(clips / "obs" / "old.mkv", at=T0 - timedelta(days=2))
    watch_on(s, clips / "obs", added=T0)
    watch.scan(s, now=T0 + timedelta(minutes=1))
    watch.scan(s, now=T0 + timedelta(minutes=2))
    row = s.exec(select(WatchedFile)).one()
    assert row.status == "existing" and "before" in row.note
    assert s.exec(select(Project)).first() is None
    assert watch.import_file(s, row) == "imported"


def test_a_copy_of_an_imported_file_is_a_duplicate(s, clips):
    watch_on(s, clips / "obs")
    write(clips / "obs" / "a.mkv", at=T0, fill=b"\x07")
    write(clips / "obs" / "copy of a.mkv", at=T0, fill=b"\x07")
    for sec in (40, 80):
        watch.scan(s, now=T0 + timedelta(seconds=sec))
    rows = {r.path.rsplit("/", 1)[-1]: r for r in s.exec(select(WatchedFile)).all()}
    statuses = sorted(r.status for r in rows.values())
    assert statuses == ["duplicate", "imported"]
    assert len(s.exec(select(Project)).all()) == 1


def test_media_added_by_hand_is_not_imported_again(s, clips):
    from studio import services

    f = write(clips / "obs" / "manual.mkv", at=T0)
    p = services.create_project(s, "by hand")
    services.add_local_media(s, p.id, f)
    watch_on(s, clips / "obs")
    for sec in (40, 80):
        watch.scan(s, now=T0 + timedelta(seconds=sec))
    row = s.exec(select(WatchedFile)).one()
    assert row.status == "duplicate" and row.project_id == p.id


def test_small_temp_and_hidden_files_are_skipped(s, clips):
    watch_on(s, clips / "obs")
    write(clips / "obs" / "tiny.mkv", size=10, at=T0)
    write(clips / "obs" / ".hidden.mkv", at=T0)
    write(clips / "obs" / "rec.mp4.part", at=T0)
    write(clips / "obs" / "notes.txt", at=T0)
    for sec in (40, 80):
        watch.scan(s, now=T0 + timedelta(seconds=sec))
    rows = s.exec(select(WatchedFile)).all()
    assert [r.status for r in rows] == ["ignored"]


def test_subfolders_only_when_recursive(s, clips):
    write(clips / "obs" / "day1" / "r.mkv", at=T0)
    watch_on(s, clips / "obs")
    watch.scan(s, now=T0 + timedelta(seconds=40))
    assert s.exec(select(WatchedFile)).first() is None
    watch.set_config(s, {"enabled": True, "folders": [{"path": str(clips / "obs"),
                                                       "recursive": True}]})
    watch.scan(s, now=T0 + timedelta(seconds=40))
    assert s.exec(select(WatchedFile)).first() is not None


def test_a_vanished_settling_file_is_marked_gone(s, clips):
    watch_on(s, clips / "obs")
    f = write(clips / "obs" / "x.mkv", at=T0)
    watch.scan(s, now=T0 + timedelta(seconds=5))
    f.unlink()
    watch.scan(s, now=T0 + timedelta(seconds=10))
    assert s.exec(select(WatchedFile)).one().status == "gone"


def test_without_auto_import_settled_files_wait(s, clips):
    watch_on(s, clips / "obs")
    write(clips / "obs" / "r.mkv", at=T0)
    for sec in (40, 80):
        watch.scan(s, now=T0 + timedelta(seconds=sec), auto_import=False)
    assert s.exec(select(WatchedFile)).one().status == "ready"


def test_api(clips):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app

    write(clips / "obs" / "old.mkv", at=T0 - timedelta(days=1))
    with TestClient(create_app()) as c:
        assert c.get("/api/watch").json()["enabled"] is False
        assert c.put("/api/watch", json={"folders": [{"path": "/"}]}).status_code == 422
        cfg = c.put("/api/watch", json={"enabled": True,
                                        "folders": [{"path": str(clips / "obs")}]}).json()
        assert cfg["folders"][0]["added_at"]
        c.post("/api/watch/scan")
        files = c.get("/api/watch/files").json()
        assert [f["status"] for f in files] == ["existing"]
        fid = files[0]["id"]
        out = c.post(f"/api/watch/files/{fid}/import").json()
        assert out["status"] == "imported"
        assert c.post(f"/api/watch/files/{fid}/import").status_code == 409
        projects = c.get("/api/projects").json()
        assert projects[0]["origin"] == "watch"
