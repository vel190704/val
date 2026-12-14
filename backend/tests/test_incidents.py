"""F2: incidents from the observations of every POV, on the main recording's clock."""

import pytest

from studio.analysis import incidents as inc
from studio.analysis.incidents import Source

MAIN = Source("s_main", "m_main", "your POV", 0, 60000, True)
MATE = Source("s_mate", "m_mate", "teammate POV", -333, 60000, True)  # mate time = main - 333


def ob(id_, t, kind, value, conf=0.9, end=None, basis="observed", texts=None, verdict="none",
       corrected=None):
    return {"id": id_, "t_ms": t, "end_ms": end if end is not None else t + 1000, "kind": kind,
            "value": value, "confidence": conf, "basis": basis,
            "evidence": {"texts": texts or [str(value)], "frames": 2}, "verdict": verdict,
            "corrected": corrected}


def build(main_obs, mate_obs=None, highlights=None, transcript=None, roster=None,
          sources=None):
    srcs = sources or [MAIN, MATE]
    obs = {"m_main": main_obs, "m_mate": mate_obs or []}
    return inc.build(srcs, obs, highlights or {}, transcript, 0, roster or [])


DEFENDERS = {"winner": "defenders"}


# ---------- clock ----------


def test_teammate_times_move_onto_the_main_clock():
    [i] = build([], [ob("a", 9667, "round_end", DEFENDERS)])
    e = i.evidence[0]
    assert (e.recording_ms, e.main_ms, e.source_id, e.media_id) == (9667, 10000, "s_mate",
                                                                    "m_mate")
    later = Source("s_mate", "m_mate", "teammate POV", 2000, 60000, True)
    [j] = build([], [ob("a", 12000, "round_end", DEFENDERS)], sources=[MAIN, later])
    assert j.evidence[0].main_ms == 10000


# ---------- merging + confidence ----------


def test_one_banner_in_two_povs_is_one_fact_with_both_pieces_of_evidence():
    [i] = build([ob("a", 10000, "round_end", DEFENDERS, texts=["DEFENDERS WON"])],
                [ob("b", 9700, "round_end", DEFENDERS, texts=["DEFEND ERSWON"])])
    [f] = [f for f in i.facts if f.kind == "round_end"]
    assert set(f.evidence_ids) == {"a", "b"} and set(f.povs) == {"your POV", "teammate POV"}
    assert {r for e in i.evidence for r in e.raw} == {"DEFENDERS WON", "DEFEND ERSWON"}


def test_a_second_pov_is_partial_support_not_an_independent_confirmation():
    assert inc.combine({"a": 0.9, "b": 0.9}) == pytest.approx(0.927)
    assert inc.combine({"a": 0.9}) == 0.9
    assert inc.combine({"a": 0.9, "b": 0.9}) < 1 - (0.1 * 0.1)  # what independence would say
    [i] = build([ob("a", 10000, "round_end", DEFENDERS)],
                [ob("b", 10000, "round_end", DEFENDERS)])
    assert i.confidence == pytest.approx(0.927)


def test_repeated_readings_in_one_pov_do_not_add_up():
    [i] = build([ob("a", 10000, "spike", {"state": "defused"}),
                 ob("b", 10500, "spike", {"state": "defused"})], [])
    [f] = [f for f in i.facts if f.kind == "spike"]
    assert f.confidence == 0.9 and set(f.evidence_ids) == {"a", "b"}


def test_personal_hud_is_never_merged_across_povs():
    [i] = build([ob("a", 10000, "health_drop", {"from": 100, "to": 40}, basis="interpreted"),
                 ob("k", 10000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})],
                [ob("b", 10000, "health_drop", {"from": 100, "to": 40}, basis="interpreted")])
    assert len([f for f in i.facts if f.kind == "health_drop"]) == 2


def test_fuzzy_killfeed_rows_from_two_povs_merge():
    [i] = build([ob("a", 5000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})],
                [ob("b", 4800, "killfeed_entry", {"names_text": ["Alpha", "Brav0"]})])
    assert len([f for f in i.facts if f.kind == "killfeed_entry"]) == 1


# ---------- verdicts ----------


