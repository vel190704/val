"""F1: HUD text events + scene cuts, with evidence and confidence; cached runs; verdicts."""

import importlib.util
import shutil
from pathlib import Path

import numpy as np
import pytest

from studio.analysis import events, hud_text, scan
from studio.analysis.hud_text import Reading, Region
from studio.ocr import OcrBox

# ---------- parsers: strings as RapidOCR read them from real replay recordings ----------


@pytest.mark.parametrize(("text", "kind", "value"), [
    ("DEFENDERS WON", "round_end", {"winner": "defenders"}),
    ("DEFEND ERSWON", "round_end", {"winner": "defenders"}),
    ("DEIEN TERS WON", "round_end", {"winner": "defenders"}),
    ("ATTACKERS WIN", "round_end", {"winner": "attackers"}),
    ("SPIKE DEFUSED", "spike", {"state": "defused"}),
    ("SPIKEPLANTED", "spike", {"state": "planted"}),
    ("BUYPHASE", "phase", {"phase": "buy"}),
    ("YOUOIAVETHE SPIKE", "spike", {"state": "carrying"}),
    ("ACE", "callout_banner", {"text": "ace"}),
])
def test_banner_phrases_survive_ocr_mistakes(text, kind, value):
    r = hud_text.parse_banner(text, 0.9)
    assert r is not None and r.kind == kind and r.value == value, r


def test_defusing_keeps_the_name_as_read_and_never_identifies_anyone():
    for text in ("atPlayerOne DEFUSING", "PlayerOneDEFUSiNG", "lPlayerOne DEFuSING"):
        r = hud_text.parse_banner(text, 0.9)
        assert r is not None and r.kind == "player_action", text
        assert r.value["action"] == "defusing" and "PlayerOne" in r.value["name_text"]
        assert set(r.value) == {"action", "name_text"}  # raw text only: matching is F2's job
    assert hud_text.parse_banner("PlayerOne PLANTING", 0.9).value["action"] == "planting"


@pytest.mark.parametrize("text", ["RACE", "SING", "PRESS TO BUY", "16.59", "ok", "TEAM"])
def test_other_banner_text_is_not_an_event(text):
    assert hud_text.parse_banner(text, 0.9) is None


def test_killfeed_rows_need_two_names():
    r = hud_text.parse_killfeed_row("Alpha 7 Bravo", 0.9, parts=3)
    assert r is not None and r.value == {"names_text": ["Alpha", "Bravo"]}
    assert hud_text.parse_killfeed_row("Shooting Error", 0.9, parts=1) is None  # one box
    for noise in ("0.00* 0.00", "IE", "120*", "D.20*"):
        assert hud_text.parse_killfeed_row(noise, 0.9, parts=2) is None, noise


@pytest.mark.parametrize(("text", "hp"), [("50 100", 100), ("15 83", 83), ("$83", 83),
                                          ("72", 72), ("50100", None), ("150", None),
                                          ("abc", None)])
def test_health_is_the_last_number(text, hp):
    r = hud_text.parse_health(text, 0.9)
    assert (r.value["hp"] if r else None) == hp


def test_callouts_are_words_not_numbers():
    assert hud_text.parse_callout("C Long", 0.9).value == {"name_text": "C Long"}
    assert hud_text.parse_callout("0:29", 0.9) is None
    assert hud_text.parse_callout("D:28", 0.9) is None


# ---------- readings -> observations ----------


def _r(kind, key, text, conf=0.9, **value):
    return Reading(kind, key, value, text, conf)


def test_repeated_readings_become_one_observation_with_evidence():
    won = [(t, _r("round_end", "round_end:DEFENDERSWON", "DEFENDERS WON", winner="defenders"))
           for t in (7000, 7500, 8000)]
    once = [(12000, _r("phase", "phase:BUYPHASE", "BUYPHASE", 0.8, phase="buy"))]
    obs = events.merge_readings(won + once, step_ms=500)
    assert [(o.kind, o.t_ms, o.end_ms) for o in obs] == [("round_end", 7000, 8500),
                                                         ("phase", 12000, 12500)]
    assert obs[0].confidence == 0.9 and obs[0].evidence["frames"] == 3
    assert obs[1].confidence == pytest.approx(0.48)  # seen once: less sure
    assert all(o.basis == "observed" for o in obs)


