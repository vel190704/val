"""G4: multi-turn editing with the assistant (history + item references, turns, session undo)."""

from __future__ import annotations

import json
import shutil

import pytest

from studio import assistant as asst
from studio import conversation as conv
from studio.db.models import AssistTurn
from tests.test_assistant import Scripted, _doc, _run_all, client  # noqa: F401

MEME = {"id": "ai_meme_1", "kind": "meme", "start_ms": 1000, "end_ms": 2000, "asset_id": "lib1",
        "x": 0.5, "y": 0.3}


def _turn(n, status, patch=(), changes=(), kept=None, brief="b", summary="s"):
    return AssistTurn(project_id="p", session_id="x", n=n, brief=brief, status=status,
                      patch=list(patch), changes=list(changes), kept=kept, summary=summary)


def test_added_by_turn_counts_only_kept_operations_of_accepted_turns():
    add = {"op": "add", "path": "/overlays/-", "value": MEME}
    add2 = {"op": "add", "path": "/hooks/replays/-", "value": {"id": "ai_rep", "from_ms": 1}}
    ts = [_turn(1, "accepted", [add]),
          _turn(2, "partial", [add, add2], kept=[1]),
          _turn(3, "rejected", [{"op": "add", "path": "/overlays/-",
                                 "value": dict(MEME, id="nope")}])]
    assert conv.added_by_turn(ts) == {"ai_meme_1": 1, "ai_rep": 2}


def test_items_index_points_at_current_positions_and_names_the_turn():
    d = _doc()
    d["overlays"] = [{"id": "dlg", "kind": "dialogue", "start_ms": 0, "end_ms": 900,
                      "text": "no way he hit that"}, MEME]
    d["hooks"]["freeze_frames"] = [{"id": "fz", "at_ms": 1400, "hold_ms": 800}]
    items = conv.items_index(d, {"ai_meme_1": 2})
    by = {i["id"]: i for i in items if "id" in i}
    assert by["ai_meme_1"]["path"] == "/overlays/1" and by["ai_meme_1"]["added_in_turn"] == 2
    assert by["ai_meme_1"]["asset_id"] == "lib1"
    assert by["dlg"]["label"].startswith("no way") and "added_in_turn" not in by["dlg"]
    assert by["fz"] == {"path": "/hooks/freeze_frames/0", "id": "fz", "kind": "freeze_frame",
                        "at_ms": 1400, "hold_ms": 800}
    assert by["vc"]["path"] == "/audio/tracks/0"


def test_history_says_what_was_kept_left_out_and_rejected():
    ts = [_turn(1, "partial", changes=["add meme", "add sfx"], kept=[0], brief="add a meme"),
          _turn(2, "rejected", changes=["add replay"]),
          _turn(3, "failed", summary=""),
          _turn(4, "pending")]
    ts[2].error = "no valid proposal"
    h = conv.history_for_prompt(ts)
    assert [x["turn"] for x in h] == [1, 2, 3]  # the pending one is the brief being asked
    assert h[0]["kept_changes"] == ["add meme"] and h[0]["left_out_changes"] == ["add sfx"]
    assert h[1]["rejected_changes"] == ["add replay"] and h[2]["error"].startswith("no valid")
    many = [_turn(n, "accepted", changes=["x"]) for n in range(1, 13)]
    h = conv.history_for_prompt(many)
    assert h[0] == {"note": "4 earlier turns omitted"} and h[1]["turn"] == 5


def test_prompt_carries_history_and_items_and_the_reference_rule():
    m = asst.build_user_message(_doc(), "make it smaller", [], [],
                                history=[{"turn": 1, "brief": "add a meme"}],
                                items=[{"path": "/overlays/0", "id": "ai_meme_1",
                                        "added_in_turn": 1}])
    assert m.index("Earlier turns") < m.index("Creator's brief")
    assert '"added_in_turn":1' in m and "make it smaller" in m
    assert "Resolve \"that\"" in asst.SYSTEM
    plain = asst.build_user_message(_doc(), "x", [], [])
    assert "Earlier turns" not in plain and "items (" not in plain


