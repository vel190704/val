import re
from pathlib import Path

import pytest

from studio.media.audio_mix import (
    MixTrack,
    build_premix,
    duck_ratio,
    loudnorm_pass2_filter,
    parse_loudnorm,
)
from studio.schema.audio import Ducking, Loudness


def _t(id, stream="1", **kw):
    return MixTrack(id=id, path=Path("e.mkv"), stream=stream, **kw)


def test_premix_shares_inputs_and_places_tracks():
    plan = build_premix([
        _t("game", "1", seek_ms=2000, gain_db=-6, label="game"),
        _t("comms", "3", seek_ms=2000, label="voice_chat"),
        MixTrack(id="narr", path=Path("n.wav"), stream="a:0", start_ms=1500, kind="narration",
                 fade_out_ms=200),
    ], 10000)
    a = [str(x) for x in plan.args]
    assert a.count("-i") == 2, "both source tracks read from one seeked input"
    assert a[:4] == ["-ss", "2.000", "-i", "e.mkv"]
    g = plan.graph
    assert "[0:1]" in g and "[0:3]" in g and "[1:a:0]" in g
    assert "volume=-6dB" in g and "adelay=1500:all=1" in g
    assert "amix=inputs=3:normalize=0" in g and g.endswith("[mix]")
    assert "sidechaincompress" not in g  # no music -> no ducking


def test_ducking_uses_matching_tracks_as_sidechain():
    music = MixTrack(id="music", path=Path("m.mp3"), stream="a:0", loop=True, kind="music")
    plan = build_premix([_t("game", "1", label="game"), _t("comms", "3", label="voice_chat"),
                         MixTrack(id="narr", path=Path("n.wav"), stream="a:0",
                                  kind="narration")],
                        8000, music=music, ducking=Ducking())
    assert plan.sidechain_ids == ["comms", "narr"]
    assert "-stream_loop" in [str(x) for x in plan.args]
    assert "[sc1][sc2]amix=inputs=2" in plan.graph and "sidechaincompress" in plan.graph
    assert "volume=0.45" in plan.graph


def test_all_muted_gives_silence():
    plan = build_premix([], 3000)
    assert "anullsrc" in " ".join(map(str, plan.args)) and plan.graph.endswith("[mix]")


def test_duck_ratio_bounds():
    assert duck_ratio(Ducking()) == pytest.approx(2.48, abs=0.05)
    assert duck_ratio(Ducking(music_gain_ducked=0.45, music_gain_normal=0.45)) == 1.0
    assert duck_ratio(Ducking(music_gain_ducked=0.0)) == 20.0


def test_loudnorm_parse_and_pass2():
    err = 'junk\n[Parsed_loudnorm_0 @ 0x1]\n{\n "input_i" : "-23.5",\n "input_tp" : "-4.2",' \
          '\n "input_lra" : "3.1",\n "input_thresh" : "-33.9",\n "target_offset" : "0.4"\n}\n'
    m = parse_loudnorm(err)
    f = loudnorm_pass2_filter(m, Loudness())
    assert "I=-14:TP=-1" in f and "measured_I=-23.5" in f and "linear=true" in f


def _speech_tracks(fixture_path):
    src = fixture_path("speech_720p30_3a.mkv")
    return src, [MixTrack(id="game", path=src, stream="1", label="game", gain_db=-6),
                 MixTrack(id="comms", path=src, stream="3", label="voice_chat")]


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_render_mix_hits_loudness_target(tmp_path, fixture_path):
    from studio.media.audio_mix import measure_loudness, render_mix

    _, tracks = _speech_tracks(fixture_path)
    plan = build_premix(tracks, 10000, master_fade_out_ms=250)
    out = tmp_path / "mix.wav"
    rep = render_mix(plan, 10000, out, Loudness(), tmp_path)
    assert rep["normalized"]
    m = measure_loudness(out)
    assert abs(m["integrated_lufs"] - (-14)) <= 1.0, m
    assert m["true_peak_dbtp"] <= -0.9, m


