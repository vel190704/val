"""Render-time QA (A3, D-039): black frames, frozen gameplay, audio/video alignment."""

import subprocess
from types import SimpleNamespace

import pytest

from studio.render import qa
from studio.render.validate import validate_output

BLACK_LOG = """[blackdetect @ 0x1] black_start:0 black_end:0.5 black_duration:0.5
[blackdetect @ 0x1] black_start:3.2 black_end:3.6 black_duration:0.4"""
FREEZE_LOG = """[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 1.0333
[freezedetect @ 0x2] lavfi.freezedetect.freeze_duration: 1.5
[freezedetect @ 0x2] lavfi.freezedetect.freeze_end: 2.5333
[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 5.2"""


def test_parsers():
    assert qa.parse_black(BLACK_LOG) == [(0, 500), (3200, 3600)]
    assert qa.parse_freeze(FREEZE_LOG, 6000) == [(1033, 2533), (5200, 6000)]  # open at the end
    assert qa.fmt_ranges([(0, 500), (63_200, 63_600)]) == "0:00.0–0:00.5, 1:03.2–1:03.6"
    assert qa.parse_black("") == [] and qa.parse_freeze("", 1000) == []


def test_checks_are_warnings():
    b = qa.black_check([(0, 500)])
    assert not b.ok and b.warning and "0:00.0–0:00.5" in b.actual
    assert qa.black_check([]).ok
    f = qa.frozen_check([("your POV", []), ("the teammate's POV", [(1000, 2600)])])
    assert not f.ok and f.warning and f.actual == "the teammate's POV frozen at 0:01.0–0:02.6"
    assert qa.frozen_check([("your POV", [])]).ok


def test_av_sync():
    v = {"start_time": "0.000000", "duration": "6.000000"}
    assert qa.av_sync_check(v, {"start_time": "0.000000", "duration": "5.982"}).ok
    late = qa.av_sync_check(v, {"start_time": "0.120000", "duration": "5.88"})
    assert not late.ok and late.warning and "+120 ms" in late.actual
    short = qa.av_sync_check(v, {"start_time": "0", "duration": "5.5"})
    assert not short.ok and "ends -500 ms" in short.actual
    assert qa.av_sync_check(v, {"start_time": "0"}).ok  # no duration: start only


def _clip(path, vf, dur=4, size="320x568"):
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={dur}",
                    "-vf", vf, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(path)], check=True)
    return path


@pytest.mark.ffmpeg
def test_black_stretch_is_a_warning_in_validation(tmp_path):
    src = _clip(tmp_path / "b.mp4", "drawbox=c=black:t=fill:enable='between(t,1,1.6)'")
    rep = validate_output(src, width=320, height=568, fps=30, duration_ms=4000, expect_audio=False)
    black = next(c for c in rep.checks if c.name == "black_frames")
    assert not black.ok and black.warning and "0:01.0–0:01.6" in black.actual
    assert rep.ok  # warnings don't fail the render
    clean = _clip(tmp_path / "c.mp4", "null")
    rep = validate_output(clean, width=320, height=568, fps=30, duration_ms=4000,
                          expect_audio=False)
    assert next(c for c in rep.checks if c.name == "black_frames").ok


@pytest.mark.ffmpeg
def test_frozen_gameplay_is_found_in_the_pov_and_mapped_to_output_time(tmp_path):
    from studio.render.pipeline import frozen_gameplay

    # frame 30 (1.0 s) held for 45 frames: the picture stops for 1.5 s
    src = _clip(tmp_path / "f.mp4", "loop=loop=45:size=1:start=30,trim=duration=4,setpts=N/30/TB",
                dur=4)
    moving = _clip(tmp_path / "m.mp4", "null")
    pov = SimpleNamespace(ex=SimpleNamespace(path=str(src)), seek_ms=0, lead_ms=0)
    other = SimpleNamespace(ex=SimpleNamespace(path=str(moving)), seek_ms=0, lead_ms=500)
    shift = SimpleNamespace(map=lambda t, side="start": t + 2000)  # e.g. a 2 s cold open first
    chk = frozen_gameplay([("your POV", pov), ("the teammate's POV", other)], 4000, shift)
    assert not chk.ok and chk.warning
    assert "your POV frozen at 0:03.0–0:04.5" in chk.actual, chk.actual
    assert "teammate" not in chk.actual
    ok = frozen_gameplay([("your POV", SimpleNamespace(ex=SimpleNamespace(path=str(moving)),
                                                      seek_ms=0, lead_ms=0))], 4000, shift)
    assert ok.ok
