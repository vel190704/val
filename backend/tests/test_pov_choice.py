"""F4a: which POV tells a window best. Coverage, sync certainty, usefulness by evidence
category (personal / unique / shared), whole-clip layout recommendations."""

import re

import pytest

from studio.analysis import pov
from studio.analysis.pov import PovSource


def src(label="your POV", sid="me", media="m_me", offset=0, dur=60000, analysed=True,
        sync="main", role="my_pov", name=None):
    return PovSource(sid, media, label, role, offset, dur, analysed, sync, "", name)


ME = src()
MATE = src("teammate POV", "mate", "m_mate", -333, 60000, True, "sure", "teammate_pov")


def ob(id_, t, kind, value, conf=0.9, end=None, basis="observed"):
    return {"id": id_, "t_ms": t, "end_ms": end if end is not None else t + 1000, "kind": kind,
            "value": value, "confidence": conf, "basis": basis,
            "evidence": {"texts": [str(value)]}, "verdict": "none", "corrected": None}


def hit(id_, t, a=100, b=40):
    return ob(id_, t, "health_drop", {"from": a, "to": b}, 0.7, basis="interpreted")


BANNER = {"winner": "defenders"}


def rec(me_obs=(), mate_obs=(), sources=(ME, MATE), a=0, b=20000):
    return pov.recommend(list(sources), {"m_me": list(me_obs), "m_mate": list(mate_obs)}, a, b)


def report(r, label):
    return next(p for p in r.povs if p.label == label)


# ---------- sync ----------


@pytest.mark.parametrize(("offset", "jobs", "status"), [
    (-333, [{"offset_ms": -333, "sure": True, "method": "replay_clock"}], "sure"),
    (-333, [{"offset_ms": -333, "sure": False, "method": "replay_clock"}], "unsure"),
    (-5820, [{"offset_ms": -5820, "confidence": 1.24}], "unsure"),  # audio, below 1.5
    (-5820, [{"offset_ms": -5820, "confidence": 3.0}], "sure"),
    (-300, [{"offset_ms": -333, "sure": True}], "manual"),  # changed by hand
    (450, [], "manual"),
    (0, [], "never"),
])
def test_sync_certainty(offset, jobs, status):
    assert pov.sync_status("mate", offset, False, jobs)[0] == status
    assert pov.sync_status("me", 0, True, [])[0] == "main"


# ---------- coverage ----------


def test_coverage_uses_the_offset_and_never_extrapolates():
    late = src("teammate POV", "mate", "m_mate", -5000, 8000, sync="sure")  # main 5–13 s
    c = pov.coverage(late, pov.Window(0, 20000, 10000))
    assert c["covered"] == [5000, 13000] and c["fraction"] == 0.4
    assert c["gaps"] == ["starts 5.0 s into the window", "ends 7.0 s before the window does"]
    assert c["key"] == 1.0 and c["setup"] == pytest.approx(4000 / 9000, abs=1e-3)
    early = src("teammate POV", "mate", "m_mate", 3000, 10000, sync="sure")  # main −3–7 s
    assert pov.coverage(early, pov.Window(0, 20000, 10000))["key"] == 0.0


# ---------- usefulness: categories, not counts ----------


def test_shared_evidence_does_not_separate_povs():
    r = rec([ob("a", 10000, "round_end", BANNER)], [ob("b", 9667, "round_end", BANNER)])
    me, mate = report(r, "your POV"), report(r, "teammate POV")
    assert me.usefulness["score"] == mate.usefulness["score"]
    assert me.evidence["shared"] and not me.evidence["unique"]
    assert r.layout == "main"


def test_counts_never_score():
    one = rec([hit("h1", 5000)])
    many = rec([hit(f"h{i}", 5000 + i * 1500, 100 - i, 50 - i) for i in range(6)])
    assert report(one, "your POV").usefulness["score"] == \
        report(many, "your POV").usefulness["score"]


def test_unique_global_evidence_is_visibility_not_ownership():
    r = rec([ob("d", 3000, "player_action", {"action": "defusing", "name_text": "Someone"})])
    me = report(r, "your POV")
    [f] = [x for x in me.usefulness["factors"] if x["factor"] == "unique"]
    assert f["points"] == 10 and "visible only in this recording" in f["note"]
    assert "who was doing it is not known" in f["note"]
    assert "you were defusing" not in str(r.to_dict()).lower()


def test_personal_evidence_counts_more_than_unique():
    personal = report(rec([hit("h", 5000)]), "your POV").usefulness
    unique = report(rec([ob("k", 5000, "killfeed_entry", {"names_text": ["A", "B"]})]),
                    "your POV").usefulness
    p = next(x["points"] for x in personal["factors"] if x["factor"] == "personal")
    u = next(x["points"] for x in unique["factors"] if x["factor"] == "unique")
    assert p > u