def test_a_gap_splits_and_fuzzy_killfeed_readings_merge():
    a = [(t, _r("killfeed_entry", "killfeed:ALPHABRAVO", "Alpha Bravo", names_text=[]))
         for t in (1000, 1500)]
    b = [(2000, _r("killfeed_entry", "killfeed:ALPHABRAV0", "Alpha Brav0", names_text=[]))]
    again = [(9000, _r("killfeed_entry", "killfeed:ALPHABRAVO", "Alpha Bravo", names_text=[]))]
    obs = events.merge_readings(a + b + again, step_ms=500)
    assert [(o.t_ms, o.end_ms) for o in obs] == [(1000, 2500), (9000, 9500)]


def test_health_drop_needs_stable_readings():
    def hp(seq):
        return [(i * 500, _r("health", "health", str(v), hp=v)) for i, v in enumerate(seq)]
    # a single misread "28" between 100s is not a hit
    assert events.health_drops(hp([100, 100, 28, 100, 100])) == []
    d = events.health_drops(hp([100, 100, 100, 72, 72, 28, 28]))
    assert [(o.value["from"], o.value["to"]) for o in d] == [(72, 28)] or \
        [(o.value["from"], o.value["to"]) for o in d] == [(100, 72), (72, 28)]
    assert all(o.basis == "interpreted" for o in d)


def test_scene_cuts_stand_out_from_normal_motion():
    rng = np.random.default_rng(1)
    diffs = rng.uniform(2, 8, 60).astype(np.float32)
    diffs[20], diffs[21], diffs[45] = 120, 90, 70  # 21 is the same cut (within 1.5 s)
    cuts = events.scene_cuts(diffs, step_ms=500)
    assert [c.t_ms for c in cuts] == [10000, 22500]
    assert events.scene_cuts(rng.uniform(2, 8, 60).astype(np.float32), 500) == []


# ---------- event-driven sampling ----------


class CountingEngine:
    """Reads 'DEFENDERS WON' when the crop is bright; counts how often it was asked."""

    def __init__(self):
        self.calls = 0

    def read(self, image):
        self.calls += 1
        if float(np.asarray(image).mean()) > 100:
            return [OcrBox("DEFENDERS WON", 0.95, 0, 0, 10, 10)]
        return []


def test_unchanged_regions_are_not_read_again_but_keep_their_text():
    banner = Region("banner", 0.0, 0.0, 1.0, 1.0, 1000)
    frames = [np.full((40, 40, 3), 200 if 4 <= i < 12 else 20, np.uint8) for i in range(16)]
    eng = CountingEngine()
    res = scan.scan_frames(frames, 500, eng, regions=[banner])
    assert eng.calls == 3  # first frame, banner appears, banner goes
    won = [o for o in res.observations if o.kind == "round_end"]
    assert len(won) == 1 and (won[0].t_ms, won[0].end_ms) == (2000, 6000)
    assert won[0].evidence["frames"] == 8
    assert res.ocr_reads == {"banner": 3}


# ---------- real OCR on a generated recording, through the API ----------

FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
needs_ocr = pytest.mark.skipif(importlib.util.find_spec("rapidocr_onnxruntime") is None
                               or not FONT.exists(), reason="RapidOCR or font missing")


def _make_match(path: Path) -> None:
    from studio.media.ffmpeg import run_ffmpeg

    def text(t, x, y, size, when):
        return (f"drawtext=fontfile={FONT}:text='{t}':fontcolor=white:fontsize={size}:"
                f"x={x}:y={y}:enable='between(t,{when[0]},{when[1]})'")
    vf = ",".join([
        "drawbox=x=0:y=0:w=iw:h=ih:color=0xE0E0E0:t=fill:enable='gte(t,6)'",
        text("DEFENDERS WON", "(w-text_w)/2", "h*0.13", 56, (2, 5)),
        text("Alpha", "w*0.74", "h*0.10", 26, (1, 4)),  # killfeed: name | icon | name
        "drawbox=x=iw*0.84:y=ih*0.10:w=40:h=24:color=white:t=fill:enable='between(t,1,4)'",
        text("Bravo", "w*0.89", "h*0.10", 26, (1, 4)),
        text("A Site", "w*0.03", "h*0.015", 24, (0, 6)),
    ])
    run_ffmpeg(["-f", "lavfi", "-i", "color=0x303030:s=1280x720:r=30:d=8", "-f", "lavfi",
                "-i", "anullsrc=r=48000:cl=stereo:d=8", "-vf", vf, "-shortest", "-c:v", "libx264",
                "-pix_fmt", "yuv420p", "-c:a", "aac", path])


