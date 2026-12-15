"""F7: variants with their own POV, music and memes; promoting one to the main edit."""

import pytest

from studio.schema import Composition
from studio.variants import from_evidence
from tests.test_audio_suggest import music
from tests.test_memes import asset
from tests.test_variants_evidence import CLUTCH, FAIL, _make, ids

TWO = [{"id": "s", "path": "x.mkv"}, {"id": "t", "path": "y.mkv", "role": "teammate_pov"}]
SHORT_MUSIC = {"asset_id": "old", "start_ms": 0}
SHORT_MEME = {"type": "meme", "id": "m1", "asset_id": "lol", "start_ms": 1000, "end_ms": 2000}


def _comp(variants=(), **extra):
    return Composition.model_validate({
        "project": {"id": "p"}, "sources": TWO,
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 10000},
        "title_bar": {"text": "main title"},
        "audio": {"music": SHORT_MUSIC},
        "overlays": [SHORT_MEME, {"type": "zoom_punch", "id": "z", "start_ms": 0, "end_ms": 300}],
        "hooks": {"freeze_frames": [{"id": "f", "at_ms": 5000}]},
        "variants": list(variants), **extra})


FULL = {"id": "v_full", "name": "Teammate", "hooks": {"loop_ending": {"enabled": True}},
        "title_text": "", "layout": {"pov_cuts": [{"id": "c", "at_ms": 0, "source_id": "t"}]},
        "music_mode": "set", "music": {"asset_id": "new", "start_ms": 0},
        "memes": [{"type": "meme", "id": "vm", "asset_id": "wow", "start_ms": 3000,
                   "end_ms": 4000}]}


def test_with_variant_swaps_pov_music_and_memes_only():
    c = _comp([FULL, {"id": "v_hooks", "name": "Hooks only", "hooks": {}}])
    r = c.with_variant("v_full")
    assert [(x.at_ms, x.source_id) for x in r.layout.pov_cuts] == [(0, "t")]
    assert r.audio.music.asset_id == "new" and r.title_bar.text is None
    assert [o.id for o in r.overlays] == ["vm", "z"]  # memes replaced in place, the zoom stays
    assert c.variants[0].changes() == ["POV", "music", "1 meme(s)"]
    h = c.with_variant("v_hooks")  # pre-F7 variants: only hooks / title
    assert h.layout == c.layout and h.audio == c.audio and h.overlays == c.overlays
    off = _comp([{**FULL, "music_mode": "off", "music": None, "memes": [], "layout": None}])
    r = off.with_variant("v_full")
    assert r.audio.music is None and [o.id for o in r.overlays] == ["z"]
    assert off.variants[0].changes() == ["no music", "no memes"]


def test_variant_extras_are_validated_as_rendered():
    with pytest.raises(ValueError, match="music_mode 'set' goes with music"):
        _comp([{**FULL, "music": None}])
    with pytest.raises(ValueError, match="variant 'Teammate'.*unknown source"):
        _comp([{**FULL, "layout": {"pov_cuts": [{"id": "c", "at_ms": 0, "source_id": "x"}]}}])
    with pytest.raises(ValueError, match="variant 'Teammate'.*duplicate overlay ids"):
        _comp([{**FULL, "memes": [{**FULL["memes"][0], "id": "z"}]}])
    with pytest.raises(ValueError, match="dual_pov: choose the second POV"):
        _comp([{**FULL, "layout": {"type": "dual_pov"}}])


def test_promote_is_reversible():
    c = _comp([FULL])
    p = c.promote("v_full")
    assert p.audio.music.asset_id == "new" and p.layout.pov_cuts[0].source_id == "t"
    assert p.title_bar.text is None and [o.id for o in p.overlays] == ["vm", "z"]
    assert p.hooks == c.variants[0].hooks
    prev = p.variants[0]
    assert (prev.id, prev.name, prev.title_text) == ("v_prev", "Previous main", "main title")
    back = p.promote("v_prev")
    # the main edit is exactly what it was; the promoted variant is now "Previous main"
    for k in ("hooks", "layout", "audio", "overlays", "title_bar"):
        assert getattr(back, k) == getattr(c, k), k
    assert [v.name for v in back.variants] == ["Previous main"]
    assert back.variants[0].music.asset_id == "new"
    assert [v.id for v in c.promote("v_full", keep_previous=False).variants] == []
    with pytest.raises(ValueError, match="no variant"):
        c.promote("nope")


