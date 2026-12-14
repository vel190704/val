"""G5: hook variants from the evidence (story plan, teaser, replay, straight), deduplicated."""

from studio.analysis import context as cx
from studio.schema import Composition
from studio.variants import from_evidence
from tests.test_memes import cand, fact, ref


def _comp(clip=(0, 20000), hooks=None, variants=()):
    return Composition.model_validate({
        "project": {"id": "p", "title": "t"},
        "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": clip[0], "out_ms": clip[1]},
        "hooks": hooks or {}, "variants": list(variants)})


def _make(facts=(), refs=(), clip=(0, 20000), **kw):
    c, incs = cand(facts, refs)
    c["event_confidence"], c["entertainment"]["score"] = 0.8, 60
    return _comp(clip, **kw), c, cx.describe(c, incs)


CLUTCH = ([fact("callout_banner", {"text": "clutch"}, 14000),
           fact("round_end", {"result": "win"}, 14500)],
          [ref("observation", "spike_planted", 3000), ref("observation", "killfeed", 14000)])

FAIL = ([fact("round_end", {"result": "loss"}, 4000)],
        [ref("caption", "laughter", 4600, ["hahaha"])])


def ids(vs):
    return [v.id for v in vs]


def test_a_clutch_gets_distinct_approaches_with_reasons():
    comp, c, ctx = _make(*CLUTCH)
    vs, why, notes = from_evidence(comp, c, ctx, comms_scanned=False, transcript=False)
    # the story already teases and replays the clutch: no teaser / replay copies; no reaction or
    # funny evidence: no reaction / comedy cut
    assert ids(vs) == ["v_story", "v_cinematic", "v_fast", "v_minimal"], (ids(vs), notes)
    story = vs[0]
    assert story.name == "Story · teaser" and story.hooks.cold_open and story.hooks.replays
    assert story.title_text == "CLUTCH"  # a banner was on screen
    assert any("CLUTCH banner" in r for r in why["v_story"]["reasons"])
    assert why["v_story"]["evidence_ids"] and why["v_story"]["effects"] >= 2
    assert why["v_minimal"]["effects"] == 0 and vs[-1].title_text is None
    assert why["v_story"]["duration_ms"] > why["v_fast"]["duration_ms"]
    assert all(r.speed > 1 for r in vs[2].hooks.speed_ramps)


def test_a_funny_fail_gets_comedy_and_reaction_cuts():
    comp, c, ctx = _make(*FAIL, clip=(0, 7000))
    vs, why, notes = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True)
    assert ids(vs)[0] == "v_story" and vs[0].name == "Story · freeze"
    assert vs[0].title_text is None  # nothing on screen says what happened
    assert ids(vs) == ["v_story", "v_reaction", "v_replay", "v_comedy"]
    assert any(n.startswith("“Minimal” left out") for n in notes)  # = the edit (no hooks)
    r = next(v for v in vs if v.id == "v_reaction")
    assert r.hooks.cold_open.from_ms == 4600 - 300 and not r.hooks.loop_ending.enabled
    assert any(n.startswith("also possible") for n in notes)
    assert all(why[v.id]["reasons"] for v in vs)


def test_variants_equal_to_the_edit_or_a_saved_variant_are_dropped():
    comp, c, ctx = _make(*FAIL, clip=(0, 7000))
    first, _, _ = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True)
    comp2 = _comp((0, 7000), hooks=first[1].hooks.model_dump(mode="json"),
                  variants=[first[2].model_dump(mode="json")])
    vs, _, notes = from_evidence(comp2, c, ctx, comms_scanned=True, transcript=True)
    assert first[1].id not in ids(vs) and first[2].id not in ids(vs)
    assert sum("left out" in n for n in notes) == 2


def test_the_other_angle_replay_needs_the_g2_report():
    comp, c, ctx = _make(*FAIL, clip=(0, 7000))
    vs, _, _ = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True)
    assert "v_alt_replay" not in ids(vs)
    alt = {"source_id": "mate", "label": "Bravo"}
    vs, why, _ = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True, alt=alt,
                               alt_why="Bravo's HUD shows the kill (sync verified)")
    v = next(v for v in vs if v.id == "v_alt_replay")
    assert v.hooks.replays[0].source_id == "mate" and "Bravo" in why[v.id]["reasons"][0]


def test_a_story_on_a_later_clip_is_placed_on_that_clip():
    comp, c, ctx = _make(*CLUTCH, clip=(5000, 20000))
    vs, _, _ = from_evidence(comp, c, ctx, comms_scanned=False, transcript=False)
    co = vs[0].hooks.cold_open
    assert co and co.from_ms == 14500 - 1200 - 5000  # clip time of this clip


def test_api_uses_the_evidence_and_falls_back_to_presets(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.session import session_scope
    from tests.test_proposal import _project

    with session_scope() as s:
        pid = _project(s)
    with TestClient(create_app()) as cl:
        r = cl.post(f"/api/projects/{pid}/variants/suggest").json()
        assert r["basis"] == "evidence" and r["variants"][0]["id"] == "v_story"
        assert r["why"]["v_story"]["reasons"]
        doc = cl.get(f"/api/projects/{pid}/composition").json()
        doc["clip"]["out_ms"] = 1500  # before anything happened
        assert cl.put(f"/api/projects/{pid}/composition", json=doc).status_code == 200
        r = cl.post(f"/api/projects/{pid}/variants/suggest").json()
        assert r["basis"] == "presets" and len(r["variants"]) >= 2
