"""Output validation (ffprobe + full decode) and image-similarity helpers for golden tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

from pydantic import BaseModel

from studio.media.audio_mix import measure_loudness
from studio.media.ffmpeg import FFmpegError, ffprobe_json, run_ffmpeg
from studio.media.probe import parse_rate


class Check(BaseModel):
    name: str
    ok: bool
    expected: str | None = None
    actual: str | None = None
    # a failed warning is shown to the creator but doesn't fail the render
    warning: bool = False


SILENT_BELOW_LUFS = -60.0


class ValidationReport(BaseModel):
    path: str
    ok: bool
    checks: list[Check]
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    duration_ms: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    size_bytes: int | None = None
    loudness: dict | None = None


def validate_output(
    path: str | Path, *, width: int, height: int, fps: int, duration_ms: int,
    expect_audio: bool = True, target_lufs: float | None = -14.0,
    true_peak_db: float | None = -1.0, full_decode: bool = True,
    peak_fix: dict | None = None,
) -> ValidationReport:
    path = Path(path)
    rep = ValidationReport(path=str(path), ok=False, checks=[])
    checks = rep.checks  # append to the model's own list (pydantic copies inputs)
    if not path.is_file():
        checks.append(Check(name="exists", ok=False))
        return rep
    data = json.loads(ffprobe_json(["-print_format", "json", "-show_format", "-show_streams",
                                    path]))
    v = next((s for s in data["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in data["streams"] if s.get("codec_type") == "audio"), None)
    rep.size_bytes = int(data["format"].get("size", 0))
    rep.duration_ms = round(float(data["format"].get("duration", 0)) * 1000)
    checks.append(Check(name="has_video", ok=v is not None))
    if v:
        rep.width, rep.height = v.get("width"), v.get("height")
        rep.fps = round(parse_rate(v.get("avg_frame_rate")) or parse_rate(v.get("r_frame_rate")),
                        3)
        rep.video_codec = v.get("codec_name")
        checks.append(Check(name="dimensions", ok=(rep.width, rep.height) == (width, height),
                            expected=f"{width}x{height}", actual=f"{rep.width}x{rep.height}"))
        checks.append(Check(name="fps", ok=abs((rep.fps or 0) - fps) < 0.01,
                            expected=str(fps), actual=str(rep.fps)))
        checks.append(Check(name="codec", ok=rep.video_codec == "h264", expected="h264",
                            actual=rep.video_codec))
        checks.append(Check(name="pix_fmt", ok=v.get("pix_fmt") == "yuv420p",
                            expected="yuv420p", actual=v.get("pix_fmt")))
    frame_ms = 1000 / fps
    checks.append(Check(name="duration", ok=abs(rep.duration_ms - duration_ms) <= frame_ms + 1,
                        expected=f"{duration_ms}±{frame_ms:.1f} ms",
                        actual=f"{rep.duration_ms} ms"))
    if expect_audio:
        rep.audio_codec = a.get("codec_name") if a else None
        checks.append(Check(name="has_audio", ok=a is not None, actual=rep.audio_codec))
        if a:
            rep.loudness = measure_loudness(path)
            i = rep.loudness["integrated_lufs"]
            # an audio stream full of silence (e.g. every track muted) still "has audio"
            checks.append(Check(name="audible", ok=i is not None and i > SILENT_BELOW_LUFS,
                                warning=True, expected="sound in the mix",
                                actual="silent" if i is None or i <= SILENT_BELOW_LUFS
                                else f"{i} LUFS"))
        if a and target_lufs is not None:
            i, tp = rep.loudness["integrated_lufs"], rep.loudness["true_peak_dbtp"]
            ok = i is not None and abs(i - target_lufs) <= 1.5
            lowered = bool(peak_fix and (peak_fix.get("gain_db") or
                                         (true_peak_db is not None and
                                          (peak_fix.get("ceiling_db") or 0) < true_peak_db)))
            quiet_for_peak = (not ok and i is not None and i < target_lufs and lowered)
            # E1: a Short made quieter to keep the encoded true peak under the ceiling is a
            # warning (the peak rule wins), not a failure
            checks.append(Check(
                name="loudness", ok=ok, warning=quiet_for_peak,
                expected=f"{target_lufs}±1.5 LUFS",
                actual=f"{i} LUFS" + (" (peaks limited / turned down to keep the true peak "
                                      "under the ceiling after AAC)" if quiet_for_peak else "")))
            if true_peak_db is not None:
                # the encoded audio is measured and corrected before this (E1); 0.1 dB for rounding
                checks.append(Check(name="true_peak", ok=tp is None or tp <= true_peak_db + 0.1,
                                    expected=f"≤{true_peak_db} dBTP (after AAC)",
                                    actual=f"{tp} dBTP"))
    from studio.render import qa  # (qa imports Check from here)

    if v and a:
        checks.append(qa.av_sync_check(v, a))
    if full_decode:
        # one decode pass: any decode error fails it; blackdetect rides along (A3)
        try:
            err = run_ffmpeg(["-xerror", "-i", path, "-vf", qa.blackdetect_filter(),
                              "-f", "null", "-"], loglevel="info")
            checks.append(Check(name="full_decode", ok=True))
            checks.append(qa.black_check(qa.parse_black(err)))
        except FFmpegError as e:
            checks.append(Check(name="full_decode", ok=False, actual=e.stderr[-500:]))
    rep.ok = bool(checks) and all(c.ok or c.warning for c in checks)
    return rep


# ---------------------------------------------------------------- golden-frame helpers

_SSIM = re.compile(r"All:([\d.]+)")


def extract_frame(video: str | Path, t_ms: int, out_png: str | Path,
                  size: tuple[int, int] | None = (270, 480)) -> Path:
    vf = ["-vf", f"scale={size[0]}:{size[1]}:flags=area"] if size else []
    run_ffmpeg(["-ss", f"{t_ms / 1000:.3f}", "-i", video, *vf, "-frames:v", "1", "-update", "1",
                out_png])
    return Path(out_png)


def ssim(a: str | Path, b: str | Path) -> float:
    err = run_ffmpeg(["-i", a, "-i", b, "-lavfi", "[0:v][1:v]ssim", "-f", "null", "-"],
                     loglevel="info")
    m = _SSIM.findall(err)
    if not m:
        raise ValueError("ssim: no score in ffmpeg output")
    return float(m[-1])
