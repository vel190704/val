"""M1 through the API: add clip -> init composition -> transcribe -> apply draft captions ->
TTS narration -> save -> render -> download. Uses offline espeak + whisper tiny.en."""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

COMP_DIR = Path(__file__).resolve().parents[2] / "packages" / "composition"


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

    while (r := run_once("w")) is not None:
        pass
    return r


def _job(c, jid):
    return c.get(f"/api/jobs/{jid}").json()


def test_composition_validation_errors(client):
    pid = client.post("/api/projects", json={"title": "t"}).json()["id"]
    assert client.get(f"/api/projects/{pid}/composition").status_code == 404
    bad = client.put(f"/api/projects/{pid}/composition", json={"project": {"id": pid}})
    assert bad.status_code == 422 and isinstance(bad.json()["detail"], list)
    assert client.post(f"/api/projects/{pid}/renders").status_code == 409
    assert client.post(f"/api/projects/{pid}/tts", json={"text": ""}).status_code == 422
    assert len(client.get("/api/tts/voices", params={"provider": "espeak"}).json()) >= 1


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.whisper
@pytest.mark.remotion
@pytest.mark.skipif(not (COMP_DIR / "node_modules").exists(), reason="pnpm install not run")
def test_m1_flow_through_api(client, fixture_path):
    src = client.clips / "comms clip.mkv"
    shutil.copyfile(fixture_path("speech_720p30_3a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "bro what"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    _run_all()
    m = client.get(f"/api/media/{m['id']}").json()
    assert m["status"] == "ready"
    assert [a["label"] for a in m["audio_streams"]] == ["game", "my_mic", "voice_chat"]
    # per-track preview audio exists
    assert client.get(f"/api/media/{m['id']}/audio/3").status_code == 200

    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 500, "out_ms": 10500}).json()
    assert c["clip"] == {"source_id": "src_main", "in_ms": 500, "out_ms": 10500}
    assert c["captions"]["transcript_track_ids"] == ["a_3"]
    assert [t["gain_db"] for t in c["audio"]["tracks"]] == [-6.0, 0.0, 0.0]
    prev = client.get(f"/api/projects/{pid}/preview").json()["preview"]
    assert prev["sourceWidth"] == 1280 and len(prev["audio"]) == 3

    # transcribe -> draft (composition untouched until applied)
    j = client.post(f"/api/projects/{pid}/transcribe",
                    json={"model": "tiny.en", "language": "en"}).json()
    _run_all()
    j = _job(client, j["id"])
    assert j["status"] == "succeeded", j["error"]
    segs = j["result"]["segments"]
    assert len(segs) >= 3 and segs[0]["start_ms"] < 1500  # first line at 0.8 s - 0.5 s in
    assert client.get(f"/api/projects/{pid}/composition").json()["captions"]["segments"] == []

    # TTS narration (offline espeak) -> new asset + estimated word timings
    t = client.post(f"/api/projects/{pid}/tts", json={
        "text": "Wait for it", "provider": "espeak", "voice": "en-us"}).json()
    _run_all()
    t = _job(client, t["id"])
    assert t["status"] == "succeeded", t["error"]
    narr = t["result"]
    assert narr["duration_ms"] > 300 and narr["word_timing"] == "estimated"
    narr_media = client.get(f"/api/media/{narr['asset_id']}").json()
    assert narr_media["kind"] == "narration" and narr_media["meta"]["voice"] == "en-us"
    assert client.get(f"/api/media/{narr['asset_id']}/file").status_code == 200

    # creator applies drafts + picks a preset, saves
    c["captions"]["segments"] = segs
    c["captions"]["style_preset"] = "purple_outline_bold"
    c["audio"]["tracks"].append({"id": "a_narr", "kind": "narration",
                                 "asset_id": narr["asset_id"], "start_ms": 9000,
                                 "label": None, "gain_db": 0})
    c["narration"] = {"text": narr["text"], "provider": "espeak", "voice": "en-us",
                      "rate": "+0%", "track_id": "a_narr", "duration_ms": narr["duration_ms"]}
    saved = client.put(f"/api/projects/{pid}/composition", json=c)
    assert saved.status_code == 200, saved.text

    r = client.post(f"/api/projects/{pid}/renders").json()
    _run_all()
    r = client.get(f"/api/renders/{r['id']}").json()
    assert r["status"] == "succeeded", r["report"]
    assert r["report"]["validation"]["width"] == 1080
    f = client.get(r["output_url"])
    assert f.status_code == 200 and f.content[4:8] == b"ftyp"


@pytest.mark.ffmpeg
def test_single_unlabelled_track_is_audible_by_default(client, fixture_path):
    """A plain MP4 with one unnamed audio track is the whole game sound: don't start it muted.
    Unnamed tracks of a multi-track file still start muted until the creator labels them."""
    import subprocess

    def strip(out, audio):  # copy the fixture without track names (so nothing is pre-labelled)
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(fixture_path("cfr_720p30_2a.mkv")),
                        "-map", "0:v", *audio, "-c", "copy", "-map_metadata", "-1",
                        "-metadata:s:a", "title=", str(out)], check=True)

    one, two = client.clips / "phone clip.mp4", client.clips / "unnamed tracks.mkv"
    strip(one, ["-map", "0:a:0"])
    strip(two, ["-map", "0:a"])
    pid = client.post("/api/projects", json={"title": "tracks"}).json()["id"]
    got = {}
    for name, f in (("one", one), ("two", two)):
        m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(f)}).json()
        _run_all()
        streams = client.get(f"/api/media/{m['id']}").json()["audio_streams"]
        assert all(s["label"] is None for s in streams), streams
        c = client.post(f"/api/projects/{pid}/composition/init",
                        json={"media_id": m["id"], "in_ms": 0, "out_ms": 2000}).json()
        got[name] = [t["mute"] for t in c["audio"]["tracks"]]
    assert got == {"one": [False], "two": [True, True]}


@pytest.mark.ffmpeg
def test_labelled_tracks_pick_gain_mute_and_transcription(client, fixture_path):
    """E1: which tracks a new Short uses. OBS track titles become labels: game −6 dB, comms
    audible and preselected for transcription, `music` / `ignore` streams left out of the mix."""
    import subprocess

    f = client.clips / "obs.mkv"
    src = str(fixture_path("speech_720p30_3a.mkv"))
    # 4 tracks: game, my_mic, voice_chat (from the fixture) + a copy titled "music"
    titles = ["game", "my_mic", "voice_chat", "music"]
    meta = [x for i, t in enumerate(titles) for x in (f"-metadata:s:a:{i}", f"title={t}")]
    subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-map", "0:v", "-map", "0:a",
                    "-map", "0:a:0", "-c", "copy", *meta, str(f)], check=True)
    pid = client.post("/api/projects", json={"title": "obs"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(f)}).json()
    _run_all()
    streams = client.get(f"/api/media/{m['id']}").json()["audio_streams"]
    assert [s["label"] for s in streams] == ["game", "my_mic", "voice_chat", "music"]
    c = client.post(f"/api/projects/{pid}/composition/init",
                    json={"media_id": m["id"], "in_ms": 0, "out_ms": 2000}).json()
    tr = {t["label"]: t for t in c["audio"]["tracks"]}
    assert set(tr) == {"game", "my_mic", "voice_chat"}  # music stream isn't mixed as a source
    assert tr["game"]["gain_db"] == -6.0 and not any(t["mute"] for t in tr.values())
    assert c["captions"]["transcript_track_ids"] == [tr["voice_chat"]["id"]]
