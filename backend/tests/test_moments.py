"""F3: moment candidates (event confidence and entertainment kept apart, evidence everywhere)."""

import pytest

from studio.analysis import incidents as inc
from studio.analysis import moments as mo
from studio.analysis.incidents import Source

MAIN = Source("s_main", "m_main", "your POV", 0, 60000, True)
MATE = Source("s_mate", "m_mate", "teammate POV", -333, 60000, True)
DEFENDERS = {"winner": "defenders"}


def ob(id_, t, kind, value, conf=0.9, end=None, basis="observed", texts=None):
    return {"id": id_, "t_ms": t, "end_ms": end if end is not None else t + 1000, "kind": kind,
            "value": value, "confidence": conf, "basis": basis,
            "evidence": {"texts": texts or [str(value)]}, "verdict": "none", "corrected": None}


def incidents(main_obs, mate_obs=None, status=None):
    built = inc.build([MAIN, MATE], {"m_main": main_obs, "m_mate": mate_obs or []}, {}, [], 0,
                      [])
    out = []
    for n, i in enumerate(built):
        d = i.to_dict()
        d.update(id=f"i{n}", status=(status or {}).get(n, "candidate"), override=None)
        out.append(d)
    return out


def spike(t, score=2.0, media=MAIN):
    return mo.comms_seeds([{"signals": [{"t_ms": t, "kind": "comms_spike", "score": score,
                                         "evidence": f"comms +{score * 12:.0f} dB"}]}], media)


def seg(id_, a, b, text, words=None, uncertain=False):
    return {"id": id_, "start_ms": a, "end_ms": b, "text": text, "words": words or [],
            "uncertain": uncertain}


def ctx(**kw):
    base = {"main_duration_ms": 60000, "clip_in_ms": 0, "clip_out_ms": 60000,
            "sources": [MAIN, MATE], "comms": "scanned", "transcript": True}
    base.update(kw)
    return mo.Context(**base)


def build(incs=(), spikes=(), captions=(), hooks=None, **kw):
    return mo.build(list(incs), list(spikes), list(captions), hooks or {}, ctx(**kw))


ROUND = [ob("d", 3000, "player_action", {"action": "defusing", "name_text": "X"}, end=8000),
         ob("s", 9000, "spike", {"state": "defused"}),
         ob("r", 9500, "round_end", DEFENDERS, end=12000)]


# ---------- separate numbers ----------


def test_event_confidence_comes_from_f2_and_is_not_inflated_by_two_povs():
    incs = incidents([ob("a", 10000, "round_end", DEFENDERS)],
                     [ob("b", 9667, "round_end", DEFENDERS)])
    [c], _ = build(incs)
    assert c.event_confidence == pytest.approx(0.927) == incs[0]["confidence"]
    assert {r.pov for r in c.evidence if r.type == "observation"} == {"your POV", "teammate POV"}
    mate = next(r for r in c.evidence if r.pov == "teammate POV")
    assert (mate.recording_ms, mate.main_ms) == (9667, 10000)


def test_a_sure_event_without_reaction_scores_low():
    [c], _ = build(incidents(ROUND))
    assert c.event_confidence > 0.8
    assert c.entertainment["score"] <= 25
    assert {b["factor"] for b in c.entertainment["breakdown"]} == {"stakes", "tension"}


def test_a_reaction_without_gameplay_has_no_event_confidence():
    [c], _ = build(spikes=spike(20000, 3), captions=[seg("c", 20000, 21500, "hahaha no way")])
    assert c.event_confidence is None and c.anchor == "reaction"
    assert c.entertainment["score"] >= 35  # laughter 25 + one spike 12
    assert "killed" not in c.title.lower()


def test_reaction_after_the_event_joins_it_and_raises_entertainment_only():
    [quiet], _ = build(incidents(ROUND))
    [loud], _ = build(incidents(ROUND), spikes=spike(13500, 3),
                      captions=[seg("c", 12500, 14500, "NO WAY bro")])
    assert loud.event_confidence == quiet.event_confidence
    assert loud.entertainment["score"] >= quiet.entertainment["score"] + 20
    assert "loud comms" in loud.title and "“NO WAY bro”" in loud.title
    assert loud.clip["out_ms"] >= 15000
    assert any(e["edge"] == "out" and e["basis"] == "evidence" for e in loud.clip["edges"])


def test_scoring_is_deterministic():
    args = (incidents(ROUND), spike(13500), [seg("c", 12500, 14500, "lmao")])
    a, _ = build(*args)
    b, _ = build(*args)
    assert [x.to_dict() for x in a] == [x.to_dict() for x in b]


# ---------- duplicates and grouping ----------


def test_one_moment_one_candidate():
    incs = incidents(ROUND)
    cs, _ = build(incs, spikes=spike(13000) + spike(14000),
                  captions=[seg("c", 13000, 14000, "haha")], hooks={"replays": [
                      {"id": "rp", "from_ms": 9000, "to_ms": 12000}]})
    assert len(cs) == 1
    assert {r.type for r in cs[0].evidence} == {"incident", "observation", "highlight",
                                                "caption", "hook"}


