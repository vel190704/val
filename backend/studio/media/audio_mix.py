"""Audio mix: per-track gain/mute/fades, timeline placement, music with sidechain ducking,
master fades, then two-pass EBU R128 loudness normalisation (-14 LUFS, TP -1 dBTP default).

`build_premix` is pure (inputs -> ffmpeg args) and unit-tested; `render_mix` runs it.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from studio.media.ffmpeg import run_ffmpeg
from studio.schema.audio import Ducking, Loudness

SR = 48000


@dataclass(frozen=True)
class MixTrack:
    """One audio stream placed on the clip timeline (0 = clip start)."""

    id: str
    path: Path
    stream: str  # ffmpeg stream spec within the file, e.g. "3" (absolute index) or "a:0"
    seek_ms: int = 0  # where to start reading in the file
    start_ms: int = 0  # timeline position
    gain_db: float = 0.0
    fade_in_ms: int = 0
    fade_out_ms: int = 0
    kind: str = "source"
    label: str | None = None
    loop: bool = False
    length_ms: int | None = None  # play at most this much of the file (sfx bounded by end_ms)
    fade_out_end_ms: int | None = None  # D-068: the fade-out ends here (output), not at the end
    mute_ranges: tuple[tuple[int, int], ...] = ()  # output time: silenced (profanity bleep)


@dataclass
class MixPlan:
    args: list = field(default_factory=list)
    graph: str = ""
    sidechain_ids: list[str] = field(default_factory=list)


def _s(ms: float) -> str:
    return f"{ms / 1000:.3f}"


def duck_ratio(ducking: Ducking, sc_level_db: float = -20.0, threshold_db: float = -36.0) -> float:
    """Compressor ratio that roughly turns music_gain_normal into music_gain_ducked while a
    sidechain voice at ~sc_level_db is present. Approximate by nature (depends on voice level)."""
    if ducking.music_gain_ducked <= 0:
        return 20.0
    target_gr = 20 * math.log10(ducking.music_gain_normal / ducking.music_gain_ducked)
    over = sc_level_db - threshold_db
    if target_gr <= 0:
        return 1.0
    if target_gr >= over:
        return 20.0
    return round(min(20.0, max(1.0, 1 / (1 - target_gr / over))), 2)


# tracks recorded alongside the gameplay: they follow the edit list (teaser, replays, ramps)
CLIP_TIMELINE_KINDS = ("source", "speaker")


@dataclass(frozen=True)
class EditSpan:
    """One piece of the edit list for source audio: clip range at `speed` (0 = silence)."""

    src_start_ms: int
    src_end_ms: int
    speed: float
    out_ms: int


def atempo_chain(speed: float) -> list[str]:
    """atempo takes 0.5–100 per instance; chain halves for slower speeds."""
    steps = []
    while speed < 0.5 - 1e-9:
        steps.append("atempo=0.5")
        speed /= 0.5
    if abs(speed - 1) > 1e-9:
        steps.append(f"atempo={speed:g}")
    return steps


def edited_source_graph(in_label: str, out_label: str, clip_ms: int, edit: list[EditSpan],
                        k: int, lead_ms: int = 0) -> str:
    """Re-time a source stream (clip timeline) into output time: teaser/replay/ramp pieces are
    trimmed + atempo'd, freeze pieces are silence; all concatenated in order."""
    fmt = f"aresample={SR},aformat=sample_fmts=fltp:channel_layouts=stereo"
    playing = [i for i, e in enumerate(edit) if e.speed > 0]
    parts = []
    delay = f",adelay={lead_ms}:all=1" if lead_ms > 0 else ""
    head = (f"{in_label}{fmt}{delay},apad=whole_dur={_s(clip_ms)},atrim=0:{_s(clip_ms)},"
            "asetpts=N/SR/TB")
    if playing:
        head += f",asplit={len(playing)}" + "".join(f"[e{k}s{i}]" for i in playing)
    else:
        head += ",anullsink"
    parts.append(head)
    for i, e in enumerate(edit):
        fit = f"apad=whole_dur={_s(e.out_ms)},atrim=0:{_s(e.out_ms)},asetpts=N/SR/TB"
        if e.speed > 0:
            steps = [f"atrim={_s(e.src_start_ms)}:{_s(e.src_end_ms)}", "asetpts=N/SR/TB",
                     *atempo_chain(e.speed), fit]
            parts.append(f"[e{k}s{i}]{','.join(steps)}[e{k}p{i}]")
        else:
            parts.append(f"aevalsrc=0|0:s={SR}:d={_s(e.out_ms)},"
                         f"aformat=sample_fmts=fltp:channel_layouts=stereo,{fit}[e{k}p{i}]")
    parts.append("".join(f"[e{k}p{i}]" for i in range(len(edit)))
                 + f"concat=n={len(edit)}:v=0:a=1{out_label}")
    return ";".join(parts)