def test_rejected_evidence_is_left_out_and_confirmed_is_certain():
    assert build([ob("a", 10000, "round_end", DEFENDERS, verdict="rejected")]) == []
    [i] = build([ob("a", 10000, "round_end", DEFENDERS, conf=0.6, verdict="confirmed")])
    assert i.confidence == 1.0 and i.evidence[0].verdict == "confirmed"


def test_a_correction_replaces_the_value_but_keeps_the_raw_text():
    [i] = build([ob("a", 10000, "player_action", {"action": "defusing", "name_text": "P1ayer"},
                    texts=["atP1ayer DEFUSING"], verdict="corrected",
                    corrected={"name_text": "Player"})])
    e = i.evidence[0]
    assert e.value["name_text"] == "Player" and e.raw == ["atP1ayer DEFUSING"]


# ---------- grouping ----------


def test_close_events_group_and_a_buy_phase_starts_a_new_round():
    main = [ob("d", 1000, "player_action", {"action": "defusing", "name_text": "X"}, end=6000),
            ob("s", 9000, "spike", {"state": "defused"}),
            ob("r", 9500, "round_end", DEFENDERS, end=12000),
            ob("buy", 14000, "phase", {"phase": "buy"}),
            ob("k", 16000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})]
    a, b = build(main)
    assert {f.kind for f in a.facts} >= {"player_action", "spike", "round_end"}
    assert [f.kind for f in b.facts] == ["killfeed_entry"]
    gap = build([ob("k1", 1000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]}),
                 ob("k2", 9000, "killfeed_entry", {"names_text": ["Delta", "Echo"]})])
    assert len(gap) == 2


def test_context_attaches_but_never_makes_an_incident():
    assert build([ob("l", 1000, "location", {"name_text": "B Site"}),
                  ob("c", 2000, "scene_cut", {"diff": 60}),
                  ob("h", 2000, "health", {"hp": 80}),
                  ob("y", 2000, "spike", {"state": "carrying"})]) == []
    [i] = build([ob("l", 1000, "location", {"name_text": "B Site"}),
                 ob("k", 1500, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})])
    assert any(s["text"] == "Minimap callout: B Site" for s in i.summary)


def test_comms_and_speech_attach_as_reactions():
    hl = {"m_main": [{"t_ms": 12000, "score": 3, "signals": [
        {"t_ms": 12000, "kind": "comms_spike", "score": 3, "evidence": "voice +9 dB"},
        {"t_ms": 11000, "kind": "killfeed", "score": 2, "evidence": "pixels"}]}]}
    tr = [{"id": "c1", "start_ms": 11500, "end_ms": 12500, "text": "no way", "uncertain": False}]
    [i] = build([ob("r", 9500, "round_end", DEFENDERS, end=11000)], highlights=hl,
                transcript=tr)
    kinds = {e.kind for e in i.evidence}
    assert {"comms_spike", "speech"} <= kinds and "killfeed" not in kinds
    assert i.clip["out_ms"] >= 13000 and "reaction" in i.clip["reason"]


def test_comms_alone_are_a_low_confidence_incident():
    hl = {"m_main": [{"t_ms": 5000, "score": 1, "signals": [
        {"t_ms": 5000, "kind": "comms_spike", "score": 1, "evidence": "voice +6 dB"}]}]}
    [i] = build([], highlights=hl)
    assert i.kind == "comms" and i.confidence < 0.6


# ---------- contradictions ----------


def test_different_winners_are_a_contradiction_that_lowers_confidence():
    [i] = build([ob("a", 10000, "round_end", DEFENDERS)],
                [ob("b", 10000, "round_end", {"winner": "attackers"})])
    assert [c["kind"] for c in i.contradictions] == ["round_winner"]
    assert set(i.contradictions[0]["evidence_ids"]) == {"a", "b"}
    assert i.basis == "uncertain" and i.confidence < 0.6


def test_defused_and_detonated_contradict():
    [i] = build([ob("a", 10000, "spike", {"state": "defused"}),
                 ob("b", 11000, "spike", {"state": "detonated"})])
    assert any(c["kind"] == "spike" for c in i.contradictions)