def test_promote_keeps_at_most_six():
    vs = [{"id": f"v{i}", "name": f"V{i}", "hooks": {}} for i in range(6)]
    p = _comp(vs).promote("v3")
    assert len(p.variants) == 6 and p.variants[0].name == "Previous main"
    assert "v3" not in [v.id for v in p.variants]


# ---------- suggestions ----------


def test_approaches_get_music_and_memes_that_fit():
    comp, c, ctx = _make(*FAIL, clip=(0, 7000))
    lib = [music("chill", mood="calm"), music("pump", mood="hype"),
           music("nolic", mood="calm", licence="unknown")]
    memes = [asset("bruh", tags=["fail", "facepalm"])]
    vs, why, _ = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True,
                               music_lib=lib, meme_lib=memes)
    com = next(v for v in vs if v.id == "v_comedy")
    assert com.music_mode == "set" and com.music.asset_id == "chill"  # comedic → calm/medium
    assert com.music.licence_note == "CC0"
    assert [m.asset_id for m in com.memes] == ["bruh"] and com.memes[0].id == "vm_comedy1"
    assert any(r.startswith("music: chill") for r in why["v_comedy"]["reasons"])
    assert any(r.startswith("meme: bruh") for r in why["v_comedy"]["reasons"])
    assert why["v_comedy"]["changes"] == ["music", "1 meme(s)"]
    # without libraries: hooks only, as before
    vs, why, _ = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True)
    assert all(not v.changes() for v in vs if v.id != "v_minimal")


def test_cinematic_music_lands_a_beat_on_the_payoff_and_minimal_strips_extras():
    comp, c, ctx = _make(*CLUTCH)
    doc = comp.model_dump(mode="json")
    doc["audio"]["music"] = SHORT_MUSIC
    doc["overlays"] = [SHORT_MEME]
    comp = Composition.model_validate(doc)
    vs, why, _ = from_evidence(comp, c, ctx, comms_scanned=False, transcript=False,
                               music_lib=[music("old"), music("pump", bpm=100, offset=0)])
    cin = next(v for v in vs if v.id == "v_cinematic")
    assert cin.music.asset_id == "pump" and cin.memes == []  # never the Short's own track
    assert any("a beat lands on the payoff" in r for r in why["v_cinematic"]["reasons"])
    from studio.timeline import build_edit_list_from_hooks

    el = build_edit_list_from_hooks(cin.hooks, comp.clip.duration_ms)
    pay = el.map(ctx.payoff_ms - comp.clip.in_ms)
    assert (pay - el.map(0) + cin.music.source_offset_ms) % 600 == 0  # 100 bpm = 600 ms
    mini = next(v for v in vs if v.id == "v_minimal")
    assert (mini.music_mode, mini.music, mini.memes) == ("off", None, [])


def _rec(layout, **kw):
    return {"layout": layout, "source_id": "t", "arrangement": "pip", "swap": False,
            "reasons": ["Bravo's HUD shows the kill"], "povs": [
                {"source_id": "t", "label": "Bravo", "evidence": {"personal": [
                    {"main_ms": 14000, "evidence_ids": ["o9"], "text": "kill"}]}}], **kw}


