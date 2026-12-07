import shutil

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(storage, tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings
    get_settings.cache_clear()
    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        c.clips = clips
        yield c


def _project(c, title="t"):
    r = c.post("/api/projects", json={"title": title})
    assert r.status_code == 201
    return r.json()["id"]


def test_projects_crud(client):
    pid = _project(client, "my short")
    assert client.get(f"/api/projects/{pid}").json()["title"] == "my short"
    assert [p["id"] for p in client.get("/api/projects").json()] == [pid]
    assert client.get("/api/projects/nope").status_code == 404
    assert client.post("/api/projects", json={"title": ""}).status_code == 422


def test_local_media_outside_roots_forbidden(client, tmp_path):
    pid = _project(client)
    outside = tmp_path / "secret.mkv"
    outside.write_bytes(b"x")
    r = client.post(f"/api/projects/{pid}/media/local", json={"path": str(outside)})
    assert r.status_code == 403
    traversal = str(client.clips / ".." / "secret.mkv")
    assert client.post(f"/api/projects/{pid}/media/local",
                       json={"path": traversal}).status_code == 403


def test_fs_browse(client):
    (client.clips / "Match 1").mkdir()
    (client.clips / "Match 1" / "ace clip.mkv").write_bytes(b"abc")
    (client.clips / "notes.txt").write_text("x")
    roots = client.get("/api/fs").json()
    assert roots["path"] is None and roots["entries"][0]["path"] == str(client.clips.resolve())
    top = client.get("/api/fs", params={"path": str(client.clips)}).json()
    assert [e["name"] for e in top["entries"]] == ["Match 1"]  # txt filtered out
    sub = client.get("/api/fs", params={"path": str(client.clips / "Match 1")}).json()
    assert sub["entries"][0] == {"name": "ace clip.mkv", "is_dir": False, "size_bytes": 3,
                                 "path": str(client.clips / "Match 1" / "ace clip.mkv")}
    assert sub["parent"] == str(client.clips.resolve())
    assert client.get("/api/fs", params={"path": "/"}).status_code == 403


def test_upload_rejects_bad_type_and_empty(client):
    pid = _project(client)
    assert client.post(f"/api/projects/{pid}/media/upload", params={"filename": "a.txt"},
                       content=b"x").status_code == 400
    assert client.post(f"/api/projects/{pid}/media/upload", params={"filename": "a.mkv"},
                       content=b"").status_code == 400


def test_job_cancel_and_retry_rules(client):
    from studio.db.models import JobType
    from studio.db.session import session_scope
    from studio.worker import queue
    from studio.worker.runner import run_once

    with session_scope() as s:
        j = queue.enqueue(s, JobType.ingest, {"asset_id": "missing"})
    assert client.post(f"/api/jobs/{j.id}/retry").status_code == 409
    assert run_once("w") is False
    r = client.post(f"/api/jobs/{j.id}/retry").json()
    assert r["status"] == "queued" and r["error"] is None
    assert client.post(f"/api/jobs/{j.id}/cancel").json()["status"] == "cancelled"
    assert run_once("w") is None  # cancelled jobs are not picked up


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_local_reference_flow(client, fixture_path):
    from studio.worker.runner import run_once

    src = client.clips / "VALORANT 2026 ace.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = _project(client)
    r = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)})
    assert r.status_code == 201, r.text
    m = r.json()
    assert m["status"] == "pending" and m["job"]["status"] == "queued"
    assert run_once("w") is True

    m = client.get(f"/api/media/{m['id']}", params={"probe": True}).json()
    assert m["status"] == "ready" and m["source_mode"] == "reference"
    assert (m["width"], m["height"], m["cfr_fps"]) == (1280, 720, 30)
    assert [a["label"] for a in m["audio_streams"]] == ["game", "voice_chat"]
    assert m["probe"]["video"]["is_vfr"] is False

    # proxy supports Range requests (scrubbing)
    full = client.get(m["proxy_url"])
    assert full.status_code == 200 and full.headers["content-type"] == "video/mp4"
    part = client.get(m["proxy_url"], headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    assert client.get(m["contact_sheet_url"]).content[:2] == b"\xff\xd8"

    # relabel an audio track; invalid labels rejected
    sid = m["audio_streams"][1]["id"]
    ok = client.patch(f"/api/media/{m['id']}/audio/{sid}", json={"label": "player:friend1"})
    assert ok.json()["audio_streams"][1]["label"] == "player:friend1"
    bad = client.patch(f"/api/media/{m['id']}/audio/{sid}", json={"label": "Discord!"})
    assert bad.status_code == 422

    # extract job
    j = client.post(f"/api/media/{m['id']}/extract", json={"in_ms": 1000, "out_ms": 2000}).json()
    assert run_once("w") is True
    j = client.get(f"/api/jobs/{j['id']}").json()
    assert j["status"] == "succeeded" and j["result"]["start_ms"] == 0
    assert [x["id"] for x in client.get("/api/jobs", params={"project_id": pid}).json()][0] \
        == j["id"]

    # source removed -> status 'missing' on read
    src.unlink()
    assert client.get(f"/api/media/{m['id']}").json()["source_status"] == "missing"


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_streamed_upload_flow(client, fixture_path):
    from studio.worker.runner import run_once

    pid = _project(client)
    data = fixture_path("cfr_1080p60_2a.mp4").read_bytes()

    def chunks():
        for i in range(0, len(data), 64 * 1024):
            yield data[i:i + 64 * 1024]

    r = client.post(f"/api/projects/{pid}/media/upload", params={"filename": "my clip.mp4"},
                    content=chunks(), headers={"content-type": "application/octet-stream"})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    assert r.json()["source_mode"] == "copy" and r.json()["original_filename"] == "my clip.mp4"
    assert run_once("w") is True
    m = client.get(f"/api/media/{mid}").json()
    assert m["status"] == "ready" and (m["width"], m["cfr_fps"]) == (1920, 60)
    assert len(client.get(f"/api/projects/{pid}/media").json()) == 1
