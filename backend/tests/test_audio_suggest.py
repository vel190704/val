"""F6: music / drops / SFX / level suggestions from the moments' context, and music drops in
the mix (render) and the edit list."""

import re

import pytest

from studio import audio_suggest as au
from studio.analysis import context as cx
from studio.media.audio_mix import MixTrack, build_premix
from studio.schema import Composition
from studio.timeline import build_edit_list, music_drop_ranges
from tests.test_memes import asset, cand, fact, ref


def comp(music=None, tracks=(), hooks=None, overlays=(), ducking=None):
    d = {"project": {"id": "p"}, "sources": [{"id": "s", "path": "a.mkv"}],
         "clip": {"source_id": "s", "in_ms": 0, "out_ms": 12000},
         "audio": {"tracks": list(tracks)}, "overlays": list(overlays)}
    if music:
        d["audio"]["music"] = music
    if ducking:
        d["audio"]["ducking"] = ducking
    if hooks:
        d["hooks"] = hooks
    return Composition.model_validate(d)


def music(id_, mood="hype", bpm=120.0, offset=0, licence="CC0", tags=()):
    return au.MusicInfo(id_, id_, licence, None, None, list(tags), [], bpm, offset, mood)


def ctx_clutch():
    return cx.describe(*cand([fact("callout_banner", {"text": "clutch"}, 6000),
                              fact("round_end", {"result": "win"}, 6500)]))


def ctx_fail():
    return cx.describe(*cand([fact("round_end", {"result": "loss"}, 5000)],
                             [ref("caption", "laughter", 5600, ["hahaha"])]))


def kinds(out):
    return [x.kind for x in out]


def test_mood_follows_supported_categories_and_nothing_means_no_music():
    mood, _, why = au.short_mood([ctx_clutch()])
    assert mood == "hype" and "CLUTCH" in why[0]
    out, summary, notes = au.suggest([cx.describe(*cand())], comp(), [music("m")], [])
    assert summary["mood"] is None and "music" not in kinds(out)
    assert any("no mood" in n for n in notes)


def test_music_fits_the_mood_with_licence_and_lands_a_beat_on_the_payoff():
    lib = [music("calm", mood="calm"), music("hype"), music("nolic", licence="unknown")]
    out, _, notes = au.suggest([ctx_clutch()], comp(), lib, [])
    ms = [x for x in out if x.kind == "music"]
    assert ms[0].title == "hype" and ms[0].licence == "CC0" and not ms[0].requires_confirm
    assert "nolic" not in [x.title for x in ms] and any("unknown licence" in n for n in notes)
    # payoff = the round end at 6500 ms (output = clip time here); 120 bpm, first beat at 0
    off = ms[0].data["source_offset_ms"]
    assert (6500 + 0 - off) % 500 == 0 and 0 <= off < 500


def test_the_creators_music_is_never_replaced_without_confirming():
    c = comp({"asset_id": "mine", "bpm": 120, "beat_offset_ms": 0})
    out, summary, _ = au.suggest([ctx_clutch()], c, [music("mine", mood="calm"), music("hype")],
                                 [])
    alt = next(x for x in out if x.kind == "music")
    assert alt.requires_confirm and alt.warnings and summary["music"]["asset_id"] == "mine"
    assert all(x.data.get("asset_id") != "mine" for x in out if x.kind == "music")


def test_align_puts_a_beat_on_the_payoff_and_reports_switches():
    c = comp({"asset_id": "mine", "bpm": 120, "beat_offset_ms": 230},
             hooks={"freeze_frames": [{"id": "f", "at_ms": 3000, "hold_ms": 1000}]})
    out, _, _ = au.suggest([ctx_clutch()], c, [music("mine")], [])
    al = next(x for x in out if x.kind == "align")
    el = build_edit_list(c)
    m2 = c.audio.music.model_copy(update={"source_offset_ms": al.data["source_offset_ms"]})
    ph = au.beat_phase_out(m2, el)
    t = el.map(6500)
    assert min((t - ph) % 500, 500 - (t - ph) % 500) < 1
    assert any("switches on the beat" in r for r in al.reasons)
    assert any(x.kind == "beat_note" for x in out)


def test_align_offset_never_goes_negative():
    off, err = au.align_offset(0, 100.0, 500.0, 1000)  # beat 100 ms late-ish -> later file
    assert off >= 0 and (1000 - (100 - off)) % 500 == 0 and err == 100


