"""Edit list (clip time -> output time). The cases file is shared with the TS mirror
(packages/composition/src/timeline.ts); regenerate with STUDIO_UPDATE_GOLDENS=1."""

import json
import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from studio.schema.project import Composition
from studio.timeline import (
    build_edit_list,
    mapped_composition,
    music_span,
    switch_times,
    transition_sfx,
)

CASES = Path(__file__).resolve().parents[2] / "packages/composition/src/timeline.cases.json"
MAP_POINTS = [0, 500, 1000, 2000, 2500, 3000, 4000, 6000, 9999, 10000]

HOOKS = {
    "identity": {},
    "cold_open": {"cold_open": {"from_ms": 6000, "to_ms": 8000, "label": "wait for it…"}},
    "freeze": {"freeze_frames": [{"id": "f1", "at_ms": 3000, "hold_ms": 1000}]},
    "replay": {"replays": [{"id": "r1", "from_ms": 2000, "to_ms": 4000, "speed": 0.5}]},
    "ramp": {"speed_ramps": [{"id": "s1", "from_ms": 1000, "to_ms": 2000, "speed": 0.25},
                             {"id": "s2", "from_ms": 6000, "to_ms": 9000, "speed": 3}]},
    "everything": {
        "cold_open": {"from_ms": 7000, "to_ms": 8500, "speed": 0.5},
        "freeze_frames": [{"id": "f1", "at_ms": 4000, "hold_ms": 800, "label": None}],
        "replays": [{"id": "r1", "from_ms": 3000, "to_ms": 4000}],
        "speed_ramps": [{"id": "s1", "from_ms": 2500, "to_ms": 4000, "speed": 0.5}],
    },
}


def comp(hooks: dict) -> Composition:
    return Composition.model_validate({
        "project": {"id": "p"}, "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 1000, "out_ms": 11000}, "hooks": hooks})


def music_comp(hooks: dict) -> Composition:
    d = comp(hooks).model_dump(mode="json")
    d["audio"]["music"] = {"path": "m.m4a", "start_ms": 1500, "end_ms": 7200}
    return Composition.model_validate(d)


def compute() -> list[dict]:
    out = []
    for name, hooks in HOOKS.items():
        el = build_edit_list(comp(hooks))
        out.append({"name": name, "clip_ms": 10000, "hooks": comp(hooks).hooks.model_dump(
            mode="json"), "expect": el.to_json(),
            "map": [[t, side, el.map(t, side)] for t in MAP_POINTS for side in ("start", "end")],
            # E1: transition switch points + whoosh (start, length) for an odd 261 ms transition
            "switches": switch_times(el),
            "whoosh_261": [list(x) for x in transition_sfx(switch_times(el), 261)],
            # D-068: music from 1500 to 7200 ms (clip time) in output time
            "music_span": list(music_span(music_comp(hooks), el))})
    return out


def test_cases_file_matches():
    got = compute()
    if os.environ.get("STUDIO_UPDATE_GOLDENS"):
        CASES.write_text(json.dumps(got, indent=1, ensure_ascii=False) + "\n")
    assert json.loads(CASES.read_text()) == got, "run with STUDIO_UPDATE_GOLDENS=1 and review"


def test_identity_and_durations():
    el = build_edit_list(comp({}))
    assert el.is_identity and el.duration_ms == 10000 and el.map(4321) == 4321
    assert comp(HOOKS["cold_open"]).duration_ms == 12000
    assert comp(HOOKS["freeze"]).duration_ms == 11000
    assert comp(HOOKS["replay"]).duration_ms == 14000
    # 1 s at 0.25 = 4 s, 3 s at 3x = 1 s: 10 - 1 + 4 - 3 + 1
    assert comp(HOOKS["ramp"]).duration_ms == 11000


def test_inserts_and_mapping():
    el = build_edit_list(comp(HOOKS["everything"]))
    kinds = [p.kind for p in el.pieces]
    assert kinds == ["teaser", "main", "main", "freeze", "replay", "main"]
    assert el.flash_at_ms == 3000  # 1.5 s teaser at 0.5x
    # a caption ending at the freeze point ends before the freeze, one starting there after
    t_freeze = el.pieces[3]
    assert el.map(4000, "end") == t_freeze.out_start_ms
    assert el.map(4000, "start") == el.pieces[5].out_start_ms
    assert el.pieces[4].label == "REPLAY" and el.pieces[3].label is None


def test_mapped_composition_moves_captions():
    c = comp(HOOKS["freeze"])
    c = Composition.model_validate({**c.model_dump(), "captions": {"segments": [
        {"id": "a", "start_ms": 2500, "end_ms": 3500, "text": "hi",
         "words": [{"w": "hi", "s": 2500, "e": 3500}]}]}})
    seg = mapped_composition(c)["captions"]["segments"][0]
    assert (seg["start_ms"], seg["end_ms"]) == (2500, 4500)  # spans the 1 s freeze
    assert (seg["words"][0]["s"], seg["words"][0]["e"]) == (2500, 4500)


@pytest.mark.parametrize("hooks,msg", [
    ({"speed_ramps": [{"id": "a", "from_ms": 0, "to_ms": 2000}, {"id": "b", "from_ms": 1000,
                                                                  "to_ms": 3000}]}, "overlap"),
    ({"freeze_frames": [{"id": "f", "at_ms": 10000}]}, "clip end"),
    ({"replays": [{"id": "r", "from_ms": 9000, "to_ms": 12000}]}, "after the clip end"),
    ({"cold_open": {"from_ms": 0, "to_ms": 9000}}, "0.3–6 s"),
])
def test_invalid_hooks(hooks, msg):
    with pytest.raises(ValidationError, match=msg):
        comp(hooks)
