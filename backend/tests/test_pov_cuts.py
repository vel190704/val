"""F4b: mid-clip POV switching. Schema rules, the clip split shared with pov.ts
(povcuts.cases.json; STUDIO_UPDATE_GOLDENS=1 regenerates), backward compatibility."""

import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest
from pydantic import ValidationError

from studio.schema import Composition
from studio.timeline import ms_to_frame, pov_cut_segments

CASES = Path(__file__).resolve().parents[2] / "packages/composition/src/povcuts.cases.json"


def comp(cuts=(), layout="center_crop", dur=12000, in_ms=0):
    return Composition.model_validate({
        "project": {"id": "p"},
        "sources": [{"id": "me", "path": "a.mp4"},
                    {"id": "mate", "path": "b.mp4", "role": "teammate_pov",
                     "sync_offset_ms": -333},
                    {"id": "mate2", "path": "c.mp4", "role": "teammate_pov"}],
        "clip": {"source_id": "me", "in_ms": in_ms, "out_ms": in_ms + dur},
        "layout": {"type": layout, "dual": {"second_source_id": "mate"},
                   "pov_cuts": [{"id": f"c{i}", "at_ms": t, "source_id": s}
                                for i, (t, s) in enumerate(cuts)]},
    })


# ---------- schema ----------


def test_old_projects_have_no_cuts_and_one_piece():
    c = Composition.model_validate({"project": {"id": "p"}, "sources": [{"id": "me",
                                                                         "path": "a.mp4"}],
                                    "clip": {"source_id": "me", "in_ms": 0, "out_ms": 5000}})
    assert c.layout.pov_cuts == []
    assert [asdict(x) for x in pov_cut_segments(c)] == [
        {"start_ms": 0, "end_ms": 5000, "source_id": "me"}]


@pytest.mark.parametrize(("cuts", "msg"), [
    ([(3000, "nobody")], "unknown source"),
    ([(12000, "mate")], "not inside the clip"),
    ([(6000, "mate"), (3000, "me")], "time order"),
    ([(3000, "mate"), (3000, "me")], "time order"),
    ([(3000, "me")], "already showing"),
    ([(3000, "mate"), (6000, "mate")], "already showing"),
    ([(2000, "mate")], "at least 2.5 s"),
    ([(3000, "mate"), (5000, "me")], "at least 2.5 s"),
    ([(10000, "mate")], "last piece must be at least 2.5 s"),
])
def test_invalid_cuts_are_rejected(cuts, msg):
    with pytest.raises(ValidationError, match=msg):
        comp(cuts)


def test_valid_cuts_and_duplicate_ids():
    comp([(0, "mate")])  # teammate for the whole clip
    comp([(2500, "mate"), (5000, "mate2"), (7500, "me")])
    with pytest.raises(ValidationError, match="duplicate ids"):
        Composition.model_validate({**comp().model_dump(), "layout": {
            "type": "center_crop", "pov_cuts": [{"id": "x", "at_ms": 3000, "source_id": "mate"},
                                                {"id": "x", "at_ms": 6000, "source_id": "me"}]}})


def test_dual_pov_ignores_cuts():
    c = comp([(3000, "mate2")], layout="dual_pov")
    assert [x.source_id for x in pov_cut_segments(c)] == ["me"]


# ---------- the clip split, shared with pov.ts ----------

CASES_IN = [  # name, cuts, layout, clip length, fps
    ("none", [], "center_crop", 12000, 30),
    ("one_switch", [(4000, "mate")], "center_crop", 12000, 30),
    ("there_and_back", [(3000, "mate"), (8000, "me")], "hud_remix", 12000, 60),
    ("teammate_whole_clip", [(0, "mate")], "blurred_fill", 9000, 30),
    ("three_povs", [(2500, "mate"), (5000, "mate2"), (7500, "me")], "center_crop", 10000, 30),
    ("half_frame_rounding", [(2550, "mate"), (5050, "me")], "center_crop", 9050, 30),
    ("dual_ignores", [(3000, "mate2")], "dual_pov", 12000, 30),
]


def compute() -> list[dict]:
    out = []
    for name, cuts, layout, dur, fps in CASES_IN:
        c = comp(cuts, layout, dur)
        segs = pov_cut_segments(c)
        out.append({"name": name, "layout": layout, "clip_ms": dur, "fps": fps,
                    "cuts": [{"at_ms": t, "source_id": s} for t, s in cuts],
                    "expect": [asdict(x) for x in segs],
                    "frames": [[ms_to_frame(x.start_ms, fps), ms_to_frame(x.end_ms, fps)]
                               for x in segs]})
    return out