def _rms_db(path, start_s, dur_s, band_hz=None):
    from studio.media.ffmpeg import run_ffmpeg

    af = "astats=measure_overall=RMS_level:measure_perchannel=none"
    if band_hz:  # isolate the music tone from speech
        af = f"bandpass=f={band_hz}:width_type=q:w=20,bandpass=f={band_hz}:width_type=q:w=20,{af}"
    err = run_ffmpeg(["-ss", str(start_s), "-t", str(dur_s), "-i", path, "-af", af,
                      "-f", "null", "-"], loglevel="info")
    return float(re.findall(r"RMS level dB: (-?[\d.]+)", err)[-1])


@pytest.mark.ffmpeg
@pytest.mark.slow
def test_ducking_lowers_music_under_comms(tmp_path, fixture_path):
    """55 Hz music tone (below the espeak voice's pitch) measured through a narrow band-pass:
    with ducking it must drop while comms are speaking; without ducking it must not."""
    from studio.media.audio_mix import render_mix
    from studio.media.ffmpeg import run_ffmpeg

    _, tracks = _speech_tracks(fixture_path)
    music_file = tmp_path / "music.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=55:sample_rate=48000:duration=3",
                "-ac", "2", music_file])
    music = MixTrack(id="music", path=music_file, stream="a:0", loop=True, kind="music")
    comms = tracks[1]
    lo = Loudness(enabled=False)
    for name, duck in (("on", Ducking()), ("off", Ducking(enabled=False))):
        render_mix(build_premix([comms], 12000, music=music, ducking=duck), 12000,
                   tmp_path / f"{name}.wav", lo, tmp_path / f"w_{name}")
    quiet = {n: _rms_db(tmp_path / f"{n}.wav", 2.8, 1.0, 55) for n in ("on", "off")}
    talk = {n: _rms_db(tmp_path / f"{n}.wav", 4.6, 1.0, 55) for n in ("on", "off")}
    assert abs(talk["off"] - quiet["off"]) < 1.5, (talk, quiet)  # no ducking: steady
    assert talk["on"] < quiet["on"] - 4, (talk, quiet)  # ducked under comms


def test_atempo_chain():
    from studio.media.audio_mix import atempo_chain

    assert atempo_chain(1) == []
    assert atempo_chain(2) == ["atempo=2"]
    assert atempo_chain(0.5) == ["atempo=0.5"]
    assert atempo_chain(0.25) == ["atempo=0.5", "atempo=0.5"]
    assert atempo_chain(0.3) == ["atempo=0.5", "atempo=0.6"]


def test_edit_list_retimes_source_tracks_only():
    from studio.media.audio_mix import EditSpan

    edit = [EditSpan(3000, 4000, 1, 1000), EditSpan(0, 4000, 1, 4000),
            EditSpan(4000, 4000, 0, 500), EditSpan(4000, 6000, 0.5, 4000)]
    src = MixTrack(id="g", path=Path("e.mkv"), stream="1", kind="source")
    narr = MixTrack(id="n", path=Path("n.wav"), stream="a:0", kind="narration", start_ms=2000)
    plan = build_premix([src, narr], 9500, edit=edit, clip_ms=6000)
    g = plan.graph
    assert "asplit=3[e0s0][e0s1][e0s3]" in g  # the freeze piece is generated silence
    assert "aevalsrc=0|0:s=48000:d=0.500" in g
    assert "atrim=4.000:6.000,asetpts=N/SR/TB,atempo=0.5" in g
    assert "concat=n=4:v=0:a=1[ed0]" in g
    assert "[ed0]apad=whole_dur=9.500" in g  # retimed track is not delayed/resampled again
    assert "[1:a:0]aresample=48000" in g and "adelay=2000" in g  # asset track placed as given
    assert "e1s" not in g