@pytest.mark.ffmpeg
@needs_ocr
def test_analyse_a_recording_through_the_api(storage, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.config import get_settings
    from studio.worker.runner import run_once

    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    get_settings.cache_clear()
    _make_match(clips / "match.mp4")

    def run_all():
        while run_once("w") is not None:
            pass

    with TestClient(create_app()) as c:
        pid = c.post("/api/projects", json={"title": "f1"}).json()["id"]
        m = c.post(f"/api/projects/{pid}/media/local",
                   json={"path": str(clips / "match.mp4")}).json()
        assert c.post(f"/api/media/{m['id']}/analyse", json={}).status_code == 409  # not ingested
        run_all()
        j = c.post(f"/api/media/{m['id']}/analyse", json={}).json()
        run_all()
        job = c.get(f"/api/jobs/{j['id']}").json()
        assert job["status"] == "succeeded", job["error"]
        assert job["result"]["cached"] is False
        out = c.get(f"/api/media/{m['id']}/observations").json()
        obs = out["observations"]
        by = {o["kind"]: o for o in obs}
        won = by["round_end"]
        assert won["value"] == {"winner": "defenders"} and won["basis"] == "observed"
        assert 1500 <= won["t_ms"] <= 2500 and 4500 <= won["end_ms"] <= 6000, won
        assert won["evidence"]["frames"] >= 3 and won["confidence"] > 0.7
        kf = by["killfeed_entry"]
        assert kf["value"]["names_text"] == ["Alpha", "Bravo"] and kf["t_ms"] <= 1500
        assert by["location"]["value"]["name_text"].replace(" ", "") == "ASite"
        cut = by["scene_cut"]
        assert 5500 <= cut["t_ms"] <= 6500
        assert out["run"]["stats"]["ocr_reads"]["banner"] < 16  # not every frame

        # the creator's verdicts
        bad = c.patch(f"/api/observations/{kf['id']}", json={"verdict": "maybe"})
        assert bad.status_code == 422
        assert c.patch(f"/api/observations/{kf['id']}",
                       json={"verdict": "corrected"}).status_code == 422
        fixed = c.patch(f"/api/observations/{kf['id']}",
                        json={"verdict": "corrected",
                              "corrected": {"names_text": ["Alpha", "Bravo2"]}}).json()
        assert fixed["verdict"] == "corrected" and fixed["corrected"]["names_text"][1] == "Bravo2"
        assert c.patch(f"/api/observations/{won['id']}",
                       json={"verdict": "confirmed"}).json()["verdict"] == "confirmed"

        # same recording + settings: reused, verdicts kept
        j2 = c.post(f"/api/media/{m['id']}/analyse", json={}).json()
        run_all()
        assert c.get(f"/api/jobs/{j2['id']}").json()["result"]["cached"] is True
        again = {o["id"]: o for o in c.get(f"/api/media/{m['id']}/observations").json()
                 ["observations"]}
        assert again[won["id"]]["verdict"] == "confirmed"
    shutil.rmtree(clips, ignore_errors=True)


def test_cache_key_changes_with_the_recording_version_and_settings():
    from studio.analysis.store import cache_key
    from studio.db.models import MediaAsset

    a = MediaAsset(id="m1", project_id="p", source_partial_hash="h1", source_size_bytes=10,
                   source_mtime_ns=5)
    k = cache_key(a, "hud_text", 1, {"fps": 2.0})
    assert k == cache_key(a, "hud_text", 1, {"fps": 2.0})
    assert k != cache_key(a, "hud_text", 2, {"fps": 2.0})
    assert k != cache_key(a, "hud_text", 1, {"fps": 1.0})
    a.source_partial_hash = "h2"  # the file changed
    assert k != cache_key(a, "hud_text", 1, {"fps": 2.0})
