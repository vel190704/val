"""F7: proposals bundle the story, POV, memes, audio, transition and title for a moment."""

from studio.schema import Composition
from studio.schema.hooks import Hooks


def _project(s, *, clip=(0, 30000)):
    from studio import compose, services
    from studio.analysis import store
    from studio.analysis.events import Obs
    from studio.db.models import AssetStatus, LibraryItem, MediaAsset

    p = services.create_project(s, "f7")
    m = MediaAsset(project_id=p.id, original_filename="a.mp4", status=AssetStatus.ready,
                   duration_ms=40000, width=1280, height=720, cfr_fps=60)
    s.add(m)
    s.commit()
    c = compose.default_composition(p, m, s, *clip)
    compose.save_composition(s, p, c)
    obs = [Obs(2000, 3000, "spike", {"state": "planted"}, 0.9, "observed",
               {"texts": ["SPIKE PLANTED"], "frames": 4}),
           Obs(19000, 21000, "callout_banner", {"text": "clutch"}, 0.9, "observed",
               {"texts": ["CLUTCH"], "frames": 4}),
           Obs(20000, 22000, "round_end", {"result": "win"}, 0.9, "observed",
               {"texts": ["ROUND WON"], "frames": 4})]
    store.save_run(s, m, "hud_text", 1, {}, "k1", obs, {})
    s.add(LibraryItem(kind="meme_image", name="goat", original_filename="goat.png",
                      path="library/goat.png", tags="goat", licence="CC0", width=400,
                      height=400, transparent=True))
    s.add(LibraryItem(kind="music", name="anthem", original_filename="a.mp3",
                      path="library/a.mp3", tags="", licence="CC BY 4.0",
                      attribution="Someone", bpm=120, beat_offset_ms=100, mood_auto="hype"))
    s.add(LibraryItem(kind="sfx", name="horn", original_filename="h.wav", path="library/h.wav",
                      tags="clutch", licence="own work", duration_ms=1200))
    s.commit()
    return p.id


def test_a_proposal_bundles_every_part_with_reasons(storage):
    from fastapi.testclient import TestClient

    from studio.api.main import create_app
    from studio.db.session import session_scope

    with session_scope() as s:
        pid = _project(s)
    with TestClient(create_app()) as cl:
        before = cl.get(f"/api/projects/{pid}/composition").json()
        r = cl.post(f"/api/projects/{pid}/proposals").json()
        assert cl.get(f"/api/projects/{pid}/composition").json() == before  # read-only
    p = r["proposals"][0]
    kinds = {i["kind"]: i for i in p["items"]}
    assert {"hooks", "meme", "music", "sfx", "transition", "title"} <= set(kinds), kinds.keys()
    assert kinds["title"]["data"] == {"style": "title_slam", "text": "CLUTCH"}
    co = kinds["callout"]["data"]["overlay"]  # G3: at the moment the banner was on screen
    assert co["text"] == "CLUTCH" and co["start_ms"] == 19000 - p["in_ms"] and co["evidence_ids"]
    assert kinds["zoom"]["default_on"] is False and kinds["zoom"]["data"]["overlay"]["center"]
    assert kinds["transition"]["data"]["style"] == "zoom"
    assert "CC BY 4.0" in " ".join(kinds["music"]["warnings"])
    assert all(i["reasons"] for i in p["items"])
    assert p["mood"] == "hype" and p["event_confidence"] is not None
    # everything is timed on the proposal's clip and valid there
    a, b = p["in_ms"], p["out_ms"]
    Hooks.model_validate(kinds["hooks"]["data"]["hooks"]).check_within(b - a)
    mm = kinds["meme"]["data"]["suggestion"]
    assert 0 <= mm["start_ms"] < mm["end_ms"] <= b - a
    sx = kinds["sfx"]["data"]["suggestion"]["data"]
    assert 0 <= sx["start_ms"] < b - a
    # no captions were made up
    assert p["captions"]["state"] == "none" and p["captions"]["lines"] == []
    assert any("reaction" in u for u in p["uncertainty"])
    if (a, b) != (before["clip"]["in_ms"], before["clip"]["out_ms"]):
        assert kinds["clip"]["data"] == {"in_ms": a, "out_ms": b}
        assert kinds["meme"]["needs_clip"] and kinds["hooks"]["needs_clip"]


