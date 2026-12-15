"""D-068: a variant applied to the Short, Python ↔ TS (variant.cases.json), and round trips of
every variant-owned field through promote."""

import json
import os
from pathlib import Path

from studio.schema import Composition

CASES = Path(__file__).resolve().parents[2] / "packages/composition/src/variant.cases.json"

DUCK = {"enabled": False, "music_gain_normal": 0.8, "music_gain_ducked": 0.3}


def doc() -> dict:
    return Composition.model_validate({
        "project": {"id": "p"},
        "sources": [{"id": "s", "path": "a.mkv"},
                    {"id": "t", "path": "b.mkv", "role": "teammate_pov"}],
        "clip": {"source_id": "s", "in_ms": 1000, "out_ms": 11000},
        "title_bar": {"text": "main title"},
        "audio": {"music": {"asset_id": "short_track", "start_ms": 500, "source_offset_ms": 300,
                            "licence_note": "CC0 · someone", "drops": [
                                {"start_ms": 4000, "end_ms": 4500}]}},
        "overlays": [
            {"type": "zoom_punch", "id": "z", "start_ms": 0, "end_ms": 300},
            {"type": "meme", "id": "m1", "asset_id": "lol", "start_ms": 1000, "end_ms": 2000},
            {"type": "chat_card", "id": "k", "start_ms": 2000, "end_ms": 4000,
             "sender_username": "Jett", "message": "nice"},
            {"type": "meme", "id": "m2", "asset_id": "wow", "start_ms": 5000, "end_ms": 6000}],
        "hooks": {"freeze_frames": [{"id": "f", "at_ms": 5000}]},
        "variants": [
            {"id": "v_hooks", "name": "Hooks only", "hooks": {}},
            {"id": "v_untitled", "name": "No title", "hooks": {}, "title_text": ""},
            {"id": "v_full", "name": "Everything", "hooks": {"replays": [
                {"id": "r", "from_ms": 2000, "to_ms": 3000}]}, "title_text": "CLUTCH",
             "layout": {"type": "dual_pov", "dual": {"second_source_id": "t",
                                                     "arrangement": "pip"}},
             "music_mode": "set", "music": {"asset_id": "hype", "start_ms": 0,
                                            "source_offset_ms": 1250, "fade_in_ms": 0,
                                            "licence_note": "CC-BY · x",
                                            "drops": [{"start_ms": 7000, "end_ms": 7600}]},
             "memes": [{"type": "meme", "id": "vm", "asset_id": "bruh", "start_ms": 3000,
                        "end_ms": 3500, "x": 0.3, "scale": 0.4, "enter": "bounce",
                        "motion": "shake"}],
             "ducking": DUCK},
            {"id": "v_off", "name": "Bare", "hooks": {}, "music_mode": "off", "memes": []},
            {"id": "v_levels", "name": "Louder", "hooks": {}, "ducking": DUCK},
        ]}).model_dump(mode="json")


def compute() -> list[dict]:
    c = Composition.model_validate(doc())
    out = [{"name": v.id, "doc": doc(), "variant_id": v.id,
            "expect": c.with_variant(v.id).model_dump(mode="json")} for v in c.variants]
    nomemes = doc()
    nomemes["overlays"] = [o for o in nomemes["overlays"] if o["type"] != "meme"]
    cn = Composition.model_validate(nomemes)
    out.append({"name": "memes_when_the_short_has_none", "doc": nomemes, "variant_id": "v_full",
                "expect": cn.with_variant("v_full").model_dump(mode="json")})
    return out


def test_cases_file_matches():
    got = compute()
    if os.environ.get("STUDIO_UPDATE_GOLDENS"):
        CASES.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(CASES.read_text()) == got, "run with STUDIO_UPDATE_GOLDENS=1 and review"


def test_ducking_overrides_only_when_set():
    c = Composition.model_validate(doc())
    assert c.with_variant("v_hooks").audio == c.audio
    lv = c.with_variant("v_levels")
    assert lv.audio.ducking.music_gain_normal == 0.8 and lv.audio.music == c.audio.music
    assert c.variants[4].changes() == ["music levels"]
    off = c.with_variant("v_off")
    assert off.audio.music is None and off.audio.ducking == c.audio.ducking


def test_promote_round_trips_every_variant_field():
    c = Composition.model_validate(doc())
    p = c.promote("v_full")
    assert p.audio.ducking.music_gain_normal == 0.8 and p.audio.music.licence_note == "CC-BY · x"
    prev = next(v for v in p.variants if v.name == "Previous main")
    assert prev.ducking == c.audio.ducking and prev.music == c.audio.music
    back = p.promote(prev.id)
    for k in ("hooks", "layout", "audio", "title_bar"):
        assert getattr(back, k) == getattr(c, k), k
    # every overlay comes back; the renderer draws one layer per type, so the order that matters
    # (within each type) is kept exactly. Memes interleaved with other overlays in the list come
    # back grouped where the first one was.
    by_type = (lambda os: {t: [o for o in os if o.type == t] for t in {o.type for o in os}})  # noqa: E731
    assert by_type(back.overlays) == by_type(c.overlays)
    assert [o.id for o in back.overlays] == ["z", "m1", "m2", "k"]
    again = next(v for v in back.variants if v.name == "Previous main")
    # the promoted variant comes back with the same POV, music (licence too), memes and levels
    full = c.variants[2]
    assert (again.layout, again.music, again.memes, again.ducking) == (
        full.layout, full.music, full.memes, full.ducking)
    # the other variants keep their ids and contents
    assert [v.model_dump() for v in back.variants if v.name != "Previous main"] == [
        v.model_dump() for v in c.variants if v.id != "v_full"]