def test_two_rounds_stay_two_candidates():
    two = ROUND + [ob("buy", 14000, "phase", {"phase": "buy"}),
                   ob("r2", 40000, "round_end", {"winner": "attackers"})]
    cs, _ = build(incidents(two))
    assert len(cs) == 2


# ---------- missing and uncertain evidence ----------


def test_missing_signals_are_listed_not_penalised():
    full, _ = build(incidents(ROUND))
    bare, _ = build(incidents(ROUND), comms="no_tracks", transcript=False)
    assert full[0].entertainment["score"] == bare[0].entertainment["score"]
    assert bare[0].entertainment["missing"] == [
        "no comms track (label one voice_chat / my_mic)",
        "no transcript (captions not transcribed)"]
    assert bare[0].entertainment["coverage"] == "2 of 4 signal families"
    outside, _ = build(incidents(ROUND), clip_in_ms=30000, clip_out_ms=40000)
    assert "captions cover the current clip only" in outside[0].entertainment["missing"][0]


def test_contradictions_and_unsure_lines_are_shown_as_uncertain():
    incs = incidents([ob("a", 10000, "round_end", DEFENDERS)],
                     [ob("b", 10000, "round_end", {"winner": "attackers"})])
    [c], _ = build(incs, captions=[seg("c", 11000, 12000, "what", uncertain=True)])
    assert any("reads differently" in u for u in c.uncertain)
    assert any("unsure transcription" in u for u in c.uncertain)
    assert c.event_confidence < 0.6


# ---------- false positives ----------


def test_weak_lone_readings_and_context_are_not_offered():
    cs, notes = build(incidents([ob("k", 5000, "killfeed_entry", {"names_text": ["A", "B"]},
                                    conf=0.4)]))
    assert cs == [] and "1 weak reading" in notes[0]
    assert build(incidents([ob("l", 1000, "location", {"name_text": "B Site"}),
                            ob("p", 2000, "phase", {"phase": "buy"})]))[0] == []
    # ...unless the creator confirmed it or something else happens there
    cs, _ = build(incidents([ob("k", 5000, "killfeed_entry", {"names_text": ["A", "B"]},
                                conf=0.4)], status={0: "confirmed"}))
    assert cs[0].event_confidence == 1.0 and cs[0].event_basis == "confirmed by you"


def test_rejected_incidents_are_gone_and_plain_talk_is_no_reaction():
    assert build(incidents(ROUND, status={0: "rejected"}))[0] == []
    assert build(captions=[seg("c", 1000, 2000, "rotate B, I'm going long")])[0] == []


def test_nothing_is_called_a_clutch_unless_the_banner_was_read():
    [c], _ = build(incidents(ROUND))
    assert "clutch" not in c.title.lower() and "banner" not in str(c.why)
    [b], _ = build(incidents(ROUND + [ob("cl", 12500, "callout_banner", {"text": "clutch"})]))
    assert any(x["factor"] == "banner" for x in b.entertainment["breakdown"])


def test_weak_evidence_earns_less():
    strong, _ = build(spikes=spike(20000, 3))
    weak, _ = build(spikes=spike(20000, 1))  # confidence 0.5
    assert weak[0].entertainment["score"] < strong[0].entertainment["score"]


# ---------- boundaries ----------


def test_setup_evidence_or_a_heuristic_lead_up():
    [c], _ = build(incidents(ROUND))
    assert c.clip["in_ms"] == 1500  # 1.5 s before "defusing" at 3 s
    assert c.clip["edges"][0] == {"edge": "in", "basis": "evidence",
                                  "reason": "1.5 s before the first event on screen"}
    [d], _ = build(incidents([ob("r", 20000, "round_end", DEFENDERS)]))
    assert d.clip["in_ms"] == 16000 and d.clip["edges"][0]["basis"] == "heuristic"
    assert d.clip["out_ms"] == 23000  # 2 s after the banner ends (heuristic)


def test_lines_are_not_cut():
    [c], _ = build(incidents([ob("r", 20000, "round_end", DEFENDERS)]),
                   captions=[seg("c", 15000, 17000, "rotate rotate")])
    assert c.clip["in_ms"] == 14800
    assert "keep the line" in c.clip["edges"][-1]["reason"]


def test_limits_and_recording_edges():
    [c], _ = build(incidents([ob("r", 1000, "round_end", DEFENDERS, end=1200)]))
    assert c.clip["in_ms"] == 0 and c.clip["out_ms"] == 5000  # 5 s minimum
    [e], _ = build(incidents([ob("r", 58500, "round_end", DEFENDERS, end=59500)]))
    assert e.clip["out_ms"] == 60000 and e.clip["out_ms"] - e.clip["in_ms"] >= 5000
    long = [ob(f"k{n}", n * 4000, "killfeed_entry", {"names_text": [f"A{n}", f"B{n}"]})
            for n in range(1, 14)] + [ob("r", 54000, "round_end", DEFENDERS)]
    [m], _ = build(incidents(long), main_duration_ms=120000)
    assert m.clip["out_ms"] - m.clip["in_ms"] == 45000
    assert any("trimmed" in e["reason"] for e in m.clip["edges"])
    short_mate = Source("s_mate", "m_mate", "teammate POV", -333, 8000, True)
    [n], _ = build(incidents(ROUND), sources=[MAIN, short_mate])
    assert "teammate POV covers only part of this window" in n.uncertain