def test_a_banner_missing_from_an_analysed_pov_is_noted_not_fatal():
    [i] = build([ob("a", 10000, "round_end", DEFENDERS)], [])
    [c] = i.contradictions
    assert c["kind"] == "missing_in_pov" and c["minor"] and "teammate POV" in c["message"]
    assert i.basis == "observed" and i.confidence == pytest.approx(0.81)
    # not analysed, or the teammate's recording doesn't cover that moment: no note
    unread = Source("s_mate", "m_mate", "teammate POV", -333, 60000, False)
    assert build([ob("a", 10000, "round_end", DEFENDERS)], sources=[MAIN, unread])[0] \
        .contradictions == []
    short = Source("s_mate", "m_mate", "teammate POV", -333, 5000, True)
    assert build([ob("a", 10000, "round_end", DEFENDERS)], sources=[MAIN, short])[0] \
        .contradictions == []


# ---------- words ----------


def test_summaries_never_say_who_killed_whom():
    [i] = build([ob("k", 1000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})])
    text = " ".join(s["text"] for s in i.summary).lower()
    assert "killfeed showed alpha · bravo" in text
    assert not any(w in text for w in ("kill", "killed", "eliminated", "because")) or \
        text.count("kill") == text.count("killfeed")
    assert all(s["evidence_ids"] for s in i.summary)


def test_names_are_as_read_with_a_roster_hint():
    roster = [("p1", "PlayerOne#123")]
    [i] = build([ob("d", 1000, "player_action", {"action": "defusing",
                                                 "name_text": "PlayerOne"})], roster=roster)
    line = i.summary[0]["text"]
    assert "“PlayerOne” defusing" in line and "possibly PlayerOne#123" in line


def test_inferred_only_incidents_are_marked_inferred():
    [i] = build([ob("h", 1000, "health_drop", {"from": 100, "to": 30}, conf=0.7,
                    basis="interpreted")])
    assert i.basis == "inferred" and i.confidence == pytest.approx(0.7)  # discounted once
    assert "inferred" in i.summary[0]["text"]


# ---------- clip ----------


def test_clip_has_lead_up_and_stays_inside_the_recording():
    [i] = build([ob("s", 9000, "spike", {"state": "defused"}, end=10000)])
    assert i.clip["in_ms"] == 4000 and i.clip["out_ms"] == 12000
    [j] = build([ob("s", 1000, "spike", {"state": "defused"}, end=59500)])
    assert j.clip["in_ms"] == 0 and j.clip["out_ms"] == 60000
    [k] = build([ob("s", 3000, "spike", {"state": "defused"}, end=3000)])
    assert (k.clip["in_ms"], k.clip["out_ms"]) == (0, 6000)  # minimum length


def test_signature_changes_with_offsets_and_runs():
    a = inc.signature([MAIN, MATE], {"m_main": "r1"}, None, [])
    moved = Source("s_mate", "m_mate", "teammate POV", -300, 60000, True)
    assert a != inc.signature([MAIN, moved], {"m_main": "r1"}, None, [])
    assert a != inc.signature([MAIN, MATE], {"m_main": "r2"}, None, [])


# ---------- API: build, review, rebuild keeps the creator's verdicts ----------


def _project_with_two_povs():
    from studio import compose, services
    from studio.analysis import store
    from studio.analysis.events import Obs
    from studio.db.models import AssetStatus, MediaAsset
    from studio.db.session import session_scope

    with session_scope() as s:
        p = services.create_project(s, "f2")
        main = MediaAsset(project_id=p.id, original_filename="a.mp4", status=AssetStatus.ready,
                          duration_ms=30000, width=1280, height=720, cfr_fps=60)
        mate = MediaAsset(project_id=p.id, original_filename="b.mp4", status=AssetStatus.ready,
                          duration_ms=30000, width=1280, height=720, cfr_fps=60)
        s.add(main)
        s.add(mate)
        s.commit()
        c = compose.default_composition(p, main, s, 0, 20000)
        doc = c.model_dump(mode="json")
        doc["sources"].append({"id": "pov2", "media_id": mate.id, "role": "teammate_pov",
                               "sync_offset_ms": -333})
        c = type(c).model_validate(doc)
        compose.save_composition(s, p, c)
        won = Obs(10000, 12000, "round_end", {"winner": "defenders"}, 0.9, "observed",
                  {"texts": ["DEFENDERS WON"], "frames": 4})
        kf = Obs(1000, 2000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]}, 0.8,
                 "observed", {"texts": ["Alpha Bravo"], "frames": 3})
        store.save_run(s, main, "hud_text", 1, {}, "k1", [won, kf], {})
        mate_won = Obs(9667, 11667, "round_end", {"winner": "defenders"}, 0.85, "observed",
                       {"texts": ["DEFEND ERSWON"], "frames": 4})
        store.save_run(s, mate, "hud_text", 1, {}, "k2", [mate_won], {})
        s.commit()
        return p.id, main.id, mate.id