def test_titles_only_come_from_banners_on_screen():
    from studio import proposal
    from studio.analysis import context as cx
    from tests.test_memes import cand, fact, ref

    seen = cx.describe(*cand([fact("callout_banner", {"text": "ace"}, 3000)]))
    assert proposal._title(seen)[0] == "ACE"
    inferred = cx.describe(*cand([fact("round_end", {"result": "loss"}, 3000)],
                                 [ref("caption", "laughter", 3400, ["haha"])]))
    text, why, _ = proposal._title(inferred)
    assert text is None and "no banner" in why


def test_proposal_on_the_same_clip_needs_no_clip_item(storage):
    from studio import compose, proposal, story
    from studio.analysis import context as cx
    from studio.db.session import session_scope
    from tests.test_memes import cand, fact

    with session_scope() as s:
        pid = _project(s, clip=(0, 8000))
        from studio import services

        c = compose.get_composition(services.get_project(s, pid))
    x, incs = cand([fact("callout_banner", {"text": "clutch"}, 3000)], start=0, end=8000)
    x["clip"] = {"in_ms": 0, "out_ms": 8000, "edges": []}
    ctx = cx.describe(x, incs)
    assert story.plan(x, ctx, main_duration_ms=40000, comms_scanned=False,
                      transcript=False).in_ms == 0
    p = proposal.build(x, ctx, incs, c, main_duration_ms=40000, families={}, pov_for=None,
                       meme_lib=[], music_lib=[], sfx_lib=[], used_recently={},
                       music_recent={})
    assert all(i.kind != "clip" for i in p.items)
    assert not any(i.needs_clip for i in p.items if i.kind in ("hooks", "pov"))
    Composition.model_validate({**c.model_dump(mode="json"),
                                "hooks": p.items[0].data["hooks"]})


def _rec(sync="sure", key=1.0, own_ms=20000, kind="personal"):
    ev = {"personal": [], "unique": [], "shared": []}
    ev[kind] = [{"kind": "killfeed", "main_ms": own_ms, "text": "a kill on its own HUD"}]
    return {"povs": [{"source_id": "me", "role": "my_pov", "label": "your POV",
                      "evidence": {"personal": [], "unique": [], "shared": []}},
                     {"source_id": "mate", "role": "teammate_pov", "label": "the teammate POV",
                      "sync": sync, "coverage": {"key": key}, "usefulness": {"score": 50},
                      "evidence": ev}]}


def test_the_replay_switches_angle_only_when_the_other_pov_adds_something_and_is_synced():
    from studio.proposal import alt_angle

    r, why = alt_angle(_rec(), 20500)
    assert r["source_id"] == "mate" and "its own HUD" in why and "sync verified" in why
    assert alt_angle(_rec(kind="shared"), 20500)[0] is None  # seen by both: redundant
    r, why = alt_angle(_rec(sync="unsure"), 20500)
    assert r is None and "isn't verified" in why
    assert alt_angle(_rec(key=0.6), 20500)[0] is None
    assert alt_angle(_rec(own_ms=10000), 20500)[0] is None  # not near the payoff
    assert "one recording" in alt_angle(None, 20500)[1]


def test_callout_overlays_validate():
    import pydantic
    import pytest as _pt

    base = {"project": {"id": "p"}, "sources": [{"id": "s", "path": "a.mkv"}],
            "clip": {"source_id": "s", "in_ms": 0, "out_ms": 5000}}
    ok = {"type": "callout", "id": "c", "start_ms": 1000, "end_ms": 2500, "text": "CLUTCH",
          "evidence_ids": ["o1"]}
    assert Composition.model_validate({**base, "overlays": [ok]}).overlays[0].text == "CLUTCH"
    with _pt.raises(pydantic.ValidationError):
        Composition.model_validate({**base, "overlays": [{**ok, "text": "x" * 25}]})
