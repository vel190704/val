"""I1/I3: the preference profile is derived from many observations, decays, can be pinned or
ignored, and says what it rests on."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from studio import preferences as pf

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def ev(kind, action, data, days=0):
    return {"kind": kind, "action": action, "data": data,
            "created_at": NOW - timedelta(days=days)}


def by(prefs):
    return {p.dimension: p for p in prefs}


def test_one_accepted_edit_is_not_a_preference():
    p = by(pf.profile([ev("variant", "accepted", {"approach": "v_comedy"})], now=NOW))
    v = p["variant_approach"]
    assert v.status == "not_enough" and v.value is None and "at least 3" in v.why


def test_a_clear_majority_is_learned_with_its_evidence():
    evs = [ev("variant", "accepted", {"approach": "v_comedy"}, d) for d in (1, 5, 9)]
    evs.append(ev("variant", "accepted", {"approach": "v_cinematic"}, 2))
    p = by(pf.profile(evs, now=NOW))["variant_approach"]
    assert p.status == "learned" and p.value == "v_comedy" and p.share >= 0.6
    assert "3 accepted" in p.why
    assert [o["value"] for o in p.options] == ["v_comedy", "v_cinematic"]


def test_rejections_count_against_and_mixed_stays_undecided():
    evs = [ev("meme", "accepted", {"emotions": ["hype"]}, 1),
           ev("meme", "accepted", {"emotions": ["hype"]}, 2),
           ev("meme", "accepted", {"emotions": ["hype"]}, 4),
           ev("meme", "rejected", {"emotions": ["hype"]}, 1),
           ev("meme", "accepted", {"emotions": ["embarrassing_failure"]}, 1),
           ev("meme", "accepted", {"emotions": ["embarrassing_failure"]}, 3)]
    p = by(pf.profile(evs, now=NOW))["meme_emotion"]
    assert p.status == "mixed" and p.value is None
    hype = next(o for o in p.options if o["value"] == "hype")
    assert hype["rejected"] == 1 and hype["accepted"] == 3


def test_old_habits_fade():
    old = [ev("final", "final", {"caption_preset": "gold_omen_clean"}, 200) for _ in range(4)]
    new = [ev("final", "final", {"caption_preset": "neon"}, 1) for _ in range(2)]
    p = by(pf.profile(old + new, now=NOW))["caption_preset"]
    assert p.value == "neon"  # 2 recent outweigh 4 from 200 days ago


def test_pin_and_ignore():
    evs = [ev("final", "final", {"layout": "dual_pov"}, 1) for _ in range(5)]
    p = by(pf.profile(evs, {"layout": {"ignore": True},
                            "transition": {"pin": "flash"}}, now=NOW))
    assert p["layout"].status == "ignored" and p["layout"].value is None
    assert p["transition"].status == "pinned" and p["transition"].value == "flash"
    assert pf.learned(list(p.values())) == {"transition": "flash"}


def test_final_choices_capture_what_shipped():
    doc = {"hooks": {"cold_open": {"from_ms": 0, "to_ms": 900}, "speed_ramps": [
        {"speed": 2.0}]}, "layout": {"type": "dual_pov"}, "captions": {"style_preset": "neon"},
        "transition": {"style": "zoom"}}
    f = pf.final_choices(doc, 18000, "hype")
    assert f == {"caption_preset": "neon", "layout": "dual_pov", "transition": "zoom",
                 "music_mood": "hype", "hooks": ["cold_open"], "pacing": "fast-forwards",
                 "duration_ms": 18000}
    evs = [ev("final", "final", f, d) for d in (1, 2, 3)]
    p = by(pf.profile(evs, now=NOW))
    assert p["duration"].value == "15–25 s" and p["hook_style"].value == "cold_open"
    assert p["pacing"].value == "fast-forwards"


def test_ratings_weigh_the_rated_shorts_choices():
    good = {"caption_preset": "neon"}
    bad = {"caption_preset": "plain"}
    evs = [ev("rating", "rated", {"stars": 5, "final": good}, 1),
           ev("rating", "rated", {"stars": 5, "final": good}, 2),
           ev("rating", "rated", {"stars": 1, "final": bad}, 1)]
    p = by(pf.profile(evs, now=NOW))["caption_preset"]
    assert p.value == "neon"
    assert next(o for o in p.options if o["value"] == "plain")["weight"] < 0
    assert pf.weight_for("neon", p.value) > 0 and pf.weight_for("plain", p.value) == 0


def test_api_feedback_rating_profile_overrides_and_reset(storage):
    from fastapi.testclient import TestClient

    from studio import preferences, services
    from studio.api.main import create_app
    from studio.db.models import Render
    from studio.db.session import session_scope

    with session_scope() as s:
        p = services.create_project(s, "x")
        rs = [Render(project_id=p.id, status="succeeded") for _ in range(3)]
        s.add_all(rs)
        s.commit()
        for r in rs:  # what the worker records after each successful render
            preferences.record(s, "final", "final", {"caption_preset": "neon", "layout":
                                                     "dual_pov", "render_id": r.id}, p.id)
        rid, pid = rs[0].id, p.id
    with TestClient(create_app()) as cl:
        assert cl.post("/api/feedback", json={"kind": "bogus", "action": "accepted"}
                       ).status_code == 422
        for _ in range(3):
            assert cl.post("/api/feedback", json={"kind": "variant", "action": "accepted",
                                                  "data": {"approach": "v_comedy"},
                                                  "project_id": pid}).status_code == 204
        assert cl.post(f"/api/renders/{rid}/rating", json={"stars": 6}).status_code == 422
        cl.post(f"/api/renders/{rid}/rating", json={"stars": 2})
        cl.post(f"/api/renders/{rid}/rating", json={"stars": 5})  # replaces the 2
        assert cl.get(f"/api/renders/{rid}/rating").json() == {"stars": 5}
        r = cl.get("/api/preferences").json()
        prefs = {p["dimension"]: p for p in r["preferences"]}
        assert prefs["caption_preset"]["value"] == "neon"
        assert prefs["variant_approach"]["value"] == "v_comedy"
        assert r["events"] == 3 + 3 + 1
        with session_scope() as s:
            assert preferences.current(s)["layout"] == "dual_pov"
        assert cl.put("/api/preferences/overrides", json={"nope": {}}).status_code == 422
        cl.put("/api/preferences/overrides", json={"layout": {"ignore": True},
                                                   "transition": {"pin": "flash"}})
        prefs = {p["dimension"]: p for p in cl.get("/api/preferences").json()["preferences"]}
        assert prefs["layout"]["status"] == "ignored" and prefs["transition"]["value"] == "flash"
        assert cl.delete("/api/feedback").status_code == 204
        r = cl.get("/api/preferences").json()
        assert r["events"] == 0 and r["overrides"]["transition"] == {"pin": "flash"}


def test_learned_approach_is_shown_earlier_but_story_stays_first():
    from studio.variants import from_evidence
    from tests.test_variants_evidence import FAIL, _make

    comp, c, ctx = _make(*FAIL, clip=(0, 7000))
    plain, _, _ = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True)
    assert [v.id for v in plain][:2] == ["v_story", "v_reaction"]
    vs, why, notes = from_evidence(comp, c, ctx, comms_scanned=True, transcript=True,
                                   prefer="v_cinematic")
    assert [v.id for v in vs][:2] == ["v_story", "v_cinematic"]
    assert "usually picked" in why["v_cinematic"]["reasons"][-1]