def test_a_pov_variant_follows_the_recommendation():
    comp, c, ctx = _make(*CLUTCH)
    doc = comp.model_dump(mode="json")
    doc["sources"] = TWO
    comp = Composition.model_validate(doc)
    kw = {"comms_scanned": False, "transcript": False}
    vs, why, _ = from_evidence(comp, c, ctx, pov_rec=_rec("dual"), **kw)
    assert ids(vs)[:2] == ["v_story", "v_pov"]
    pv = vs[1]
    assert pv.name == "Both POVs" and pv.layout.type == "dual_pov"
    assert pv.layout.dual.second_source_id == "t" and pv.layout.dual.arrangement == "pip"
    assert pv.hooks == vs[0].hooks and why["v_pov"]["evidence_ids"] == ["o9"]
    assert why["v_pov"]["changes"] == ["POV"]
    vs, _, _ = from_evidence(comp, c, ctx, pov_rec=_rec("teammate"), **kw)
    assert vs[1].name == "Bravo POV" and vs[1].layout.pov_cuts[0].at_ms == 0
    cuts = [{"at_ms": 12000, "source_id": "t", "reason": "Bravo sees the clutch"},
            {"at_ms": 16000, "source_id": "s", "reason": "back to you"}]
    vs, why, _ = from_evidence(comp, c, ctx, pov_rec=_rec("main", cuts=cuts), **kw)
    assert vs[1].name == "POV switches" and len(vs[1].layout.pov_cuts) == 2
    assert why["v_pov"]["reasons"][:2] == ["POV: Bravo sees the clutch", "POV: back to you"]
    # nothing to switch to: no POV variant, and a note why
    vs, _, notes = from_evidence(comp, c, ctx, pov_rec=_rec("main"), **kw)
    assert "v_pov" not in ids(vs) and any(n.startswith("no POV variant") for n in notes)
    # an invalid suggestion (piece too short) is left out, not saved
    bad = [{"at_ms": 19000, "source_id": "t", "reason": "x"}]
    vs, _, notes = from_evidence(comp, c, ctx, pov_rec=_rec("main", cuts=bad), **kw)
    assert "v_pov" not in ids(vs) and any("POV variant left out" in n for n in notes)


# ---------- API ----------


@pytest.mark.ffmpeg
def test_promote_api_snapshots_first(storage, tmp_path, monkeypatch, fixture_path):
    import shutil

    from fastapi.testclient import TestClient

    clips = tmp_path / "clips"
    clips.mkdir()
    monkeypatch.setenv("STUDIO_SOURCE_ROOTS", str(clips))
    from studio.config import get_settings

    get_settings.cache_clear()
    from studio.api.main import create_app
    from studio.worker.runner import run_once

    with TestClient(create_app()) as client:
        src = clips / "a.mkv"
        shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
        pid = client.post("/api/projects", json={"title": "v"}).json()["id"]
        m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
        while run_once("w") is not None:
            pass
        c = client.post(f"/api/projects/{pid}/composition/init",
                        json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000}).json()
        c["variants"] = [{"id": "v1", "name": "No music", "hooks": {"freeze_frames": [
            {"id": "f", "at_ms": 1000}]}, "music_mode": "off", "memes": []}]
        assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
        bad = {**c, "variants": [{**c["variants"][0], "music_mode": "set",
                                  "music": {"asset_id": "nope"}}]}
        r = client.put(f"/api/projects/{pid}/composition", json=bad)
        assert r.status_code == 422  # a variant's music must exist too
        assert client.post(f"/api/projects/{pid}/variants/x/promote").status_code == 404
        # D-068: suggestions / analysis for a variant are made on that variant
        for path in ("memes/recommend", "audio/recommend"):
            assert client.post(f"/api/projects/{pid}/{path}?variant_id=v1").status_code == 200
            assert client.post(f"/api/projects/{pid}/{path}?variant_id=x").status_code == 404
        r = client.post(f"/api/projects/{pid}/music/analyse?variant_id=v1")
        assert r.status_code == 404 and "no music" in r.text  # the variant has music off
        r = client.post(f"/api/projects/{pid}/variants/v1/promote",
                        json={"base_hash": "stale"})
        assert r.status_code == 409
        r = client.post(f"/api/projects/{pid}/variants/v1/promote")
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["promoted"] == "No music" and out["changes"] == ["hooks", "no music",
                                                                     "no memes"]
        assert out["previous_variant_id"] == "v_prev"
        got = client.get(f"/api/projects/{pid}/composition").json()
        assert got["hooks"]["freeze_frames"][0]["at_ms"] == 1000
        assert [v["name"] for v in got["variants"]] == ["Previous main"]
        vers = client.get(f"/api/projects/{pid}/versions").json()
        assert vers[0]["label"] == "before promoting variant “No music”"
        assert client.get(f"/api/versions/{vers[0]['id']}").json()[
            "variants"][0]["id"] == "v1"
