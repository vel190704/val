"""J2: rounds from HUD banners, recordings grouped by time with HUD corroboration, merge."""

from __future__ import annotations

import pytest

from studio import match

T = 1_765_000_000.0  # unix seconds


def ob(t_s, kind, **value):
    return {"id": f"o{t_s}{kind}", "t_ms": int(t_s * 1000), "end_ms": int(t_s * 1000) + 2000,
            "kind": kind, "value": value, "verdict": "none", "corrected": None}


def buy(t):
    return ob(t, "phase", phase="buy")


def win(t, side="win"):
    return ob(t, "round_end", result=side)


# ---------------------------------------------------------------- rounds


def test_rounds_from_buy_phases_and_results():
    obs = [buy(10), ob(60, "spike", state="planted"), win(95), buy(110), win(190, "loss"),
           buy(205)]
    rnds, notes = match.rounds(obs, 260_000)
    assert [r["n"] for r in rnds] == [1, 2, 3]
    r1, r2, r3 = rnds
    assert r1["start_basis"].startswith("BUY PHASE") and r1["result"]["side"] == "win"
    assert r1["end_ms"] == 101_000 and "result banner" in r1["end_basis"]
    assert r1["spike"] == [{"at_ms": 60_000, "state": "planted"}]
    assert r2["result"]["side"] == "loss"
    assert r3["result"] is None and "no result banner" in r3["note"]
    assert r3["end_basis"] == "recording end" and r3["end_ms"] == 260_000
    assert any("within this recording" in n for n in notes)
    # rounds never overlap
    for a, b in zip(rnds, rnds[1:], strict=False):
        assert a["end_ms"] <= b["start_ms"]


def test_a_missed_result_banner_ends_at_the_next_buy_phase():
    rnds, _ = match.rounds([buy(10), buy(110), win(190)], 200_000)
    assert rnds[0]["end_ms"] == 110_000 and rnds[0]["end_basis"].startswith("next buy phase")
    assert rnds[0]["result"] is None


def test_recording_started_mid_round():
    rnds, _ = match.rounds([win(30), buy(45)], 100_000)
    assert rnds[0]["start_basis"] == "recording start" and rnds[0]["start_ms"] == 0


def test_rejected_and_corrected_readings():
    bad = {**win(30), "verdict": "rejected"}
    fixed = {**win(60), "verdict": "corrected", "corrected": {"result": "loss"}}
    rnds, _ = match.rounds([buy(5), bad, fixed], 100_000)
    assert len(rnds) == 1 and rnds[0]["result"]["side"] == "loss"


def test_no_hud_says_so():
    assert match.rounds([], 1000)[0] == []
    assert "nothing was found" in match.rounds([], 1000, analysed=True)[1][0]
    rnds, notes = match.rounds([ob(5, "killfeed_entry")], 1000)
    assert rnds == [] and "can't be told apart" in notes[0]


def test_timeline_places_items_and_skips_rejected():
    rnds, _ = match.rounds([buy(0), win(50), buy(60), win(100)], 120_000)
    moms = [{"id": "m1", "start_ms": 20_000, "status": "candidate",
             "entertainment": {"score": 0.4}},
            {"id": "m2", "start_ms": 70_000, "status": "candidate",
             "entertainment": {"score": 0.9}},
            {"id": "m3", "start_ms": 75_000, "status": "rejected",
             "entertainment": {"score": 1.0}}]
    tl = match.timeline(rnds, [{"id": "i1", "start_ms": 65_000, "status": "confirmed"}], moms)
    assert [m["id"] for m in tl["rounds"][0]["moments"]] == ["m1"]
    assert [i["id"] for i in tl["rounds"][1]["incidents"]] == ["i1"]
    assert [m["id"] for m in tl["best"]] == ["m2", "m1"] and tl["best"][0]["round"] == 2


# ---------------------------------------------------------------- grouping


SCRIPT = [(10, "phase:buy"), (95, "round_end:win"), (110, "phase:buy"), (190, "round_end:loss"),
          (205, "phase:buy"), (300, "round_end:win")]


def rec(pid, start, dur, banners=(), skew=0.0):
    # banners: (match time s, key) → recording time
    bs = [(int((t - start + skew) * 1000), k) for t, k in banners if start <= t - skew]
    return match.Rec(pid, f"m_{pid}", f"{pid}.mkv", T + start, T + start + dur, bs)


def test_back_to_back_recordings_are_not_one_match():
    a, b = rec("p1", 0, 1800), rec("p2", 1790, 1800)
    assert match.overlap_groups([a, b]) == []


def test_overlap_alone_is_a_weak_suggestion():
    g = match.overlap_groups([rec("p1", 0, 1800), rec("p2", 30, 1750)])
    assert len(g) == 1 and g[0]["level"] == "weak"
    ev = " ".join(g[0]["pairs"][0]["evidence"])
    assert "overlap" in ev and "HUD not compared" in ev and g[0]["caveat"]
    a, b = rec("p1", 0, 1800), rec("p2", 30, 1750)
    a.analysed, b.analysed = True, False
    ev = " ".join(match.overlap_groups([a, b])[0]["pairs"][0]["evidence"])
    assert "read the HUD of p2.mkv" in ev
    b.analysed = True
    ev = " ".join(match.overlap_groups([a, b])[0]["pairs"][0]["evidence"])
    assert "too few round / spike banners" in ev