@pytest.mark.ffmpeg
def test_conversation_turns_accept_reject_and_undo_session(client, fixture_path):  # noqa: F811
    src = client.clips / "match.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "chat"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    _run_all()
    client.post(f"/api/projects/{pid}/composition/init",
                json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000})
    before = client.get(f"/api/projects/{pid}/composition").json()
    assert client.get(f"/api/projects/{pid}/assist/session").json()["turns"] == []

    freeze = {"op": "add", "path": "/hooks/freeze_frames/-",
              "value": {"id": "ai_freeze_1", "at_ms": 1400, "hold_ms": 1000}}
    longer = {"op": "replace", "path": "/hooks/freeze_frames/0/hold_ms", "value": 1500}
    loop = {"op": "replace", "path": "/hooks/loop_ending/enabled", "value": True}
    prov = Scripted(json.dumps({"summary": "Freeze at 1.4 s.", "patch": [freeze]}),
                    json.dumps({"summary": "Held it longer.", "patch": [longer, loop]}),
                    json.dumps({"summary": "Loop.", "patch": [loop]}))
    asst.set_provider(prov)

    # turn 1: propose + accept
    j1 = client.post(f"/api/projects/{pid}/assist", json={"brief": "add a freeze"}).json()
    _run_all()
    sess = client.get(f"/api/projects/{pid}/assist/session").json()
    t1 = sess["turns"][0]
    assert t1["status"] == "proposed" and t1["job_id"] == j1["id"] and not sess["can_undo"]
    assert "Earlier turns" not in prov.prompts[0][1]
    ok = client.post(f"/api/projects/{pid}/composition/patch",
                     json={"patch": t1["patch"], "base_hash": t1["base_hash"],
                           "turn_id": t1["id"]})
    assert ok.status_code == 200, ok.text
    again = client.post(f"/api/projects/{pid}/composition/patch",
                        json={"patch": t1["patch"], "turn_id": t1["id"]})
    assert again.status_code == 409  # a turn is accepted once

    # turn 2 refers to "it": the prompt has the history and the freeze added in turn 1
    client.post(f"/api/projects/{pid}/assist", json={"brief": "hold it longer"})
    _run_all()
    user2 = prov.prompts[1][1]
    assert '"brief": "add a freeze"' in user2 and '"outcome": "accepted"' in user2
    assert '"id":"ai_freeze_1"' in user2 and '"added_in_turn":1' in user2
    t2 = client.get(f"/api/projects/{pid}/assist/session").json()["turns"][1]
    assert t2["n"] == 2 and len(t2["changes"]) == 2
    part = client.post(f"/api/projects/{pid}/composition/patch",
                       json={"patch": t2["patch"], "base_hash": t2["base_hash"], "keep": [0],
                             "turn_id": t2["id"]}).json()
    assert part["hooks"]["freeze_frames"][0]["hold_ms"] == 1500
    assert part["hooks"]["loop_ending"]["enabled"] == before["hooks"]["loop_ending"]["enabled"]

    # turn 3: rejected, and the next prompt says so
    client.post(f"/api/projects/{pid}/assist", json={"brief": "make it loop"})
    _run_all()
    sess = client.get(f"/api/projects/{pid}/assist/session").json()
    t3 = sess["turns"][2]
    assert client.patch(f"/api/assist/turns/{t3['id']}",
                        json={"status": "rejected"}).json()["status"] == "rejected"
    assert client.patch(f"/api/assist/turns/{t3['id']}",
                        json={"status": "rejected"}).status_code == 409
    sess = client.get(f"/api/projects/{pid}/assist/session").json()
    assert [t["status"] for t in sess["turns"]] == ["accepted", "partial", "rejected"]
    assert sess["can_undo"]
    hist = conv.history_for_prompt([AssistTurn(**{k: v for k, v in t.items()
                                                  if k in ("n", "brief", "status", "changes",
                                                           "kept", "summary")},
                                               project_id=pid, session_id=sess["id"])
                                    for t in sess["turns"]])
    assert hist[1]["left_out_changes"][0].startswith("change /hooks/loop_ending")

    # undo the whole session: back to before turn 1, turns marked undone, versions kept
    vs = client.get(f"/api/projects/{pid}/versions").json()
    assert any(v["label"] == "before AI session" for v in vs)
    undone = client.post(f"/api/assist/sessions/{sess['id']}/undo")
    assert undone.status_code == 200, undone.text
    assert undone.json()["hooks"]["freeze_frames"] == []
    sess = client.get(f"/api/projects/{pid}/assist/session").json()
    assert sess["undone"] and not sess["can_undo"]
    assert [t["status"] for t in sess["turns"]] == ["undone", "undone", "rejected"]
    assert client.post(f"/api/assist/sessions/{sess['id']}/undo").status_code == 409

    # the next brief starts a fresh conversation (no history from the undone one)
    asst.set_provider(Scripted(json.dumps({"summary": "ok", "patch": []})))
    client.post(f"/api/projects/{pid}/assist", json={"brief": "anything else?"})
    _run_all()
    new = client.get(f"/api/projects/{pid}/assist/session").json()
    assert new["id"] != sess["id"] and [t["n"] for t in new["turns"]] == [1]


@pytest.mark.ffmpeg
def test_a_new_brief_supersedes_an_undecided_one_and_failures_are_kept(client, fixture_path):  # noqa: F811
    src = client.clips / "match.mkv"
    shutil.copyfile(fixture_path("cfr_720p30_2a.mkv"), src)
    pid = client.post("/api/projects", json={"title": "chat"}).json()["id"]
    m = client.post(f"/api/projects/{pid}/media/local", json={"path": str(src)}).json()
    _run_all()
    client.post(f"/api/projects/{pid}/composition/init",
                json={"media_id": m["id"], "in_ms": 0, "out_ms": 3000})
    asst.set_provider(Scripted(json.dumps({"summary": "a", "patch": []}), "junk", "junk"))
    client.post(f"/api/projects/{pid}/assist", json={"brief": "first idea"})
    _run_all()
    client.post(f"/api/projects/{pid}/assist", json={"brief": "second idea"})
    _run_all()
    ts = client.get(f"/api/projects/{pid}/assist/session").json()["turns"]
    assert [t["status"] for t in ts] == ["superseded", "failed"]
    assert "JSON object" in ts[1]["error"]
    fresh = client.post(f"/api/projects/{pid}/assist/sessions").json()
    assert fresh["turns"] == [] and fresh["id"] != ts[0]["id"]
