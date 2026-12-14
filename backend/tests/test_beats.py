"""Music analysis (phase C): tempo + first beat on synthetic drum loops, library integration,
and the beat grid handed to the renderer."""

import wave

import numpy as np
import pytest

from studio.beats import SR, analyse_samples
from tests.music_synth import track


@pytest.mark.parametrize(("bpm", "offset"), [(128, 200), (90, 0), (100, 410), (174, 120),
                                              (120, 50), (75, 600)])
def test_tempo_and_first_beat(bpm, offset):
    a = analyse_samples(track(bpm, offset))
    # half/double tempo is the classic ambiguity; every beat is still on the grid
    assert any(abs(a.bpm - k * bpm) < 0.5 for k in (0.5, 1, 2)), a
    period = 60000 / max(a.bpm, bpm)
    err = (a.beat_offset_ms - offset) % period
    assert min(err, period - err) <= 10, a
    assert a.sure


def test_noise_has_no_sure_beat():
    rng = np.random.default_rng(1)
    a = analyse_samples(0.2 * rng.standard_normal(SR * 20))
    assert not a.sure


def test_energy_follows_tempo_and_hits():
    slow = analyse_samples(track(75, 0) * 0.3)
    fast = analyse_samples(track(174, 0))
    assert slow.energy < fast.energy and slow.mood == "calm" and fast.mood == "hype"


def _wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())


@pytest.fixture
def client(storage, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings

    get_settings.cache_clear()
    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        c.clips = clips
        yield c


@pytest.mark.ffmpeg
def test_music_is_analysed_on_import_and_on_request(client):
    p = client.clips / "loop.wav"
    _wav(p, track(128, 200, secs=20))
    it = client.post("/api/library/local", json={"path": str(p), "licence": "own work",
                                                 "kind": "music"}).json()
    assert abs(it["bpm"] - 128) < 0.5 and it["beats_sure"], it
    assert abs(it["beat_offset_ms"] - 200) <= 15
    again = client.post(f"/api/library/{it['id']}/analyse")
    assert again.status_code == 200 and again.json()["bpm"] == it["bpm"]
    png = client.clips / "x.png"
    _wav(png.with_suffix(".wav"), track(90, 0, secs=2))
    sfx = client.post("/api/library/local", json={"path": str(png.with_suffix(".wav")),
                                                  "licence": "own work", "kind": "sfx"}).json()
    assert sfx["bpm"] is None
    assert client.post(f"/api/library/{sfx['id']}/analyse").status_code == 422


def test_beat_grid_for_the_renderer():
    from studio.render.pipeline import beat_grid
    from studio.schema.project import Composition
    from studio.timeline import build_edit_list

    c = Composition.model_validate({
        "project": {"id": "p"}, "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 10000},
        "audio": {"music": {"asset_id": "m", "source_offset_ms": 300, "bpm": 120,
                            "beat_offset_ms": 100}}})
    assert beat_grid(c, build_edit_list(c)) == {"periodMs": 500.0, "phaseMs": 300.0}
    c.audio.music.bpm = None
    assert beat_grid(c, build_edit_list(c)) is None  # not analysed