def test_hud_banners_that_line_up_support_the_group():
    sb = [(t + 0.0, k) for t, k in SCRIPT]
    a = rec("p1", 0, 400, sb)
    b = rec("p2", 5, 395, sb, skew=4.0)  # other PC's clock 4 s off
    g = match.overlap_groups([a, b])
    assert g[0]["level"] == "supported"
    assert "HUD agrees" in " ".join(g[0]["pairs"][0]["evidence"])


def test_overlapping_files_with_different_banners_are_flagged():
    # misleading case: two PCs recording at the same time, but different matches
    other = [(40, "round_end:loss"), (55, "phase:buy"), (140, "spike:planted"),
             (150, "round_end:win"), (230, "phase:buy"), (250, "spike:defused")]
    g = match.overlap_groups([rec("p1", 0, 400, SCRIPT), rec("p2", 0, 400, other)])
    assert g[0]["level"] == "contradicted"
    assert "may be different matches" in " ".join(g[0]["pairs"][0]["evidence"])


def test_same_project_recordings_and_dismissed_groups_are_not_suggested():
    a, b = rec("p1", 0, 1000), rec("p1", 0, 1000)
    b.media_id = "m_other"
    assert match.overlap_groups([a, b]) == []
    c, d = rec("p1", 0, 1000), rec("p2", 0, 1000)
    key = match.overlap_groups([c, d])[0]["key"]
    assert match.overlap_groups([c, d], {key}) == []


def test_three_povs_join_one_group():
    g = match.overlap_groups([rec("a", 0, 1000), rec("b", 50, 1000), rec("c", 100, 900)])
    assert len(g) == 1 and len(g[0]["project_ids"]) == 3


# ---------------------------------------------------------------- API


@pytest.fixture
def client(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app

    with TestClient(create_app()) as c:
        yield c


def _video(s, title, origin, start, dur_s):
    from studio.db.models import AssetStatus, MediaAsset, Project

    p = Project(title=title, origin=origin, composition=None)
    s.add(p)
    s.commit()
    a = MediaAsset(project_id=p.id, original_filename=f"{title}.mkv", status=AssetStatus.ready,
                   duration_ms=dur_s * 1000, source_mtime_ns=int((T + start + dur_s) * 1e9),
                   source_path=f"/x/{title}.mkv")
    s.add(a)
    s.commit()
    return p, a


def test_api_groups_merge_and_dismiss(client):
    from studio.db.models import MediaAsset, Project
    from studio.db.session import session_scope

    with session_scope() as s:
        main, _ = _video(s, "mine", "watch", 0, 1800)
        mate, mate_a = _video(s, "mate", "watch", 20, 1790)
        hand, _ = _video(s, "hand", None, 10, 1780)
        main_id, mate_id, hand_id, mate_aid = main.id, mate.id, hand.id, mate_a.id
    groups = client.get("/api/match-groups").json()
    assert len(groups) == 1 and set(groups[0]["project_ids"]) == {main_id, mate_id, hand_id}
    assert groups[0]["level"] == "weak"
    # a cancelled render attempt doesn't protect a draft; a finished one does
    from studio.db.models import JobStatus, Render

    with session_scope() as s:
        s.add(Render(project_id=mate_id, status=JobStatus.cancelled))
        s.commit()
    assert not next(p for p in client.get("/api/match-groups").json()[0]["projects"]
                    if p["id"] == mate_id)["rendered"]
    # a hand-made project is never merged away
    r = client.post("/api/match-groups/merge",
                    json={"main_project_id": main_id, "project_ids": [hand_id]})
    assert r.status_code == 409
    from studio import pipeline
    from studio.db.models import PipelineRun

    with session_scope() as s:
        s.add(PipelineRun(project_id=mate_id, status="waiting", steps=[]))
        s.commit()
    r = client.post("/api/match-groups/merge",
                    json={"main_project_id": main_id, "project_ids": [main_id, mate_id]})
    with session_scope() as s:
        assert pipeline.active_run(s, mate_id) is None
    assert r.status_code == 200 and r.json()["moved_media"] == [mate_aid]
    with session_scope() as s:
        assert s.get(MediaAsset, mate_aid).project_id == main_id
        assert s.get(Project, mate_id).origin == "merged"
    listed = [p["id"] for p in client.get("/api/projects").json()]
    assert mate_id not in listed and main_id in listed
    assert mate_id in [p["id"] for p in client.get("/api/projects?include_merged=true").json()]
    # the remaining pair (main now has both recordings) is still suggested with hand; dismiss it
    g = client.get("/api/match-groups").json()
    assert len(g) == 1
    client.post("/api/match-groups/dismiss", json={"key": g[0]["key"]})
    assert client.get("/api/match-groups").json() == []


def test_api_match_timeline_needs_a_recording(client):
    pid = client.post("/api/projects", json={"title": "empty"}).json()["id"]
    assert client.get(f"/api/projects/{pid}/match").status_code == 409
    from studio.db.session import session_scope

    with session_scope() as s:
        p, _ = _video(s, "x", None, 0, 100)
        pid = p.id
    out = client.get(f"/api/projects/{pid}/match").json()
    assert out["rounds"] == [] and "hasn't been read" in out["notes"][0]