def ranges_expr(ranges: tuple[tuple[int, int], ...] | list[tuple[int, int]]) -> str:
    """ffmpeg expression true inside any range (seconds). Used inside '...' quotes."""
    return "+".join(f"between(t,{_s(a)},{_s(b)})" for a, b in ranges)


def bleep_tone_chain(ranges: list[tuple[int, int]], dur_ms: int, level: float = 0.2) -> str:
    """A 1 kHz tone, audible only inside `ranges` (output time)."""
    wave = f"{level:g}*sin(2*PI*1000*t)"
    return (f"aevalsrc='{wave}|{wave}':s={SR}:d={_s(dur_ms)},"
            "aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume=0:enable='not({ranges_expr(ranges)})'")


def _track_chain(t: MixTrack, dur_ms: int, *, edited: bool = False) -> str:
    steps = [] if edited else [f"aresample={SR}", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if t.length_ms and not edited:
        steps += [f"atrim=0:{_s(t.length_ms)}", "asetpts=N/SR/TB"]
    if t.start_ms > 0 and not edited:
        steps.append(f"adelay={t.start_ms}:all=1")
    steps += [f"apad=whole_dur={_s(dur_ms)}", f"atrim=0:{_s(dur_ms)}", "asetpts=N/SR/TB"]
    if t.gain_db:
        steps.append(f"volume={t.gain_db:g}dB")
    if t.fade_in_ms:
        steps.append(f"afade=t=in:st={_s(t.start_ms)}:d={_s(t.fade_in_ms)}")
    if t.fade_out_ms:
        end = dur_ms if t.fade_out_end_ms is None else min(dur_ms, t.fade_out_end_ms)
        steps.append(f"afade=t=out:st={_s(max(0, end - t.fade_out_ms))}:d={_s(t.fade_out_ms)}")
    if t.mute_ranges:
        steps.append(f"volume=0:enable='{ranges_expr(t.mute_ranges)}'")
    return ",".join(steps)


def build_premix(
    tracks: list[MixTrack], dur_ms: int, *, music: MixTrack | None = None,
    music_fade_in_ms: int = 0, music_fade_out_ms: int = 0,
    ducking: Ducking | None = None, master_fade_in_ms: int = 0, master_fade_out_ms: int = 0,
    edit: list[EditSpan] | None = None, clip_ms: int | None = None,
    bleep_tone: list[tuple[int, int]] | None = None,
) -> MixPlan:
    """ffmpeg input args + filter_complex producing [mix] (48 kHz stereo float), `dur_ms` long.

    With `edit` (the edit list), `source` tracks are re-timed from the clip timeline
    (`clip_ms` long) into output time; every other track is already placed in output time."""
    plan = MixPlan()
    inputs: dict[tuple[str, int, bool], int] = {}

    def input_for(t: MixTrack) -> int:
        key = (str(t.path), t.seek_ms, t.loop)
        if key not in inputs:
            inputs[key] = len(inputs)
            if t.loop:
                plan.args += ["-stream_loop", "-1"]
            if t.seek_ms:
                plan.args += ["-ss", _s(t.seek_ms)]
            plan.args += ["-i", t.path]
        return inputs[key]

    ducking = ducking or Ducking(enabled=False)
    chains: list[str] = []
    labels: list[str] = []
    sc_labels: list[str] = []
    duck_keys = set(ducking.duck_under)
    want_duck = bool(music and ducking.enabled)
    for k, t in enumerate(tracks):
        idx = input_for(t)
        src = f"[{idx}:{t.stream}]"
        if edit and t.kind in CLIP_TIMELINE_KINDS:
            chains.append(edited_source_graph(src, f"[ed{k}]", clip_ms or dur_ms, edit, k,
                                              lead_ms=t.start_ms))
            src = f"[ed{k}]"
            chain = _track_chain(t, dur_ms, edited=True)
        else:
            chain = _track_chain(t, dur_ms)
        is_sc = want_duck and (t.kind in duck_keys or (t.label or "") in duck_keys)
        if is_sc:
            chains.append(f"{src}{chain},asplit=2[t{k}][sc{k}]")
            sc_labels.append(f"[sc{k}]")
            plan.sidechain_ids.append(t.id)
        else:
            chains.append(f"{src}{chain}[t{k}]")
        labels.append(f"[t{k}]")

    if music:
        idx = input_for(music)
        normal = ducking.music_gain_normal if ducking.enabled else 1.0
        m = MixTrack(**{**music.__dict__, "fade_in_ms": music_fade_in_ms,
                        "fade_out_ms": music_fade_out_ms})
        chain = _track_chain(m, dur_ms) + f",volume={normal:g}"
        if sc_labels:
            chains.append(f"[{idx}:{music.stream}]{chain}[mus]")
            sc = "".join(sc_labels)
            if len(sc_labels) > 1:
                chains.append(f"{sc}amix=inputs={len(sc_labels)}:normalize=0[scmix]")
                sc = "[scmix]"
            chains.append(
                f"[mus]{sc}sidechaincompress=threshold=0.0158:ratio={duck_ratio(ducking)}"
                f":attack={ducking.attack_ms}:release={ducking.release_ms}:makeup=1[musd]")
            labels.append("[musd]")
        else:
            chains.append(f"[{idx}:{music.stream}]{chain}[musd]")
            labels.append("[musd]")

    if bleep_tone:
        chains.append(f"{bleep_tone_chain(bleep_tone, dur_ms)}[bleep]")
        labels.append("[bleep]")

    if not labels:  # everything muted: still produce a silent track of the right length
        plan.args += ["-f", "lavfi", "-t", _s(dur_ms), "-i",
                      f"anullsrc=r={SR}:cl=stereo"]
        chains.append(f"[{len(inputs)}:a]asetpts=N/SR/TB[mixraw]")
    elif len(labels) == 1:
        chains.append(f"{labels[0]}anull[mixraw]")
    else:
        chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0"
                      f":dropout_transition=0:duration=longest[mixraw]")
    master = [f"atrim=0:{_s(dur_ms)}"]
    if master_fade_in_ms:
        master.append(f"afade=t=in:st=0:d={_s(master_fade_in_ms)}")
    if master_fade_out_ms:
        master.append(f"afade=t=out:st={_s(max(0, dur_ms - master_fade_out_ms))}"
                      f":d={_s(master_fade_out_ms)}")
    chains.append(f"[mixraw]{','.join(master)}[mix]")
    plan.graph = ";".join(chains)
    return plan


