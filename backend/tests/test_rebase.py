"""E2: changing the clip rebases every clip-timeline item. The cases file is shared with the TS
mirror (packages/composition/src/rebase.ts); regenerate with STUDIO_UPDATE_GOLDENS=1."""

import json
import os
from pathlib import Path

from studio.rebase import rebase_clip
from studio.schema.project import Composition

CASES = Path(__file__).resolve().parents[2] / "packages/composition/src/rebase.cases.json"


def doc() -> dict:
    return Composition.model_validate({
        "project": {"id": "p"},
        "sources": [{"id": "s", "path": "a.mkv"},
                    {"id": "t", "path": "b.mkv", "role": "teammate_pov", "sync_offset_ms": -333}],
        "clip": {"source_id": "s", "in_ms": 1000, "out_ms": 11000},
        "captions": {"enabled": True, "segments": [
            {"id": "c0", "start_ms": 0, "end_ms": 900, "text": "early bit",
             "words": [{"w": "early", "s": 0, "e": 400}, {"w": "bit", "s": 450, "e": 900}]},
            {"id": "c1", "start_ms": 200, "end_ms": 1500, "text": "oh no way",
             "words": [{"w": "oh", "s": 200, "e": 300}, {"w": "no", "s": 700, "e": 900},
                       {"w": "way", "s": 1000, "e": 1500, "emph": True}]},
            {"id": "c2", "start_ms": 4000, "end_ms": 5000, "text": "Static title", "words": []},
            {"id": "c3", "start_ms": 9500, "end_ms": 10000, "text": "last",
             "words": [{"w": "last", "s": 9500, "e": 10000}]}]},
        "overlays": [
            {"type": "meme", "id": "m1", "start_ms": 4000, "end_ms": 9800, "path": "m.png"},
            {"type": "sfx", "id": "x1", "start_ms": 100, "end_ms": 600, "path": "s.wav"},
            {"type": "chat_card", "id": "k1", "start_ms": 2000, "end_ms": 4000,
             "sender_username": "Jett", "message": "nice"},
            {"type": "zoom_punch", "id": "z1", "start_ms": 6000, "end_ms": 6400},
            {"type": "blur_box", "id": "b1", "start_ms": 0, "end_ms": 10000,
             "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.1}],
        "hooks": {"cold_open": {"from_ms": 7000, "to_ms": 8500},
                  "freeze_frames": [{"id": "f1", "at_ms": 300}, {"id": "f2", "at_ms": 5000}],
                  "replays": [{"id": "r1", "from_ms": 3000, "to_ms": 4000}],
                  "speed_ramps": [{"id": "s1", "from_ms": 100, "to_ms": 1200, "speed": 0.5}]},
        "variants": [{"id": "v1", "name": "Freeze", "hooks": {
            "freeze_frames": [{"id": "vf", "at_ms": 8000}]}},
            {"id": "v2", "name": "Teammate", "hooks": {},  # F7: own POV cuts, memes, music
             "layout": {"pov_cuts": [{"id": "vc", "at_ms": 4000, "source_id": "t"},
                                     {"id": "vd", "at_ms": 7000, "source_id": "s"}]},
             "memes": [{"type": "meme", "id": "vm", "start_ms": 200, "end_ms": 1200,
                        "path": "v.png"}],
             "music_mode": "set", "music": {"path": "v.m4a", "start_ms": 100, "end_ms": 1400,
                                            "drops": [{"start_ms": 8000, "end_ms": 9900}]}}],
        "audio": {"tracks": [
            {"id": "a1", "source_id": "s", "stream_index": 1},
            {"id": "n1", "kind": "narration", "path": "n.wav", "start_ms": 200},
            {"id": "n2", "kind": "sfx", "path": "s.wav", "start_ms": 3000}],
            "music": {"path": "music.m4a", "start_ms": 0, "source_offset_ms": 2000,
                      "end_ms": 9600,
                      "bpm": 120, "beat_offset_ms": 250,
                      "drops": [{"start_ms": 100, "end_ms": 700},
                                {"start_ms": 5000, "end_ms": 6000}]}},
        "publish": {"cover_ms": 13000},  # main pass (clip 6000 ms)
    }).model_dump(mode="json")


MOVES = {
    "later_start": (1367, 11000),     # the first project's fix: 367 ms later
    "earlier_start": (500, 11000),    # items move later; nothing lost
    "shorter_end": (1000, 9000),      # same start: only the end clips
    "both": (2000, 9500),
    "past_everything": (10500, 11000),
}


def cuts_doc() -> dict:
    """F4b: your POV 0–5 s, teammate 5–10 s, yours 10–14 s, a second teammate 14–20 s."""
    return Composition.model_validate({
        "project": {"id": "p"},
        "sources": [{"id": "s", "path": "a.mkv"},
                    {"id": "t", "path": "b.mkv", "role": "teammate_pov", "sync_offset_ms": -333},
                    {"id": "u", "path": "c.mkv", "role": "teammate_pov"}],
        "clip": {"source_id": "s", "in_ms": 1000, "out_ms": 21000},
        "layout": {"pov_cuts": [{"id": "c0", "at_ms": 5000, "source_id": "t"},
                                {"id": "c1", "at_ms": 10000, "source_id": "s"},
                                {"id": "c2", "at_ms": 14000, "source_id": "u"}]},
    }).model_dump(mode="json")


CUT_MOVES = {
    "cuts_later_start": (3000, 21000),  # all shift 2 s earlier
    "cuts_earlier_start": (0, 20000),  # all shift 1 s later
    "cuts_start_inside_teammate": (7000, 21000),  # the teammate's cut moves to 0
    "cuts_short_first_piece": (9000, 21000),  # 2 s of teammate left: given to your POV
    "cuts_short_last_piece": (1000, 16000),  # 1 s of the second teammate left: dropped
    "cuts_only_last_left": (16000, 21000),  # the second teammate from 0
}


def compute() -> list[dict]:
    out = []
    for name, (i, o) in MOVES.items():
        got, notes = rebase_clip(doc(), i, o)
        out.append({"name": name, "in_ms": i, "out_ms": o, "doc": doc(), "expect": got,
                    "notes": notes})
    for name, (i, o) in CUT_MOVES.items():
        got, notes = rebase_clip(cuts_doc(), i, o)
        out.append({"name": name, "in_ms": i, "out_ms": o, "doc": cuts_doc(), "expect": got,
                    "notes": notes})
    return out


def test_pov_cuts_move_with_the_clip():
    def cuts(i, o):  # noqa: ANN001, ANN202
        got, notes = rebase_clip(cuts_doc(), i, o)
        Composition.model_validate(got)  # always valid
        return ([(x["at_ms"], x["source_id"]) for x in got["layout"]["pov_cuts"]],
                [(n["id"], n["action"]) for n in notes if n["what"] == "pov_cut"])

    assert cuts(3000, 21000) == ([(3000, "t"), (8000, "s"), (12000, "u")], [])
    assert cuts(0, 20000) == ([(6000, "t"), (11000, "s"), (15000, "u")], [])
    assert cuts(7000, 21000) == ([(0, "t"), (4000, "s"), (8000, "u")], [("c0", "moved")])
    assert cuts(9000, 21000) == ([(6000, "u")], [("c0", "dropped"), ("c1", "dropped")])
    assert cuts(1000, 16000) == ([(5000, "t"), (10000, "s")], [("c2", "dropped")])
    assert cuts(15000, 21000) == ([(0, "u")], [("c0", "dropped"), ("c1", "dropped")])
    assert cuts(16000, 21000) == ([(0, "u")], [("c0", "dropped"), ("c1", "dropped"),
                                               ("c2", "moved")])
    # back and forth is exact while nothing was clipped
    a, _ = rebase_clip(cuts_doc(), 3000, 21000)
    back, notes = rebase_clip(a, 1000, 21000)
    assert back["layout"]["pov_cuts"] == cuts_doc()["layout"]["pov_cuts"] and not notes


def test_cases_file_matches():
    got = compute()
    if os.environ.get("STUDIO_UPDATE_GOLDENS"):
        CASES.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(CASES.read_text()) == got, "run with STUDIO_UPDATE_GOLDENS=1 and review"


def test_results_validate_against_the_clip():
    for i, o in MOVES.values():
        got, _ = rebase_clip(doc(), i, o)
        c = Composition.model_validate(got)
        c.hooks.check_within(c.clip.duration_ms)
        for v in c.variants:
            v.hooks.check_within(c.clip.duration_ms)
        for s in c.captions.segments:
            assert 0 <= s.start_ms < s.end_ms <= c.clip.duration_ms
            assert all(s.start_ms <= w.s and w.e <= s.end_ms for w in s.words)
        assert all(0 <= x.start_ms < x.end_ms <= c.clip.duration_ms for x in c.overlays)


def test_later_start_keeps_moments_on_the_gameplay():
    got, notes = rebase_clip(doc(), 1367, 11000)
    seg = {s["id"]: s for s in got["captions"]["segments"]}
    # c0 (0-900): "early" is before the new start, "bit" survives
    assert seg["c0"]["text"] == "bit" and seg["c0"]["words"][0]["s"] == 83
    # c1: "oh" (200-300) is lost, the rest keeps its source moment
    assert seg["c1"]["text"] == "no way" and seg["c1"]["start_ms"] == 0
    assert [(w["s"], w["e"]) for w in seg["c1"]["words"]] == [(333, 533), (633, 1133)]
    assert seg["c2"]["start_ms"] == 4000 - 367 and seg["c2"]["text"] == "Static title"
    ov = {o["id"]: o for o in got["overlays"]}
    assert (ov["m1"]["start_ms"], ov["m1"]["end_ms"]) == (3633, 9433)
    assert "x1" not in ov
    h = got["hooks"]
    assert [(f["id"], f["at_ms"]) for f in h["freeze_frames"]] == [("f2", 4633)]
    assert h["speed_ramps"][0]["from_ms"] == 0 and h["speed_ramps"][0]["to_ms"] == 833
    assert got["variants"][0]["hooks"]["freeze_frames"][0]["at_ms"] == 7633
    tr = {t["id"]: t for t in got["audio"]["tracks"]}
    assert tr["a1"] == doc()["audio"]["tracks"][0]  # source time: unchanged
    assert tr["n1"]["start_ms"] == 0 and tr["n2"]["start_ms"] == 2633
    # music would start 367 ms before the clip: skip that much of the file instead
    m = got["audio"]["music"]
    assert (m["start_ms"], m["source_offset_ms"], m["beat_offset_ms"]) == (0, 2367, 250)
    assert got["sources"] == doc()["sources"]
    assert {"what": "audio", "id": "n1", "action": "moved"} in notes
    assert {"what": "caption", "id": "c1", "action": "trimmed"} in notes


def test_back_and_forth_does_not_drift():
    """Moving the start and back gives the original when nothing was clipped; and two moves
    equal one move of the same total."""
    d0 = doc()
    a, _ = rebase_clip(d0, 500, 11000)       # earlier: nothing clipped
    back, notes = rebase_clip(a, 1000, 11000)
    back["audio"]["music"]["source_offset_ms"] = d0["audio"]["music"]["source_offset_ms"]
    assert notes == [] or all(n["action"] != "dropped" for n in notes)
    assert back["captions"] == d0["captions"] and back["overlays"] == d0["overlays"]
    assert back["hooks"] == d0["hooks"] and back["publish"] == d0["publish"]
    x1, _ = rebase_clip(d0, 1200, 11000)
    x2, _ = rebase_clip(x1, 1367, 11000)
    direct, _ = rebase_clip(d0, 1367, 11000)
    assert x2["overlays"] == direct["overlays"] and x2["hooks"] == direct["hooks"]
    assert x2["audio"]["music"] == direct["audio"]["music"]


def test_cover_follows_its_moment_or_is_cleared():
    got, _ = rebase_clip(doc(), 1367, 11000)
    # the cover (clip 6000 ms, main pass) stays on its gameplay moment (its output time also
    # moves because freeze f1 is gone)
    from studio.rebase import _main_clip_time

    cover = got["publish"]["cover_ms"]
    assert _main_clip_time(Composition.model_validate(got), cover) == 6000 - 367
    gone, notes = rebase_clip(doc(), 10500, 11000)
    assert gone["publish"]["cover_ms"] is None and {"what": "cover", "id": "cover",
                                                    "action": "dropped"} in notes