def test_incidents_through_the_api(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app

    pid, main_id, mate_id = _project_with_two_povs()
    with TestClient(create_app()) as c:
        assert c.get(f"/api/projects/{pid}/incidents").json()["incidents"] == []
        out = c.post(f"/api/projects/{pid}/incidents/build").json()
        assert not out["stale"] and [x["label"] for x in out["sources"]] == ["your POV",
                                                                             "teammate POV"]
        kf, won = out["incidents"]
        assert won["kind"] == "round_end" and won["confidence"] == pytest.approx(0.9 + 0.3 * 0.1
                                                                                 * 0.85, abs=1e-3)
        raw = {r for e in won["evidence"] for r in e["raw"]}
        assert raw == {"DEFENDERS WON", "DEFEND ERSWON"}
        assert {e["media_id"] for e in won["evidence"]} == {main_id, mate_id}
        mate_ev = next(e for e in won["evidence"] if e["media_id"] == mate_id)
        assert (mate_ev["recording_ms"], mate_ev["main_ms"]) == (9667, 10000)

        # review
        assert c.patch(f"/api/incidents/{won['id']}", json={"status": "maybe"}).status_code == 422
        assert c.patch(f"/api/incidents/{won['id']}",
                       json={"override": {"clip": {"in_ms": 5, "out_ms": 1}}}).status_code == 422
        r = c.patch(f"/api/incidents/{won['id']}",
                    json={"status": "confirmed",
                          "override": {"title": "Retake", "clip": {"in_ms": 6000,
                                                                   "out_ms": 14000}}}).json()
        assert r["status"] == "confirmed" and r["override"]["title"] == "Retake"
        assert c.patch(f"/api/incidents/{kf['id']}", json={"status": "rejected"}).status_code \
            == 200

        # a rejected observation changes the evidence: stale until rebuilt, verdicts carried over
        obs = c.get(f"/api/media/{main_id}/observations").json()["observations"]
        kf_obs = next(o for o in obs if o["kind"] == "killfeed_entry")
        c.patch(f"/api/observations/{kf_obs['id']}", json={"verdict": "rejected"})
        assert c.get(f"/api/projects/{pid}/incidents").json()["stale"] is True
        again = c.post(f"/api/projects/{pid}/incidents/build").json()
        assert not again["stale"]
        [w2] = again["incidents"]  # the killfeed incident is gone with its evidence
        assert w2["status"] == "confirmed" and w2["override"]["title"] == "Retake"
        assert c.get(f"/api/projects/{pid}/composition").json()["clip"]["in_ms"] == 0  # untouched


def test_killfeed_rows_with_different_names_stay_apart():
    [i] = build([ob("a", 5000, "killfeed_entry", {"names_text": ["Alpha", "Bravo"]})],
                [ob("b", 5000, "killfeed_entry", {"names_text": ["Alpha", "Zulu"]}),
                 ob("c", 5200, "killfeed_entry", {"names_text": ["Charlie", "Delta"]})])
    assert len([f for f in i.facts if f.kind == "killfeed_entry"]) == 3
    [j] = build([ob("a", 1000, "killfeed_entry", {"names_text": ["Maverik", "Quinlam"]})],
                [ob("b", 1300, "killfeed_entry", {"names_text": ["Maverick", "Quinlan"]})])
    assert len([f for f in j.facts if f.kind == "killfeed_entry"]) == 1
