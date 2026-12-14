"""F4b: mid-clip POV cuts look the same in the preview and the render, on the exact cut frame.
Both sources are flat-coloured per frame (red = frame number, blue tells the sources apart), so
a one-frame offset or the wrong source shows up as a large colour difference. One case has a
teammate that starts after the cut (black) and ends before the cut back (held last frame); the
other has a slow-motion replay across a cut.

Inside slow motion, half frames (clip frame 89.5) differ by one frame between the preview's HTML
<Video> (shows 90) and the render (89); that was so before POV cuts too. There only the source
is compared; everywhere else the exact frame."""

import math

import pytest

from tests.test_pov_frames import _clip, _frame_rgb
from tests.test_render import needs_remotion

W, H, FPS = 320, 180, 30
MAIN_B, MATE_B = 200, 60


def _centre(img):  # noqa: ANN001, ANN202
    return img[70:122, 30:78].mean(axis=(0, 1))


CASES = {
    # cut to the teammate at 2.5 s; it starts at 2.8 s (black) and ends at 4.8 s (held) before
    # the cut back at 5.0 s
    "black_then_held": dict(
        off=-2800, mate_s=2.0, clip=(0, 7500),
        cuts=[(2500, "mate"), (5000, "me")], hooks={},
        stills=[74, 75, 76, 83, 84, 143, 144, 149, 150, 151]),
    # teammate covers everything; a half-speed replay of 2.5-3.5 s crosses the 3.0 s cut
    "replay_across_cut": dict(
        off=500, mate_s=9.0, clip=(0, 8000),
        cuts=[(3000, "mate"), (5500, "me")],
        hooks={"replays": [{"id": "r", "from_ms": 2500, "to_ms": 3500, "speed": 0.5,
                            "label": None}]},
        stills=[89, 90, 91, 104, 105, 133, 134, 135, 136, 137, 165, 166, 225, 226]),
    # G2: no cuts; a half-speed replay of 2.5-3.5 s from the teammate's angle, whose recording
    # starts 100 ms into it (black, then its frames), between two stretches of your POV
    "alt_angle_replay": dict(
        off=-2600, mate_s=9.0, clip=(0, 8000), cuts=[],
        hooks={"replays": [{"id": "r", "from_ms": 2500, "to_ms": 3500, "speed": 0.5,
                            "label": None, "source_id": "mate"}]},
        stills=[104, 105, 106, 110, 111, 135, 164, 165, 166]),
}


