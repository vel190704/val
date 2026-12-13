"""M3 through the API: players, roster, teammate POV + sync suggestion, speaker file,
per-speaker transcription, dual-POV preview payload."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(storage, tmp_path, monkeypatch):
    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    monkeypatch.setenv("STUDIO_MODELS_DIR", str(Path(__file__).parents[1] / ".models-cache"))
    from studio.config import get_settings
    get_settings.cache_clear()
    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        c.clips = clips
        yield c


def _run_all():
    from studio.worker.runner import run_once

    while run_once("w") is not None:
        pass


def test_players_crud(client):
    a = client.post("/api/players", json={"username": "JettMain#123", "main_agent_id": "jett"})
    assert a.status_code == 201
    assert client.post("/api/players", json={"username": "JettMain#123"}).status_code == 409
    assert client.post("/api/players", json={"username": "x", "main_agent_id": "Bad!"}
                       ).status_code == 422
    pid = a.json()["id"]
    up = client.patch(f"/api/players/{pid}", json={"is_friend": False}).json()
    assert up["is_friend"] is False and up["username"] == "JettMain#123"
    assert [p["username"] for p in client.get("/api/players").json()] == ["JettMain#123"]
    assert client.delete(f"/api/players/{pid}").status_code == 204
    assert client.get("/api/players").json() == []


def _shifted_copy(src, dst, lead_s):
    """Same recording, started `lead_s` earlier: every event is lead_s later in the file."""
    from studio.media.ffmpeg import run_ffmpeg

    run_ffmpeg(["-i", src, "-filter_complex",
                f"[0:v]tpad=start_duration={lead_s}[v];"
                + ";".join(f"[0:{i}]adelay={int(lead_s * 1000)}:all=1[a{i}]" for i in (1, 2, 3)),
                "-map", "[v]", *sum((["-map", f"[a{i}]"] for i in (1, 2, 3)), []),
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                *sum(([f"-metadata:s:a:{j}", f"title={t}"] for j, t in
                      enumerate(["game", "my_mic", "voice_chat"])), []), dst])


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.whisper
def test_m3_flow(client, fixture_path):
    from studio.media.ffmpeg import run_ffmpeg

    me = client.clips / "my pov.mkv"
    shutil.copyfile(fixture_path("speech_720p30_3a.mkv"), me)
    mate = client.clips / "teammate pov.mkv"
    _shifted_copy(me, mate, 1.5)
    spk = client.clips / "jett.m4a"  # Discord-style per-speaker file, starts 0.7 s before us
    run_ffmpeg(["-i", me, "-map", "0:3", "-af", "adelay=700:all=1", "-c:a", "aac", spk])

    pl = client.post("/api/players", json={"username": "JettMain#123"}).json()
    pid = client.post("/api/projects", json={"title": "duo"}).json()["id"]
    m1 = client.post(f"/api/projects/{pid}/media/local", json={"path": str(me)}).json()
    m2 = client.post(f"/api/projects/{pid}/media/local", json={"path": str(mate)}).json()
    sp = client.post(f"/api/projects/{pid}/media/local",
                     json={"path": str(spk), "kind": "speaker"}).json()
    _run_all()
    assert client.get(f"/api/media/{sp['id']}").json()["status"] == "ready"
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m1["id"], "in_ms": 500, "out_ms": 10500}).json()
    c["sources"].append({"id": "mate", "media_id": m2["id"], "role": "teammate_pov",
                         "sync_offset_ms": 0, "audio_tracks": []})
    c["roster"]["players"] = [{"player_id": pl["id"], "username": pl["username"],
                               "agent_id": "jett", "is_friend": True, "team": "ally"}]
    c["audio"]["tracks"].append({"id": "spk", "kind": "speaker", "asset_id": sp["id"],
                                 "label": f"player:{pl['id']}", "sync_offset_ms": 0})
    c["layout"]["type"] = "dual_pov"
    c["layout"]["dual"]["second_source_id"] = "mate"
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200

    # sync suggestions find the real offsets
    j1 = client.post(f"/api/projects/{pid}/sync-suggest", json={"source_id": "mate"}).json()
    j2 = client.post(f"/api/projects/{pid}/sync-suggest", json={"track_id": "spk"}).json()
    _run_all()
    r1 = client.get(f"/api/jobs/{j1['id']}").json()
    r2 = client.get(f"/api/jobs/{j2['id']}").json()
    assert r1["status"] == "succeeded", r1["error"]
    assert abs(r1["result"]["offset_ms"] - 1500) <= 30, r1["result"]
    assert abs(r2["result"]["offset_ms"] - 700) <= 30, r2["result"]
    c["sources"][1]["sync_offset_ms"] = r1["result"]["offset_ms"]
    c["audio"]["tracks"][-1]["sync_offset_ms"] = r2["result"]["offset_ms"]
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200

    pv = client.get(f"/api/projects/{pid}/preview").json()
    assert pv["preview"]["second"]["offsetMs"] == c["sources"][1]["sync_offset_ms"]
    assert pv["preview"]["second"]["durationMs"] > 0  # A3: black-gap warning in the editor
    spk_audio = next(a for a in pv["preview"]["audio"] if a["id"] == "spk")
    assert spk_audio["source"] is True and spk_audio["seekMs"] == 500 + r2["result"]["offset_ms"]

    # per-speaker transcription: lines from the speaker file are attributed to the player
    j = client.post(f"/api/projects/{pid}/transcribe",
                    json={"model": "tiny.en", "language": "en", "track_ids": ["spk"]}).json()
    _run_all()
    j = client.get(f"/api/jobs/{j['id']}").json()
    assert j["status"] == "succeeded", j["error"]
    segs = j["result"]["segments"]
    assert segs and all(sg["speaker_player_id"] == pl["id"] for sg in segs)
    assert segs[0]["start_ms"] < 1500  # first line at 0.8 s main time -> 0.3 s clip time