VALIDITY = [  # cut lists, clip length: valid or not, for the schema and pov.ts::povCutProblems
    ([(3000, "nobody")], 12000), ([(12000, "mate")], 12000),
    ([(6000, "mate"), (3000, "me")], 12000),
    ([(3000, "mate"), (3000, "me")], 12000), ([(3000, "me")], 12000),
    ([(3000, "mate"), (6000, "mate")], 12000), ([(2000, "mate")], 12000),
    ([(3000, "mate"), (5000, "me")], 12000), ([(10000, "mate")], 12000),
    ([(0, "mate")], 12000), ([(2500, "mate"), (5000, "mate2"), (7500, "me")], 10000),
    ([(2500, "mate")], 5000), ([(2500, "mate")], 4999), ([(0, "mate"), (2499, "me")], 9000),
    ([(0, "mate"), (2500, "me")], 9000), ([], 3000),
]


def validity() -> list[dict]:
    out = []
    for cuts, dur in VALIDITY:
        try:
            comp(cuts, dur=dur)
            ok = True
        except ValidationError:
            ok = False
        out.append({"cuts": [{"id": f"c{i}", "at_ms": t, "source_id": s}
                             for i, (t, s) in enumerate(cuts)], "clip_ms": dur, "ok": ok})
    return out


def test_cases_file_matches():
    got = {"segments": compute(), "validity": validity()}
    if os.environ.get("STUDIO_UPDATE_GOLDENS"):
        CASES.write_text(json.dumps(got, indent=1) + "\n")
    assert json.loads(CASES.read_text()) == got, "run with STUDIO_UPDATE_GOLDENS=1 and review"


def test_frames_follow_props_ms_to_frame():
    assert ms_to_frame(2550, 30) == 77  # 76.5 rounds up, like Math.round
    assert ms_to_frame(1450, 30) == 44  # same float ops as JS (checked against node for
    # 0–20 s at 24/25/30/50/60 fps: no difference)


# ---------- FFmpeg graph ----------

def test_prefix_labels_keeps_inputs_and_output():
    from studio.media.layout_ffmpeg import prefix_labels

    g = "[0:0]split[a][bg];[bg]scale=9:16[bg2];[a][bg2]overlay[lay1]"
    assert prefix_labels(g, "s1_", {"[0:0]", "[lay1]"}) == \
        "[0:0]split[s1_a][s1_bg];[s1_bg]scale=9:16[s1_bg2];[s1_a][s1_bg2]overlay[lay1]"


def test_pov_cuts_graph_trims_on_frames_and_joins():
    from studio.media.layout_ffmpeg import pov_cuts_graph
    from studio.schema.layout import Layout

    parts = pov_cuts_graph(Layout(), [(0, 75, 0), (75, 150, 1), (150, 225, 0)], "[m]",
                           (1920, 1080), [("[o1]", (1280, 720))], 1080, 1920)
    g = ";".join(parts)
    assert "[lay0]split=2[lay0_0][lay0_1]" in g
    assert "[lay0_0]trim=start_frame=0:end_frame=75,setpts=PTS-STARTPTS[g0]" in g
    assert "[lay1]trim=start_frame=75:end_frame=150,setpts=PTS-STARTPTS[g1]" in g
    assert "[lay0_1]trim=start_frame=150:end_frame=225,setpts=PTS-STARTPTS[g2]" in g
    assert g.endswith("[g0][g1][g2]concat=n=3:v=1:a=0[v]")
    # the two layout copies don't share internal labels
    import re
    labels = re.findall(r"\[(s\d_[^\]]+)\]", g)
    assert {x[:3] for x in labels} <= {"s0_", "s1_"}


def test_base_args_without_cuts_are_unchanged(tmp_path):
    """A Short without cuts gets exactly the arguments it got before F4b."""
    from studio.media.layout_ffmpeg import base_video_args
    from studio.schema.layout import Layout

    kw = dict(video_index=0, src_w=1920, src_h=1080, layout=Layout(), fps=30, seek_ms=2000,
              duration_ms=8000, encoder="libx264")
    a = base_video_args(tmp_path / "a.mkv", tmp_path / "b.mp4", **kw)
    b = base_video_args(tmp_path / "a.mkv", tmp_path / "b.mp4", **kw, pov_pieces=None,
                        others=[])
    assert a == b
    assert not any("concat" in str(x) for x in a)


def test_presets_never_carry_pov_cuts():
    """Cuts are moments + source ids of one project: a layout preset leaves them out and keeps
    the project's own when applied."""
    from studio.presets import apply, capture

    src = comp([(3000, "mate")]).model_dump(mode="json")
    data = capture(src, ["layout"])
    assert "pov_cuts" not in data["layout"]
    other = comp([(5000, "mate2")]).model_dump(mode="json")
    got = Composition.model_validate(apply(other, data))
    assert [(x.at_ms, x.source_id) for x in got.layout.pov_cuts] == [(5000, "mate2")]