_LOUDNORM_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.S)


def parse_loudnorm(stderr: str) -> dict:
    m = _LOUDNORM_JSON.findall(stderr)
    if not m:
        raise ValueError("no loudnorm measurement in ffmpeg output")
    return json.loads(m[-1])


def loudnorm_pass2_filter(measured: dict, ln: Loudness, lra: float = 11.0,
                          ceiling_db: float | None = None) -> str:
    """Pass 2 (linear when it fits; loudnorm falls back to dynamic limiting when the gain
    would push the true peak over the ceiling). `ceiling_db` overrides the true-peak ceiling
    (E1)."""
    tp = ln.true_peak_db if ceiling_db is None else ceiling_db
    return (
        f"loudnorm=I={ln.target_lufs:g}:TP={tp:g}:LRA={lra:g}"
        f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}:linear=true:print_format=summary"
    )


def render_mix(plan: MixPlan, dur_ms: int, out_wav: Path, loudness: Loudness,
               work_dir: Path, keep_premix: bool = False) -> dict:
    """Premix -> measure -> normalise. Returns a small loudness report. `keep_premix` leaves
    premix.wav for `encode_peak_safe` to renormalise from (the caller deletes it)."""
    work_dir.mkdir(parents=True, exist_ok=True)
    premix = work_dir / "premix.wav"
    run_ffmpeg([*plan.args, "-filter_complex", plan.graph, "-map", "[mix]",
                "-c:a", "pcm_f32le", "-ar", str(SR), premix], duration_ms=dur_ms)
    report: dict = {"normalized": False}
    if loudness.enabled:
        err = run_ffmpeg(["-i", premix, "-af",
                          f"loudnorm=I={loudness.target_lufs:g}:TP={loudness.true_peak_db:g}"
                          ":LRA=11:print_format=json", "-f", "null", "-"], loglevel="info")
        m = parse_loudnorm(err)
        report["measured"] = m
        silent = m["input_i"] in ("-inf", "inf") or float(m["input_i"]) < -70
        if not silent:
            normalize_to(premix, m, loudness, out_wav)
            report["normalized"] = True
    if not report["normalized"]:
        run_ffmpeg(["-i", premix, "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "2", out_wav])
    if keep_premix:
        report["premix"] = str(premix)
    else:
        premix.unlink(missing_ok=True)
    return report


def normalize_to(premix: Path, measured: dict, loudness: Loudness, out_wav: Path,
                 ceiling_db: float | None = None) -> None:
    run_ffmpeg(["-i", premix, "-af",
                loudnorm_pass2_filter(measured, loudness, ceiling_db=ceiling_db)
                + f",aresample={SR}",
                "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "2", out_wav])


# --- E1: true peak of the *encoded* audio ---------------------------------------------------
# AAC adds quantisation noise, so the encoded true peak can exceed the PCM mix's (by 1-3 dB on
# dense, limited game audio). The final file is measured; when it is over the ceiling, loudnorm
# is asked for a lower ceiling (it limits peaks and keeps the loudness), and only when that
# isn't enough is the whole mix turned down.
TP_TOLERANCE_DB = 0.05
CEILING_RANGE_DB = 6.0   # never ask loudnorm for a ceiling more than 6 dB under the target
MAX_CEILING_STEPS = 3


def peak_fix_step(tp: float | None, target: float, ceiling: float, can_renormalize: bool,
                  ceiling_steps: int) -> tuple[str, float] | None:
    """After measuring the encoded audio: None (fine), ("ceiling", new loudnorm ceiling) or
    ("gain", dB to add, negative)."""
    if tp is None or tp <= target + TP_TOLERANCE_DB:
        return None
    over = tp - target
    new = round(ceiling - over - 0.2, 2)
    if can_renormalize and ceiling_steps < MAX_CEILING_STEPS and new >= target - CEILING_RANGE_DB:
        return ("ceiling", new)
    return ("gain", -round(over + 0.1, 2))


def mux_args(video: Path, wav: Path, out: Path, *, bitrate_kbps: int, dur_ms: int,
             gain_db: float = 0.0) -> list:
    af = ["-af", f"volume={gain_db:g}dB"] if gain_db else []
    return ["-i", video, "-i", wav, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", *af,
            "-c:a", "aac", "-b:a", f"{bitrate_kbps}k", "-ar", str(SR),
            "-t", f"{dur_ms / 1000:.3f}", "-movflags", "+faststart", out]


def encode_peak_safe(video: Path, mix_wav: Path, out: Path, *, bitrate_kbps: int, dur_ms: int,
                     loudness: Loudness, mix_report: dict, max_passes: int = 6) -> dict:
    """Mux video + AAC audio, measure the encoded true peak and correct it (see above).
    Returns {"passes", "true_peak_dbtp", "ceiling_db", "gain_db"} for the render report."""
    target = loudness.true_peak_db
    premix = mix_report.get("premix")
    measured = mix_report.get("measured")
    can = bool(loudness.enabled and mix_report.get("normalized") and premix and measured)
    ceiling, gain, steps, tp = target, 0.0, 0, None
    passes = 0
    for passes in range(1, max_passes + 1):  # noqa: B007
        run_ffmpeg(mux_args(video, mix_wav, out, bitrate_kbps=bitrate_kbps, dur_ms=dur_ms,
                            gain_db=gain))
        if not loudness.enabled:
            break
        tp = measure_loudness(out)["true_peak_dbtp"]
        step = peak_fix_step(tp, target, ceiling, can, steps)
        if step is None:
            break
        if step[0] == "ceiling":
            ceiling, steps = step[1], steps + 1
            normalize_to(Path(premix), measured, loudness, mix_wav, ceiling_db=ceiling)
        else:
            gain = round(gain + step[1], 2)
    return {"passes": passes, "true_peak_dbtp": tp, "ceiling_db": ceiling, "gain_db": gain}


_EBU_I = re.compile(r"Integrated loudness:\s*\n\s*I:\s*(-?[\d.]+|-inf) LUFS")
_EBU_TP = re.compile(r"True peak:\s*\n\s*Peak:\s*(-?[\d.]+|-inf) dBFS")


def measure_loudness(path: Path, stream: str = "a:0") -> dict:
    """Integrated loudness (LUFS) + true peak (dBTP) via ebur128."""
    err = run_ffmpeg(["-i", path, "-map", f"0:{stream}", "-af", "ebur128=peak=true",
                      "-f", "null", "-"], loglevel="info")
    i = _EBU_I.search(err)
    tp = _EBU_TP.search(err)

    def num(m: re.Match | None) -> float | None:
        if not m or m.group(1) == "-inf":
            return None
        return float(m.group(1))

    return {"integrated_lufs": num(i), "true_peak_dbtp": num(tp)}
