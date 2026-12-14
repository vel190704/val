"""Cover-frame suggestions (phase C)."""

import numpy as np
import pytest

from studio.render.cover import H, W, pick, score_frames


def _frames():
    rng = np.random.default_rng(0)
    flat = np.full((H, W, 3), 128, np.uint8)  # dull grey
    busy = rng.integers(0, 255, (H, W, 3), dtype=np.uint8)  # sharp + colourful
    dark = np.zeros((H, W, 3), np.uint8)
    return np.stack([busy, flat, flat, busy, dark, flat, busy, flat]), \
        np.arange(8) * 1000 + 500


def test_sharp_colourful_frames_win_and_edges_dark_frames_lose():
    f, t = _frames()
    s = score_frames(f, t, 8000)
    assert s[3] > s[1] and s[3] > s[4]
    assert s[0] < s[3]  # 500 ms: inside the start margin
    ms = [c.ms for c in pick(s, t)]
    assert {3500, 6500} <= set(ms) and 500 not in ms and 4500 not in ms, ms


def test_hooks_get_a_bonus_and_picks_are_spaced():
    f, t = _frames()
    f[2] = f[3]  # equal to frame 3, 1 s before it
    s = score_frames(f, t, 8000, hooks=[(2000, 3000)])
    assert s[2] > s[3]
    ms = [c.ms for c in pick(s, t, n=3)]
    assert all(b - a >= 1500 for a, b in zip(ms, ms[1:], strict=False)), ms


@pytest.mark.ffmpeg
def test_suggest_covers_writes_jpegs(tmp_path):
    from studio.media.ffmpeg import run_ffmpeg
    from studio.render.cover import suggest_covers

    v = tmp_path / "short.mp4"
    # 2 s black, 2 s colour bars, 2 s black
    run_ffmpeg(["-f", "lavfi", "-i", "color=black:s=216x384:r=30:d=2", "-f", "lavfi", "-i",
                "testsrc2=s=216x384:r=30:d=2", "-f", "lavfi", "-i",
                "color=black:s=216x384:r=30:d=2", "-filter_complex",
                "[0][1][2]concat=n=3:v=1:a=0", "-pix_fmt", "yuv420p", v])
    covers = suggest_covers(v, 6000)
    assert covers and all(2000 <= c.ms < 4000 for c in covers), covers
    assert (tmp_path / covers[0].file).is_file()
