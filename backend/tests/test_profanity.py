"""Profanity filter: masking mirrors profanity.ts (shared cases); bleep ranges follow the edit
list; the mix silences voice tracks there (and adds a tone)."""

import json
import re
from pathlib import Path

import pytest

from studio.media.audio_mix import MixTrack, build_premix
from studio.profanity import STEMS, WORDS, bleep_ranges, mask_text, voice_track_ids
from studio.schema.project import Composition
from studio.timeline import build_edit_list

TS = Path(__file__).resolve().parents[2] / "packages/composition/src"


def test_cases_match_the_ts_mirror():
    for c in json.loads((TS / "profanity.cases.json").read_text()):
        assert mask_text(c["text"], c["extra"]) == c["masked"], c["text"]


def test_word_lists_equal_the_ts_lists():
    src = (TS / "profanity.ts").read_text()
    for name, py in (("STEMS", STEMS), ("WORDS", WORDS)):
        arr = re.search(rf"export const {name} = \[(.*?)\];", src, re.S)[1]
        assert re.findall(r'"([^"]+)"', arr) == py, name


def _comp(hooks=None, words=True) -> Composition:
    seg = {"id": "c1", "start_ms": 1000, "end_ms": 3000, "text": "what the fuck bro"}
    if words:
        seg["words"] = [{"w": "what", "s": 1000, "e": 1300}, {"w": "the", "s": 1300, "e": 1500},
                        {"w": "fuck", "s": 2000, "e": 2400}, {"w": "bro", "s": 2400, "e": 2800}]
    return Composition.model_validate({
        "project": {"id": "p"}, "sources": [{"id": "s", "path": "x.mkv"}],
        "clip": {"source_id": "s", "in_ms": 0, "out_ms": 10000},
        "audio": {"tracks": [
            {"id": "game", "source_id": "s", "stream_index": 1, "label": "game"},
            {"id": "comms", "source_id": "s", "stream_index": 2, "label": "voice_chat"}]},
        "captions": {"segments": [seg], "transcript_track_ids": ["comms"]},
        "profanity": {"bleep": "mute"}, "hooks": hooks or {}})


def test_bleep_ranges_cover_every_time_the_word_plays():
    c = _comp()
    assert bleep_ranges(c, build_edit_list(c)) == ([(1960, 2440)], 0)
    # a 0.5x replay of 1.5–3 s plays the word again, twice as long
    c = _comp({"replays": [{"id": "r", "from_ms": 1500, "to_ms": 3000, "speed": 0.5}]})
    ranges, _ = bleep_ranges(c, build_edit_list(c))
    assert ranges == [(1960, 2440), (3000 + 920, 3000 + 1880)]


def test_lines_without_word_times_are_counted_not_guessed():
    c = _comp(words=False)
    assert bleep_ranges(c, build_edit_list(c)) == ([], 1)


def test_voice_tracks_are_the_transcribed_ones():
    assert voice_track_ids(_comp()) == {"comms"}


def test_mix_mutes_voice_tracks_and_adds_tone():
    voice = MixTrack(id="comms", path=Path("e.mkv"), stream="2", mute_ranges=((1960, 2440),))
    game = MixTrack(id="game", path=Path("e.mkv"), stream="1")
    g = build_premix([game, voice], 5000, bleep_tone=[(1960, 2440)]).graph
    assert g.count("volume=0:enable='between(t,1.960,2.440)'") == 1
    assert "0.2*sin(2*PI*1000*t)" in g and "not(between(t,1.960,2.440))" in g
    assert "amix=inputs=3" in g


@pytest.mark.ffmpeg
def test_bleep_silences_the_voice_and_plays_the_tone(tmp_path):
    from studio.media.audio_mix import render_mix
    from studio.media.ffmpeg import run_ffmpeg
    from studio.schema.audio import Loudness

    src = tmp_path / "voice.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=3",
                "-ac", "2", src])
    t = MixTrack(id="v", path=src, stream="a:0", kind="narration", mute_ranges=((1000, 2000),))
    out = tmp_path / "out.wav"
    render_mix(build_premix([t], 3000, bleep_tone=[(1000, 2000)]), 3000, out,
               Loudness(enabled=False), tmp_path / "w")

    def rms(start, band):
        af = (f"bandpass=f={band}:width_type=q:w=20,bandpass=f={band}:width_type=q:w=20,"
              "astats=measure_overall=RMS_level:measure_perchannel=none")
        err = run_ffmpeg(["-ss", str(start), "-t", "0.6", "-i", out, "-af", af, "-f", "null",
                          "-"], loglevel="info")
        return float(re.findall(r"RMS level dB: (-?[\d.]+|-inf)", err)[-1].replace("-inf", "-200"))

    assert rms(0.2, 300) > -35 and rms(1.2, 300) < -60  # voice gone inside the range
    assert rms(1.2, 1000) > -25 and rms(0.2, 1000) < -60  # tone only inside the range
