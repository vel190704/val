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


def _track_chain(t: MixTrack, dur_ms: int) -> str:
    steps = [f"aresample={SR}", "aformat=sample_fmts=fltp:channel_layouts=stereo"]
    if t.start_ms > 0:
        steps.append(f"adelay={t.start_ms}:all=1")
    steps += [f"apad=whole_dur={_s(dur_ms)}", f"atrim=0:{_s(dur_ms)}", "asetpts=N/SR/TB"]
    if t.gain_db:
        steps.append(f"volume={t.gain_db:g}dB")
    if t.fade_in_ms:
        steps.append(f"afade=t=in:st={_s(t.start_ms)}:d={_s(t.fade_in_ms)}")
    if t.fade_out_ms:
        steps.append(f"afade=t=out:st={_s(max(0, dur_ms - t.fade_out_ms))}:d={_s(t.fade_out_ms)}")
    return ",".join(steps)


def build_premix(
    tracks: list[MixTrack], dur_ms: int, *, music: MixTrack | None = None,
    music_fade_in_ms: int = 0, music_fade_out_ms: int = 0,
    ducking: Ducking | None = None, master_fade_in_ms: int = 0, master_fade_out_ms: int = 0,
) -> MixPlan:
    """ffmpeg input args + filter_complex producing [mix] (48 kHz stereo float)."""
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
        chain = _track_chain(t, dur_ms)
        is_sc = want_duck and (t.kind in duck_keys or (t.label or "") in duck_keys)
        if is_sc:
            chains.append(f"[{idx}:{t.stream}]{chain},asplit=2[t{k}][sc{k}]")
            sc_labels.append(f"[sc{k}]")
            plan.sidechain_ids.append(t.id)
        else:
            chains.append(f"[{idx}:{t.stream}]{chain}[t{k}]")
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


def loudnorm_pass2_filter(measured: dict, ln: Loudness, lra: float = 11.0) -> str:
    return (
        f"loudnorm=I={ln.target_lufs:g}:TP={ln.true_peak_db:g}:LRA={lra:g}"
        f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}:linear=true:print_format=summary"
    )


def render_mix(plan: MixPlan, dur_ms: int, out_wav: Path, loudness: Loudness,
               work_dir: Path) -> dict:
    """Premix -> measure -> normalise. Returns a small loudness report."""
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
            run_ffmpeg(["-i", premix, "-af",
                        loudnorm_pass2_filter(m, loudness) + f",aresample={SR}",
                        "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "2", out_wav])
            report["normalized"] = True
    if not report["normalized"]:
        run_ffmpeg(["-i", premix, "-c:a", "pcm_s16le", "-ar", str(SR), "-ac", "2", out_wav])
    premix.unlink(missing_ok=True)
    return report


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
