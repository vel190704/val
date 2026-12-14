"""Presets (phase D) + transition switch points."""

import pytest

from studio.presets import PresetError, apply, capture
from studio.schema.project import Composition
from studio.timeline import build_edit_list, switch_times
from tests.test_versions import client, project  # noqa: F401  (fixtures)


def _doc(**kw) -> dict:
    return Composition.model_validate({
        "project": {"id": "p"}, "sources": [{"id": "s", "path": "x.mkv"},
                                            {"id": "t", "path": "y.mkv", "role": "teammate_pov"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 10000},
        "audio": {"tracks": [
            {"id": "g", "source_id": "s", "stream_index": 1, "label": "game", "gain_db": -6},
            {"id": "v", "source_id": "s", "stream_index": 2, "label": "voice_chat"}]},
        **kw}).model_dump(mode="json")


def test_capture_leaves_out_what_belongs_to_one_short():
    d = _doc(layout={"type": "dual_pov", "dual": {
        "second_source_id": "t", "separator_px": 6,
        "labels": {"enabled": True, "main_text": "Me"}}},
        captions={"style_preset": "purple_outline_bold", "segments": [
            {"id": "c", "start_ms": 0, "end_ms": 900, "text": "hi"}]})
    p = capture(d, ["layout", "captions_style", "audio_mix"])
    assert "second_source_id" not in p["layout"]["dual"]
    assert p["layout"]["dual"]["labels"] == {"enabled": True}
    assert p["captions_style"]["style_preset"] == "purple_outline_bold"
    assert "segments" not in p["captions_style"]
    assert p["audio_mix"]["by_label"]["game"] == {"gain_db": -6.0, "mute": False}
    with pytest.raises(PresetError):
        capture(d, ["nope"])


def test_apply_changes_only_the_chosen_parts():
    src = _doc(transition={"style": "whip"}, meme_defaults={"enter": "bounce", "motion": "shake"},
               profanity={"mask_text": True})
    pre = capture(src, ["transition", "memes", "profanity"])
    meme = {"type": "meme", "id": "m", "start_ms": 0, "end_ms": 500, "path": "m.png"}
    tgt = _doc(overlays=[meme])
    out = Composition.model_validate(apply(tgt, pre, ["transition", "memes"]))
    assert out.transition.style == "whip" and out.overlays[0].motion == "shake"
    assert out.overlays[0].enter == "bounce" and not out.profanity.mask_text  # not chosen


def test_two_pov_layout_needs_a_teammate_recording():
    pre = capture(_doc(layout={"type": "dual_pov", "dual": {"second_source_id": "t"}}), ["layout"])
    with pytest.raises(PresetError, match="two POVs"):
        apply(_doc(), pre)
    out = apply(_doc(layout={"type": "dual_pov", "dual": {"second_source_id": "t"}}), pre)
    assert out["layout"]["dual"]["second_source_id"] == "t"


def test_audio_gains_follow_track_labels():
    pre = capture(_doc(), ["audio_mix"])
    tgt = _doc()
    tgt["audio"]["tracks"][0]["gain_db"] = 3
    out = apply(tgt, pre)
    assert out["audio"]["tracks"][0]["gain_db"] == -6


def test_switch_times_match_the_ts_mirror():
    c = Composition.model_validate(_doc(hooks={
        "cold_open": {"from_ms": 6000, "to_ms": 8000},
        "replays": [{"id": "r", "from_ms": 2000, "to_ms": 4000, "speed": 0.5}],
        "speed_ramps": [{"id": "s", "from_ms": 500, "to_ms": 1000, "speed": 0.5}]}))
    el = build_edit_list(c)
    rep = next(p for p in el.pieces if p.kind == "replay")
    assert switch_times(el) == [2000, rep.out_start_ms, rep.out_end_ms]  # transitions.test.ts


@pytest.mark.ffmpeg
def test_preset_api_round_trip(client, project):  # noqa: F811
    pid, c = project
    c["transition"] = {"style": "dip", "duration_ms": 300}
    c["intro"] = {"style": "title_slam", "text": "no way"}
    assert client.put(f"/api/projects/{pid}/composition", json=c).status_code == 200
    assert "layout" in client.get("/api/presets/parts").json()
    p = client.post("/api/presets", json={"name": "Dip", "project_id": pid,
                                          "parts": ["transition", "intro_outro"]}).json()
    assert p["parts"] == ["transition", "intro_outro"]
    c["transition"] = {"style": "cut"}
    c["intro"] = {"style": "none"}
    client.put(f"/api/projects/{pid}/composition", json=c)
    out = client.post(f"/api/projects/{pid}/presets/{p['id']}/apply", json={}).json()["composition"]
    assert out["transition"]["style"] == "dip" and out["intro"]["text"] == "no way"
    vs = client.get(f"/api/projects/{pid}/versions").json()
    assert vs[0]["label"] == "before preset “Dip”"
    only = client.post(f"/api/projects/{pid}/presets/{p['id']}/apply",
                       json={"parts": ["layout"]})
    assert only.status_code == 200  # a part the preset doesn't have: nothing changes
    assert client.patch(f"/api/presets/{p['id']}", json={"name": "Dip 2"}).json()["name"] == "Dip 2"
    assert [x["name"] for x in client.get("/api/presets").json()] == ["Dip 2"]
    assert client.delete(f"/api/presets/{p['id']}").status_code == 204
