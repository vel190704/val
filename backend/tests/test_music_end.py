"""D-068: music end time (clip time). Absent = exactly the old mix; set = the music stops there
and its fade-out ends there; mapped through the edit list like an overlay's end."""

import re
from pathlib import Path

import pytest

from studio.media.audio_mix import MixTrack, build_premix
from studio.schema import Composition
from studio.timeline import build_edit_list, music_span


def comp(music: dict, hooks: dict | None = None) -> Composition:
    return Composition.model_validate(
        {
            "project": {"id": "p"},
            "sources": [{"id": "s", "path": "x.mkv"}],
            "clip": {"source_id": "s", "in_ms": 0, "out_ms": 6000},
            "hooks": hooks or {},
            "audio": {"music": {"path": "m.wav", **music}},
        }
    )


def test_end_must_follow_start():
    with pytest.raises(ValueError, match="music end .* must be after its start"):
        comp({"start_ms": 2000, "end_ms": 2000})
    assert comp({"start_ms": 2000, "end_ms": 2001}).audio.music.end_ms == 2001
    assert comp({}).audio.music.end_ms is None


def test_span_maps_through_the_edit_list():
    c = comp(
        {"start_ms": 1000, "end_ms": 4000},
        {"freeze_frames": [{"id": "f", "at_ms": 2000, "hold_ms": 500}]},
    )
    assert music_span(c, build_edit_list(c)) == (1000, 4500)  # the freeze pushes the end
    c = comp({"start_ms": 1000})
    assert music_span(c, build_edit_list(c)) == (1000, None)


def test_without_an_end_the_mix_is_exactly_as_before():
    mus = MixTrack(
        id="music",
        path=Path("m.wav"),
        stream="a:0",
        kind="music",
        loop=True,
        seek_ms=500,
        start_ms=300,
    )
    g = build_premix([], 6000, music=mus, music_fade_in_ms=500, music_fade_out_ms=1500).graph
    # the pre-D-068 chain: pad to the Short, fade out over its last 1.5 s
    assert "atrim=0:6.000" in g and "afade=t=out:st=4.500:d=1.500" in g
    assert "atrim=0:2" not in g
    ended = MixTrack(**{**mus.__dict__, "length_ms": 2000, "fade_out_end_ms": 2300})
    g2 = build_premix([], 6000, music=ended, music_fade_out_ms=1500).graph
    assert "atrim=0:2.000" in g2 and "afade=t=out:st=0.800:d=1.500" in g2


def _rms(path, start, dur):
    from studio.media.ffmpeg import run_ffmpeg

    err = run_ffmpeg(
        [
            "-ss",
            str(start),
            "-t",
            str(dur),
            "-i",
            path,
            "-af",
            "astats=measure_overall=RMS_level:measure_perchannel=none",
            "-f",
            "null",
            "-",
        ],
        loglevel="info",
    )
    return float(re.findall(r"RMS level dB: (-?[\d.]+|-inf)", err)[-1].replace("-inf", "-200"))


@pytest.mark.ffmpeg
def test_rendered_mix_stops_at_the_end_after_its_fade(tmp_path):
    from studio.media.audio_mix import render_mix
    from studio.media.ffmpeg import run_ffmpeg
    from studio.render.pipeline import _mix_tracks
    from studio.schema.audio import Ducking, Loudness

    src = tmp_path / "music.wav"
    run_ffmpeg(
        ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1", "-ac", "2", src]
    )
    c = comp({"start_ms": 500, "end_ms": 3500, "fade_out_ms": 1000, "fade_in_ms": 0})

    class R:  # the render's own track builder, with the music file resolved here
        def asset(self, aid, path):
            return src

    _, mus = _mix_tracks(c, {}, R(), build_edit_list(c))
    assert (mus.start_ms, mus.length_ms, mus.fade_out_end_ms) == (500, 3000, 3500)
    out = tmp_path / "out.wav"
    render_mix(
        build_premix([], 6000, music=mus, music_fade_out_ms=1000, ducking=Ducking(enabled=False)),
        6000,
        out,
        Loudness(enabled=False),
        tmp_path / "w",
    )
    assert _rms(out, 0.0, 0.4) < -80  # before its start
    full = _rms(out, 1.0, 1.0)
    assert full > -40  # playing (looped) between start and the fade
    assert full - 10 > _rms(out, 3.2, 0.25)  # fading out towards the end
    assert _rms(out, 3.55, 2.3) < -80  # silent after the end, to the end of the Short