# ---------- the real thing: preview payload + rendered audio, measured with ffmpeg ----------

import re  # noqa: E402
import shutil  # noqa: E402

import pytest  # noqa: E402


def _band_rms(path, start_s, dur_s, hz):
    from studio.media.ffmpeg import run_ffmpeg

    af = (f"bandpass=f={hz}:width_type=q:w=20,bandpass=f={hz}:width_type=q:w=20,"
          "astats=measure_overall=RMS_level:measure_perchannel=none")
    err = run_ffmpeg(["-ss", str(start_s), "-t", str(dur_s), "-i", path, "-af", af,
                      "-f", "null", "-"], loglevel="info")
    return float(re.findall(r"RMS level dB: (-?[\d.]+|-inf)", err)[-1].replace("-inf", "-200"))


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
def test_variant_music_renders_as_set_and_never_leaks(storage, tmp_path, monkeypatch,
                                                     fixture_path):
    """A variant's own track starts at its source offset, its drop is silent, its level is its
    own; the Short and the other variant render without it."""
    from fastapi.testclient import TestClient

    if not (Path(__file__).resolve().parents[2] / "packages/composition/node_modules").exists():
        pytest.skip("pnpm install not run")
    from studio.media.ffmpeg import run_ffmpeg

    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings

    get_settings.cache_clear()
    from studio.api.main import create_app
    from studio.worker.runner import run_once

    # music file: 2 s at 3000 Hz, then 1500 Hz. Played from 2 s in, only 1500 Hz is heard.
    music = clips / "music.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=3000:sample_rate=48000:duration=2",
                "-f", "lavfi", "-i", "sine=frequency=1500:sample_rate=48000:duration=6",
                "-filter_complex", "[0][1]concat=n=2:v=0:a=1", "-ac", "2", music])
    meme = clips / "meme.png"
    run_ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", meme])
    with TestClient(create_app()) as client:
        src = clips / "a.mkv"
        shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
        pid = client.post("/api/projects", json={"title": "v"}).json()["id"]
        m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
        mu = client.post(f"/api/projects/{pid}/media/local",
                         json={"path": str(music), "kind": "music"}).json()
        lib = client.post("/api/library/local", json={
            "path": str(meme), "kind": "meme_image", "name": "red", "licence": "CC0"})
        assert lib.status_code in (200, 201), lib.text
        meme_id = lib.json()["id"]
        while run_once("w") is not None:
            pass
        c = client.post(f"/api/projects/{pid}/composition/init",
                        json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
        own = {"asset_id": mu["id"], "start_ms": 0, "source_offset_ms": 2000, "fade_in_ms": 0,
               "fade_out_ms": 0, "licence_note": "CC0 · test tone",
               "drops": [{"start_ms": 1000, "end_ms": 1600}]}
        lv = {"enabled": True, "duck_under": [], "music_gain_normal": 0.9}  # no sidechain
        c["variants"] = [
            {"id": "loud", "name": "Loud", "hooks": {}, "music_mode": "set", "music": own,
             "ducking": lv, "memes": [{"type": "meme", "id": "vm", "asset_id": meme_id,
                                       "start_ms": 500, "end_ms": 1500}]},
            {"id": "quiet", "name": "Quiet", "hooks": {}, "music_mode": "set", "music": own,
             "ducking": {**lv, "music_gain_normal": 0.3}},
            {"id": "plain", "name": "Plain", "hooks": {}}]
        assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200

        # the preview of a variant carries its music, its level and assets only it uses
        pv = client.get(f"/api/projects/{pid}/preview?variant_id=loud").json()
        mus = next(a for a in pv["preview"]["audio"] if a["id"] == "music")
        assert mus["volume"] == 0.9 and meme_id in pv["assets"]
        main = client.get(f"/api/projects/{pid}/preview").json()
        assert not any(a["id"] == "music" for a in main["preview"]["audio"])
        assert meme_id not in main["assets"]
        assert client.get(f"/api/projects/{pid}/preview?variant_id=x").status_code == 404

        outs = {}
        for vid in ("loud", "quiet", "plain", None):
            r = client.post(f"/api/projects/{pid}/renders",
                            json={"variant_id": vid} if vid else {}).json()
            while run_once("w") is not None:
                pass
            done = client.get(f"/api/renders/{r['id']}").json()
            assert done["status"] == "succeeded", done["report"]
            from studio.db.models import Render
            from studio.db.session import session_scope

            with session_scope() as s:
                outs[vid] = str(get_settings().storage_dir / s.get(Render, r["id"]).output_path)

    loud = outs["loud"]
    on = _band_rms(loud, 0.2, 0.6, 1500)
    assert on > -40  # the track, from 2 s into the file
    assert _band_rms(loud, 0.2, 0.6, 3000) < on - 30  # not from its start
    assert _band_rms(loud, 1.15, 0.35, 1500) < on - 25  # the drop is silent (AAC floor)
    assert _band_rms(loud, 1.9, 0.6, 1500) > on - 3  # and the music comes back
    # its own level: 0.9 vs 0.3 is ~9.5 dB, measured against the game tone in the same file
    rel = {v: _band_rms(outs[v], 0.2, 0.6, 1500) - _band_rms(outs[v], 0.2, 0.6, 440)
           for v in ("loud", "quiet")}
    assert abs((rel["loud"] - rel["quiet"]) - 9.54) < 2.0, rel
    for v in ("plain", None):  # nothing leaks into the Short or another variant
        assert _band_rms(outs[v], 0.2, 2.5, 1500) < on - 30, v
