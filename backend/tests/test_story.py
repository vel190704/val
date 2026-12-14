"""G1: story plans from a moment candidate and its context."""

from studio import story
from studio.analysis import context as cx
from studio.schema.hooks import Hooks
from tests.test_memes import cand, fact, ref


def build(facts=(), refs=(), clip=(0, 20000), edges=None, dur=60000, comms=False, **kw):
    c, incs = cand(facts, refs, **kw)
    c["clip"] = {"in_ms": clip[0], "out_ms": clip[1], "edges": edges or [
        {"edge": "in", "basis": "evidence", "reason": "the setup"},
        {"edge": "out", "basis": "heuristic", "reason": "2 s after the last event"}]}
    c["event_confidence"], c["entertainment"]["score"] = 0.8, 0.6
    return story.plan(c, cx.describe(c, incs), main_duration_ms=dur, comms_scanned=comms,
                      transcript=False)


def what(p, w):
    return [d for d in p.decisions if d.what == w]


def test_a_late_clutch_gets_a_teaser_and_a_replay_never_a_freeze():
    p = build([fact("callout_banner", {"text": "clutch"}, 14000),
               fact("round_end", {"result": "win"}, 14500)],
              [ref("observation", "spike_planted", 3000), ref("observation", "killfeed", 14000)])
    h = Hooks.model_validate(p.hooks)
    assert p.mood == "hype" and p.payoff_ms == 14500
    assert h.cold_open and h.cold_open.from_ms == 13300 and h.cold_open.label is None
    assert h.replays and h.replays[0].speed == 0.5 and not h.freeze_frames
    assert [s.section for s in p.sections][:2] == ["hook", "context"]
    assert any(s.section == "payoff" for s in p.sections)
    assert "reaction" in " ".join(p.missing)  # no reaction evidence: said, not invented


def test_an_early_payoff_needs_no_teaser_and_a_fail_gets_a_freeze():
    p = build([fact("round_end", {"result": "loss"}, 4000)],
              [ref("caption", "laughter", 4600, ["hahaha"])], clip=(0, 7000))
    h = Hooks.model_validate(p.hooks)
    assert h.cold_open is None and what(p, "cold_open")[0].decision == "none"
    assert h.freeze_frames and h.freeze_frames[0].at_ms == 3800
    assert not h.replays
    assert any(s.section == "reaction" for s in p.sections)
    assert not h.loop_ending.enabled  # it ends on the laughter


def test_a_funny_late_moment_teases_the_reaction_and_skips_the_freeze():
    p = build([fact("round_end", {"result": "loss"}, 12000)],
              [ref("caption", "laughter", 12600, ["lmao"])], clip=(0, 16000))
    h = Hooks.model_validate(p.hooks)
    assert h.cold_open and h.cold_open.from_ms == 12300 and h.cold_open.label == "wait for it…"
    assert not h.freeze_frames  # one emphasis


def test_quiet_stretches_are_fast_forwarded_with_a_comms_caveat():
    p = build([fact("callout_banner", {"text": "ace"}, 18000)],
              [ref("observation", "buy_phase", 1000), ref("observation", "killfeed", 18000)],
              clip=(0, 21000))
    ff = [r for r in Hooks.model_validate(p.hooks).speed_ramps if r.speed == 2.0]
    assert ff and ff[0].from_ms >= 2500 and ff[0].to_ms <= 16500
    assert "comms weren't scanned" in what(p, "fast_forward")[0].reason


def test_nothing_strong_means_no_effect_and_long_clips_are_cut_down():
    p = build([fact("round_end", {"winner": "attackers"}, 50000)], clip=(0, 80000), dur=90000)
    h = Hooks.model_validate(p.hooks)
    assert p.in_ms == 30000 and p.out_ms <= 53000
    assert not (h.cold_open or h.freeze_frames or h.replays)
    assert what(p, "emphasis")[0].decision == "none" and what(p, "cold_open")[0].decision == "none"


def test_no_payoff_places_no_effects():
    c, incs = cand()
    c["clip"] = {"in_ms": 0, "out_ms": 10000, "edges": []}
    p = story.plan(c, cx.describe(c, incs), main_duration_ms=20000, comms_scanned=True,
                   transcript=True)
    h = Hooks.model_validate(p.hooks)
    assert not (h.cold_open or h.freeze_frames or h.replays)
    assert any("payoff" in m for m in p.missing)


def test_duration_is_judged_against_the_moods_target():
    p = build([fact("callout_banner", {"text": "clutch"}, 3000)], clip=(0, 6000))
    d = what(p, "duration")[0]
    assert "short" in d.decision and p.target_s == (12, 35)


def test_story_through_the_api(storage):
    from fastapi.testclient import TestClient

    from studio import compose, services
    from studio.analysis import store
    from studio.analysis.events import Obs
    from studio.api.main import create_app
    from studio.db.models import AssetStatus, MediaAsset
    from studio.db.session import session_scope

    with session_scope() as s:
        p = services.create_project(s, "g1")
        m = MediaAsset(project_id=p.id, original_filename="a.mp4", status=AssetStatus.ready,
                       duration_ms=40000, width=1280, height=720, cfr_fps=60)
        s.add(m)
        s.commit()
        c = compose.default_composition(p, m, s, 0, 30000)
        compose.save_composition(s, p, c)
        obs = [Obs(2000, 3000, "spike", {"state": "planted"}, 0.9, "observed",
                   {"texts": ["SPIKE PLANTED"], "frames": 4}),
               Obs(19000, 21000, "callout_banner", {"text": "clutch"}, 0.9, "observed",
                   {"texts": ["CLUTCH"], "frames": 4}),
               Obs(20000, 22000, "round_end", {"result": "win"}, 0.9, "observed",
                   {"texts": ["ROUND WON"], "frames": 4})]
        store.save_run(s, m, "hud_text", 1, {}, "k1", obs, {})
        s.commit()
        pid = p.id
    with TestClient(create_app()) as cl:
        before = cl.get(f"/api/projects/{pid}/composition").json()
        r = cl.post(f"/api/projects/{pid}/story/suggest").json()
        assert cl.get(f"/api/projects/{pid}/composition").json() == before  # read-only
        assert r["plans"], r["notes"]
        p0 = r["plans"][0]
        h = Hooks.model_validate(p0["hooks"])
        h.check_within(p0["out_ms"] - p0["in_ms"])
        assert p0["mood"] == "hype" and h.replays
        assert {d["what"] for d in p0["decisions"]} >= {"clip", "cold_open", "replay", "loop",
                                                         "duration"}