def _expected(c, n_frames):  # noqa: ANN001, ANN202
    """Per output frame: (source id, source file frame or None for black), from the edit list
    and the cuts, the same arithmetic as pov.ts::splitPieceByPov."""
    from studio.timeline import build_edit_list, ms_to_frame, pov_cut_segments

    el = build_edit_list(c)
    segs = [(ms_to_frame(s.start_ms, FPS), s.source_id) for s in pov_cut_segments(c)]
    out = []
    for p in el.pieces:
        f0, f1 = ms_to_frame(p.out_start_ms, FPS), ms_to_frame(p.out_end_ms, FPS)
        s0 = ms_to_frame(p.src_start_ms, FPS)
        for k in range(f1 - f0):
            clip_f = s0 + math.floor(k * p.speed + 1e-9)
            sid = (p.source_id if p.kind == "replay" and p.source_id
                   else [s for a, s in segs if a <= clip_f][-1])
            out.append((sid, clip_f))
    return out[:n_frames]


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.remotion
@needs_remotion
@pytest.mark.parametrize("name", list(CASES))
def test_pov_cuts_preview_matches_render(storage, tmp_path, name):
    import numpy as np

    from studio.media.ffmpeg import run_ffmpeg
    from studio.render.pipeline import FileResolver, render_composition
    from studio.render.remotion_bridge import run_remotion
    from studio.schema import Composition
    from studio.timeline import build_edit_list, ms_to_frame

    k = CASES[name]
    media = tmp_path / "media"
    media.mkdir()
    i, o = k["clip"]
    _clip(media / "main.mp4", o / 1000 + 0.2, "mod(N*37,200)+30", "60", str(MAIN_B))
    _clip(media / "mate.mp4", k["mate_s"], "mod(N*53,200)+30", "60", str(MATE_B))
    c = Composition.model_validate({
        "project": {"id": name},
        "sources": [{"id": "me", "path": "main.mp4"},
                    {"id": "mate", "path": "mate.mp4", "role": "teammate_pov",
                     "sync_offset_ms": k["off"]}],
        "clip": {"source_id": "me", "in_ms": i, "out_ms": o},
        "output": {"fps": FPS},
        "hooks": k["hooks"],
        "layout": {"type": "center_crop",
                   "pov_cuts": [{"id": f"c{j}", "at_ms": a, "source_id": s}
                                for j, (a, s) in enumerate(k["cuts"])]},
        "audio": {"tracks": [{"id": "g", "source_id": "me", "stream_index": 1}]},
    })
    out = tmp_path / "short.mp4"
    rep = render_composition(c, out, FileResolver(media, tmp_path / "root"), tmp_path / "w")
    assert rep.ok, [ch for ch in rep.validation.checks if not ch.ok]

    # every rendered frame: right source, right frame (black before the teammate starts,
    # its last frame held after it ends), nothing repeated or dropped
    raw = tmp_path / "all.rgb"
    run_ffmpeg(["-i", out, "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", raw])
    frames = np.frombuffer(raw.read_bytes(), dtype=np.uint8).reshape(-1, 192, 108, 3)
    want = _expected(c, len(frames))
    assert len(want) == len(frames)
    mate_n = round(k["mate_s"] * FPS)
    bad = []
    for n, (img, (sid, clip_f)) in enumerate(zip(frames.astype(float), want, strict=True)):
        got = _centre(img)
        if sid == "me":
            exp = np.array([(clip_f * 37) % 200 + 30, 60, MAIN_B], float)
            what = ("me", clip_f)
        else:
            mf = clip_f + round(k["off"] * FPS / 1000)  # teammate file frame at this clip frame
            if mf < 0:
                if got.max() > 12:
                    bad.append((n, "want black", got.round().tolist()))
                continue
            mf = min(mf, mate_n - 1)
            exp = np.array([(mf * 53) % 200 + 30, 60, MATE_B], float)
            what = ("mate", mf)
        if abs(got - exp).max() >= 22:
            bad.append((n, "want", what, "got", got.round().tolist()))
    assert not bad, bad[:10]

    props = {"composition": c.model_dump(mode="json"), "mode": "preview", "showSafeZone": False,
             "preview": {"proxySrc": "asset:main.mp4", "sourceWidth": W, "sourceHeight": H,
                         "audio": [], "second": None,
                         "others": {"mate": {"proxySrc": "asset:mate.mp4", "sourceWidth": W,
                                             "sourceHeight": H, "offsetMs": k["off"],
                                             "durationMs": int(k["mate_s"] * 1000)}}}}
    el = build_edit_list(c)
    for f in k["stills"]:
        rend = _centre(frames[f].astype(float))
        p = next(p for p in el.pieces if ms_to_frame(p.out_end_ms, FPS) > f)
        half = (f - ms_to_frame(p.out_start_ms, FPS)) * p.speed % 1 != 0
        cols = [2] if half else [0, 1, 2]  # blue tells the sources apart
        for attempt in range(3):  # see test_pov_frames: a headless <Video> can lose its seek
            still = tmp_path / f"preview_{f}_{attempt}.png"
            run_remotion(props, still, media, still_frame=f)
            prev = _centre(_frame_rgb(still, None, tmp_path / f"p{f}.rgb"))
            bad = abs(prev - rend)[cols].max() >= 22
            if not bad:
                break
        assert not bad, f"frame {f}: preview {prev.round()} render {rend.round()}"