def test_an_unread_pov_is_unknown_not_worse():
    unread = src("teammate POV", "mate", "m_mate", -333, 60000, False, "sure", "teammate_pov")
    r = rec([hit("h", 5000)], [], sources=(ME, unread))
    mate = report(r, "teammate POV")
    assert mate.usefulness["unknown"] and not mate.evidence["unique"]
    # a global line only the main read counts as unique only against an *analysed* POV
    me = report(rec([ob("s", 9000, "spike", {"state": "defused"})], [], (ME, unread)),
                "your POV")
    assert me.evidence["uncompared"] and not me.evidence["unique"]


def test_killfeed_name_needs_labels_and_never_says_who_killed():
    row = ob("k", 5000, "killfeed_entry", {"names_text": ["Maverick", "Quinlan"]})
    plain = report(rec([row], [row]), "your POV").usefulness
    assert not any(f["factor"] == "name_in_killfeed" for f in plain["factors"])
    named = src(name="Maverick#EUW")
    r = rec([row], [ob("k2", 4667, "killfeed_entry",
                       {"names_text": ["Maverick", "Quinlan"]})], (named, MATE))
    [f] = [x for x in report(r, "your POV").usefulness["factors"]
           if x["factor"] == "name_in_killfeed"]
    assert "not who killed whom" in f["note"]


# ---------- recommendations ----------


def test_main_by_default_and_on_ties():
    r = rec()
    assert r.layout == "main" and r.source_id is None
    assert any("dual needs personal or unique evidence" in b for b in r.blocked)
    solo = rec(sources=(ME,))
    assert solo.layout == "main" and "no teammate POV" in solo.reasons[-1]


def test_dual_when_both_show_their_own_evidence():
    r = rec([hit("h", 5000)], [hit("h2", 11667)])
    assert r.layout == "dual" and r.source_id == "mate" and r.arrangement == "top_bottom"
    assert not r.swap


def test_dual_becomes_pip_with_the_stronger_pov_full():
    # the teammate has personal + unique evidence, you only personal
    r = rec([hit("h", 5000)], [hit("h2", 11667),
                               ob("d", 2667, "player_action", {"action": "planting",
                                                               "name_text": "X"})])
    gap = report(r, "teammate POV").usefulness["score"] - report(r, "your POV").usefulness["score"]
    assert 0 < gap <= 15  # within the 15-point gap: still stacked
    assert r.arrangement == "top_bottom"
    weak_me = rec([hit("h", 5000, 100, 90) | {"confidence": 0.2}],
                  [hit("h2", 11667), ob("d", 2667, "player_action",
                                        {"action": "planting", "name_text": "X"})])
    assert weak_me.layout == "dual" and weak_me.arrangement == "pip" and weak_me.swap


def test_dual_needs_sure_sync_and_coverage():
    unsure = src("teammate POV", "mate", "m_mate", -333, 60000, True, "unsure", "teammate_pov")
    r = rec([hit("h", 5000)], [hit("h2", 11667)], (ME, unsure))
    assert r.layout == "main" and any("sync unsure" in b for b in r.blocked)
    short = src("teammate POV", "mate", "m_mate", -333, 12000, True, "sure", "teammate_pov")
    r2 = rec([hit("h", 5000)], [hit("h2", 9667)], (ME, short))
    assert r2.layout == "main" and any("covers 60% of the window" in b for b in r2.blocked)


def test_teammate_alone_when_clearly_better():
    r = rec([], [hit("h2", 11667), ob("d", 2667, "player_action",
                                       {"action": "planting", "name_text": "X"})])
    assert r.layout == "teammate" and r.source_id == "mate"
    assert re.search(r"is (\d+) points more useful", r.reasons[0])
    assert int(re.search(r"is (\d+) points", r.reasons[0])[1]) >= 20
    near = rec([], [ob("d", 2667, "player_action", {"action": "planting", "name_text": "X"})])
    assert near.layout == "main"  # only +10: main keeps it
    assert any("+10 usefulness points" in b for b in near.blocked)


def test_key_moment_and_conflicts():
    r = rec([ob("a", 10000, "round_end", BANNER)],
            [ob("b", 9667, "round_end", {"winner": "attackers"})])
    assert r.window["payoff_ms"] == 10000 and r.window["key"] == [9000, 11000]
    assert any("reads differently" in c for c in r.conflicts)
    assert all(f["factor"] not in ("unique", "personal")
               for p in r.povs for f in p.usefulness["factors"])  # conflicts add nothing
    assert all(len(p.evidence["conflicting"]) == 1 for p in r.povs)


def test_deterministic():
    args = ([hit("h", 5000)], [hit("h2", 11667)])
    assert rec(*args).to_dict() == rec(*args).to_dict()


# ---------- API (read-only) ----------