def test_busy_fight_needs_three_rows_in_ten_seconds():
    rows = [ob(f"k{n}", 1000 + n * 3000, "killfeed_entry", {"names_text": [f"A{n}", f"B{n}"]})
            for n in range(3)]
    [c], _ = build(incidents(rows))
    assert any(b["factor"] == "busy_fight" for b in c.entertainment["breakdown"])
    [d], _ = build(incidents(rows[:2]))
    assert not any(b["factor"] == "busy_fight" for b in d.entertainment["breakdown"])


def test_talk_burst_compares_with_the_clips_own_pace():
    words = [{"w": "go", "s": 20000 + i * 150, "e": 20100 + i * 150} for i in range(12)]
    [c], _ = build(captions=[seg("c", 20000, 21800, "what what go go go", words=words)],
                   words_per_s=1.0)
    assert any(b["factor"] == "talk_burst" for b in c.entertainment["breakdown"])


# ---------- API: build, review, rebuild keeps verdicts; old projects still work ----------


def test_moments_through_the_api(storage):
    from fastapi.testclient import TestClient

    from studio import compose, services
    from studio.api.main import create_app
    from studio.db.models import JobType
    from studio.db.session import session_scope
    from studio.worker import queue
    from tests.test_incidents import _project_with_two_povs

    pid, main_id, mate_id = _project_with_two_povs()
    with TestClient(create_app()) as c:
        empty = c.get(f"/api/projects/{pid}/moments").json()
        assert empty["moments"] == [] and not empty["stale"]
        out = c.post(f"/api/projects/{pid}/moments/build").json()
        assert len(out["moments"]) == 2  # the round end and the killfeed row
        won = next(m for m in out["moments"] if m["anchor"] == "event"
                   and "defenders" in m["title"])
        assert won["entertainment"]["missing"][0] == "comms not scanned (Find moments)"
        assert {e["pov"] for e in won["evidence"] if e["type"] == "observation"} == {
            "your POV", "teammate POV"}
        assert won["event_confidence"] == pytest.approx(0.9 + 0.3 * 0.1 * 0.85, abs=1e-3)

        # review: edits are validated, the composition is never touched
        assert c.patch(f"/api/moments/{won['id']}",
                       json={"override": {"in_ms": 9000, "out_ms": 100}}).status_code == 422
        assert c.patch(f"/api/moments/{won['id']}", json={"status": "nope"}).status_code == 422
        r = c.patch(f"/api/moments/{won['id']}",
                    json={"status": "confirmed",
                          "override": {"title": "Retake", "in_ms": 7000}}).json()
        assert r["status"] == "confirmed" and r["override"] == {"title": "Retake",
                                                                "in_ms": 7000}
        before = c.get(f"/api/projects/{pid}/composition").json()

        # a comms scan arrives: stale, then rebuilt with the reaction; the verdict carries over
        with session_scope() as s:
            j = queue.enqueue(s, JobType.highlights, {"media_id": main_id}, pid)
            queue.finish(s, j.id, {"media_id": main_id, "comms_streams": [3], "moments": [
                {"t_ms": 12500, "score": 3, "start_ms": 0, "end_ms": 0, "signals": [
                    {"t_ms": 12500, "kind": "comms_spike", "score": 3,
                     "evidence": "comms 36 dB above"}]}]})
        assert c.get(f"/api/projects/{pid}/moments").json()["stale"] is True
        again = c.post(f"/api/projects/{pid}/moments/build").json()
        assert not again["stale"]
        top = again["moments"][0]
        assert top["status"] == "confirmed" and top["override"]["title"] == "Retake"
        assert any(b["factor"] == "comms" for b in top["entertainment"]["breakdown"])
        assert "loud comms" in top["title"]
        assert c.get(f"/api/projects/{pid}/composition").json() == before

    # a project from before F1/F2 (no analysis): builds to nothing, with a note
    with session_scope() as s:
        p = services.create_project(s, "old")
        from studio.db.models import AssetStatus, MediaAsset
        a = MediaAsset(project_id=p.id, original_filename="x.mp4", status=AssetStatus.ready,
                       duration_ms=9000, width=640, height=360, cfr_fps=30)
        s.add(a)
        s.commit()
        compose.save_composition(s, p, compose.default_composition(p, a, s))
        old = p.id
    with TestClient(create_app()) as c:
        o = c.post(f"/api/projects/{old}/moments/build").json()
        assert o["moments"] == [] and "your POV: HUD not read yet" in o["notes"]


def test_typed_captions_are_not_reactions():
    typed = [seg("c", 0, 14000, "Literally trash, no way")]
    assert build(captions=typed, transcript=False)[0] == []
    [c], _ = build(incidents([ob("r", 9000, "round_end", DEFENDERS)]), captions=typed,
                   transcript=False)
    assert c.clip["in_ms"] == 5000  # not stretched to the typed line