def test_drops_for_a_fail_and_before_a_punchline_need_music():
    out, _, _ = au.suggest([ctx_fail()], comp(), [], [])
    dr = next(x for x in out if x.kind == "drop")
    assert dr.needs_music and dr.data["start_ms"] == 5000 and dr.data["end_ms"] >= 5900
    laugh = cx.describe(*cand([fact("callout_banner", {"text": "ace"}, 3000)],
                              [ref("caption", "laughter", 3400, ["lmao"])]))
    out, _, _ = au.suggest([laugh], comp({"asset_id": "m", "bpm": 0}), [], [])
    dr = next(x for x in out if x.kind == "drop")
    assert not dr.needs_music and dr.data == {"start_ms": 2800, "end_ms": 3600}


def test_drops_avoid_existing_ones():
    c = comp({"asset_id": "m", "drops": [{"start_ms": 4800, "end_ms": 5500}]})
    out, _, _ = au.suggest([ctx_fail()], c, [], [])
    assert "drop" not in kinds(out)


def test_sfx_fit_the_moment_and_skip_unknown_licences_and_busy_spots():
    lib = [asset("boom", ["fail"], kind="sfx", duration_ms=900),
           asset("airhorn", ["hype"], kind="sfx", licence="?")]
    out, _, notes = au.suggest([ctx_fail()], comp(), [], lib)
    sx = next(x for x in out if x.kind == "sfx")
    assert sx.title == "boom" and sx.data["start_ms"] == 5000 and sx.data["end_ms"] == 5900
    assert any("airhorn" in n for n in notes)
    busy = comp(overlays=[{"id": "x", "type": "sfx", "asset_id": "z", "start_ms": 4500,
                           "end_ms": 5000}])
    assert "sfx" not in kinds(au.suggest([ctx_fail()], busy, [], lib)[0])


def test_level_respects_speech():
    tracks = [{"id": "mic", "kind": "source", "source_id": "s", "stream_index": 1,
               "label": "my_mic"}]
    c = comp({"asset_id": "m", "bpm": 0}, tracks=tracks, ducking={"enabled": False})
    lv = next(x for x in au.suggest([ctx_clutch()], c, [], [])[0] if x.kind == "level")
    assert lv.data["music_gain_normal"] == 0.35 and lv.data["enabled"] is True
    assert "my_mic" in lv.data["duck_under"]
    quiet = comp({"asset_id": "m", "bpm": 0})
    assert "level" not in kinds(au.suggest([ctx_clutch()], quiet, [], [])[0])  # 0.45 ≈ 0.5


def test_drops_map_through_the_edit_list_and_mute_the_music_in_the_mix():
    c = comp({"path": "m.m4a", "drops": [{"start_ms": 4000, "end_ms": 5000}]},
             hooks={"freeze_frames": [{"id": "f", "at_ms": 3000, "hold_ms": 1000}]})
    el = build_edit_list(c)
    assert music_drop_ranges(c, el) == [(5000, 6000)]  # after the 1 s freeze
    mus = MixTrack(id="music", path="m.m4a", stream="a:0", kind="music", loop=True,
                   mute_ranges=tuple(music_drop_ranges(c, el)))
    plan = build_premix([], 13000, music=mus)
    assert "volume=0:enable='between(t,5.000,6.000)'" in plan.graph


@pytest.mark.ffmpeg
def test_a_drop_silences_the_music_in_the_render_mix(tmp_path):
    from studio.media.audio_mix import render_mix
    from studio.media.ffmpeg import run_ffmpeg
    from studio.schema.audio import Ducking, Loudness

    src = tmp_path / "music.wav"
    run_ffmpeg(["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
                "-ac", "2", src])
    mus = MixTrack(id="music", path=src, stream="a:0", kind="music", loop=True,
                   mute_ranges=((1000, 2000),))
    out = tmp_path / "out.wav"
    render_mix(build_premix([], 3000, music=mus, ducking=Ducking(enabled=False)), 3000, out,
               Loudness(enabled=False), tmp_path / "w")

    def rms(start):
        err = run_ffmpeg(["-ss", str(start), "-t", "0.6", "-i", out, "-af",
                          "astats=measure_overall=RMS_level:measure_perchannel=none",
                          "-f", "null", "-"], loglevel="info")
        return float(re.findall(r"RMS level dB: (-?[\d.]+|-inf)", err)[-1].replace("-inf",
                                                                                 "-200"))

    assert rms(0.2) > -30 and rms(2.2) > -30  # loops on both sides
    assert rms(1.2) < -60  # silent inside the drop