def test_recommend_through_the_api(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.models import JobType
    from studio.db.session import session_scope
    from studio.worker import queue
    from tests.test_incidents import _project_with_two_povs

    pid, main_id, mate_id = _project_with_two_povs()
    with TestClient(create_app()) as c:
        before = c.get(f"/api/projects/{pid}/composition").json()
        r = c.post(f"/api/projects/{pid}/pov/recommend", json={}).json()
        assert r["window"] == {"in_ms": 0, "out_ms": 20000, "payoff_ms": 10000,
                               "payoff": "the round banner (defenders)", "key": [9000, 11000],
                               "evidence_end_ms": None}
        mate = next(p for p in r["povs"] if p["label"] == "teammate POV")
        assert mate["sync"] == "manual"  # offset set without a sync job
        assert r["layout"] == "main"
        with session_scope() as s:
            j = queue.enqueue(s, JobType.sync, {"project_id": pid, "source_id": "pov2"}, pid)
            queue.finish(s, j.id, {"offset_ms": -333, "sure": True, "method": "replay_clock"})
        r2 = c.post(f"/api/projects/{pid}/pov/recommend",
                    json={"in_ms": 5000, "out_ms": 15000}).json()
        assert next(p for p in r2["povs"] if p["label"] == "teammate POV")["sync"] == "sure"
        assert r2["window"]["in_ms"] == 5000
        assert c.post(f"/api/projects/{pid}/pov/recommend",
                      json={"in_ms": 9, "out_ms": 5}).status_code == 422
        assert c.get(f"/api/projects/{pid}/composition").json() == before


def test_a_mangled_row_in_the_other_pov_is_not_unique():
    r = rec([ob("a", 1000, "killfeed_entry", {"names_text": ["Maverik", "Qxnlm"]})],
            [ob("b", 967, "killfeed_entry", {"names_text": ["Maverick", "Quinlan"]})])
    for p in r.povs:
        assert not p.evidence["unique"] and p.evidence["uncompared"]


def test_the_next_round_is_not_evidence():
    r = rec([ob("r", 6000, "round_end", BANNER), ob("buy", 14000, "phase", {"phase": "buy"})],
            [ob("r2", 5667, "round_end", BANNER),
             ob("y", 14333, "spike", {"state": "carrying"}, conf=0.5)])  # main 14.0 s
    assert r.window["evidence_end_ms"] == 14000
    assert not report(r, "teammate POV").evidence["personal"]
    assert any("next round" in n for n in r.notes)


def test_a_sync_suggestion_that_was_not_applied():
    st, note = pov.sync_status("mate", 0, False, [{"offset_ms": -333, "sure": True,
                                                    "method": "replay_clock"}])
    assert st == "manual" and "differs from the last sync suggestion (-333 ms" in note


# ---------- F4b: mid-clip switches ----------

# the teammate covers main 6–20 s only (partial: dual and teammate-alone are blocked)
PART = src("teammate POV", "mate", "m_mate", -6000, 14000, True, "sure", "teammate_pov")


def cuts_for(me_obs=(), mate_obs=(), mate=PART, a=0, b=20000):
    return rec(me_obs, mate_obs, (ME, mate), a, b)


def test_a_switch_needs_the_teammates_own_evidence():
    r = cuts_for([ob("b", 18000, "round_end", BANNER)], [hit("h", 4000)])  # main 10 s
    assert r.layout == "main"
    assert [(c["at_ms"], c["source_id"]) for c in r.cuts] == [(8500, "mate"), (13000, "me")]
    first = r.cuts[0]
    assert first["gain"] >= pov.T["cut_min_gain"] and first["evidence_ids"]
    assert "health readout dropped" in first["reason"]
    assert all(b["at_ms"] - a["at_ms"] >= pov.T["cut_spacing_ms"]
               for a, b in zip(r.cuts, r.cuts[1:], strict=False))


def test_unique_global_lines_never_switch():
    kf = ob("k", 4000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})
    r = cuts_for([], [kf])
    assert r.cuts == [] and "no switch justified" in r.cut_notes[0]
    assert any("no evidence from its own HUD" in n for n in r.cut_notes)


def test_no_switch_when_your_pov_already_tells_it():
    r = cuts_for([hit("m", 10200)], [hit("h", 4000)])
    assert r.cuts == []
    assert any("already tells it" in n for n in r.cut_notes)


def test_no_switch_into_uncovered_footage_or_without_sure_sync():
    # evidence at main 6.5 s: the segment would start before the recording does
    r = cuts_for([], [hit("h", 500)])
    assert r.cuts == [] and any("does not cover" in n for n in r.cut_notes)
    unsure = src("teammate POV", "mate", "m_mate", -6000, 14000, True, "manual", "teammate_pov")
    r = cuts_for([], [hit("h", 4000)], unsure)
    assert r.cuts == [] and any("sync manual" in n for n in r.cut_notes)


def test_never_cut_inside_the_payoff_and_the_key_moment_stays_on_your_pov():
    # banner at 12 s; teammate evidence at main 11 s (in the key moment)
    r = cuts_for([ob("b", 12000, "round_end", BANNER)], [hit("h", 5000)])
    k0, k1 = 11000, 13000
    for c in r.cuts:
        assert not (k0 < c["main_ms"] < k1)
    assert r.cuts == [] and any("key moment" in n or "payoff" in n for n in r.cut_notes)


def test_cuts_are_spaced_and_valid_for_the_schema():
    from studio.schema import Composition

    r = cuts_for([], [hit("h1", 2000), hit("h2", 4500), hit("h3", 11500)])
    assert r.cuts
    ts = [c["at_ms"] for c in r.cuts]
    assert all(b - a >= pov.T["cut_spacing_ms"] for a, b in zip(ts, ts[1:], strict=False))
    Composition.model_validate({  # the suggestion passes the schema's own checks
        "project": {"id": "p"},
        "sources": [{"id": "me", "path": "a.mp4"},
                    {"id": "mate", "path": "b.mp4", "role": "teammate_pov"}],
        "clip": {"source_id": "me", "in_ms": 0, "out_ms": 20000},
        "layout": {"pov_cuts": [{"id": f"c{i}", "at_ms": c["at_ms"],
                                 "source_id": c["source_id"]} for i, c in enumerate(r.cuts)]}})


def test_cuts_are_on_the_window_clock():
    r = cuts_for([], [hit("h", 4000)], a=2000, b=20000)
    assert r.cuts[0]["main_ms"] == 8500 and r.cuts[0]["at_ms"] == 6500


def test_segments_merge_but_never_across_the_key_moment():
    r = cuts_for([], [hit("h1", 2000), hit("h2", 4500), hit("h3", 11500)])
    assert [(c["at_ms"], c["source_id"]) for c in r.cuts] == [(6500, "mate")]  # one segment
    assert r.cuts[0]["reason"].count("health readout") == 1
    r = cuts_for([ob("b", 12000, "round_end", BANNER)], [hit("h1", 2000), hit("h2", 9500)])
    assert r.layout == "main"
    for c in r.cuts:
        assert not (11000 < c["main_ms"] < 13000)  # on the edge is allowed
    spans = list(zip(r.cuts[::2], r.cuts[1::2] + [None], strict=False))
    assert all(not (a["main_ms"] < 11000 and (b is None or b["main_ms"] > 13000))
               for a, b in spans)


def test_cuts_through_the_api(storage):
    """The recommendation carries cuts + notes; the preview lists every other recording with
    its sync certainty; the server refuses invalid cuts and keeps valid ones."""
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.models import JobType, MediaAsset
    from studio.db.session import session_scope
    from studio.worker import queue
    from tests.test_incidents import _project_with_two_povs

    pid, main_id, mate_id = _project_with_two_povs()
    with session_scope() as s:
        for mid in (main_id, mate_id):
            m = s.get(MediaAsset, mid)
            m.proxy_path = f"proxy/{mid}.mp4"
            s.add(m)
        s.commit()
    with TestClient(create_app()) as c:
        r = c.post(f"/api/projects/{pid}/pov/recommend", json={}).json()
        assert r["cuts"] == [] and r["cut_notes"]
        others = c.get(f"/api/projects/{pid}/preview").json()["preview"]["others"]
        assert list(others) == ["pov2"] and others["pov2"]["sync"] == "manual"
        assert others["pov2"]["offsetMs"] == -333 and others["pov2"]["durationMs"] == 30000
        with session_scope() as s:
            j = queue.enqueue(s, JobType.sync, {"project_id": pid, "source_id": "pov2"}, pid)
            queue.finish(s, j.id, {"offset_ms": -333, "sure": True, "method": "replay_clock"})
        assert c.get(f"/api/projects/{pid}/preview").json()["preview"]["others"]["pov2"][
            "sync"] == "sure"
        doc = c.get(f"/api/projects/{pid}/composition").json()
        doc["layout"]["pov_cuts"] = [{"id": "c1", "at_ms": 1000, "source_id": "pov2"}]
        assert c.put(f"/api/projects/{pid}/composition", json=doc).status_code == 422
        main_src = doc["clip"]["source_id"]
        doc["layout"]["pov_cuts"] = [{"id": "c1", "at_ms": 5000, "source_id": "pov2"},
                                     {"id": "c2", "at_ms": 12000, "source_id": main_src}]
        assert c.put(f"/api/projects/{pid}/composition", json=doc).status_code == 200
        got = c.get(f"/api/projects/{pid}/composition").json()["layout"]["pov_cuts"]
        assert [(x["at_ms"], x["source_id"]) for x in got] == [(5000, "pov2"), (12000, main_src)]
