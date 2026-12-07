"""`studio probe`: container/stream metadata with VFR detection.

Header frame rates are not trustworthy (MKV reports avg_frame_rate == r_frame_rate even for VFR
content), so we also sample real packet timestamps from the first seconds of the video stream.
"""

from __future__ import annotations

import json
import statistics
from fractions import Fraction
from pathlib import Path

from pydantic import BaseModel

from studio.media.ffmpeg import ffprobe_json

STANDARD_FPS = (23.976, 24, 25, 29.97, 30, 48, 50, 59.94, 60, 120, 144)
VFR_SCAN_SECONDS = 10


class VideoInfo(BaseModel):
    index: int
    codec: str
    width: int
    height: int
    pix_fmt: str | None
    r_frame_rate: str
    avg_frame_rate: str
    fps: float  # best estimate of the nominal rate
    cfr_fps: int  # integer fps to normalize to (output fps = source fps)
    is_vfr: bool
    vfr_reason: str | None = None
    rotation: int = 0


class AudioInfo(BaseModel):
    index: int  # absolute stream index in the container (ffmpeg -map 0:<index>)
    audio_index: int  # n-th audio stream (ffmpeg -map 0:a:<n>)
    codec: str
    channels: int
    channel_layout: str | None
    sample_rate: int
    duration_ms: int | None
    title: str | None
    language: str | None


class ProbeResult(BaseModel):
    path: str
    container: str
    size_bytes: int
    duration_ms: int
    bit_rate: int | None
    video: VideoInfo | None
    audio: list[AudioInfo]


# ---------------------------------------------------------------- pure helpers (unit-tested)


def parse_rate(rate: str | None) -> float:
    """'30000/1001' -> 29.97; '0/0', None, garbage -> 0.0."""
    if not rate:
        return 0.0
    try:
        f = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        return 0.0
    return float(f) if f > 0 else 0.0


def snap_fps(fps: float) -> float:
    """Snap a measured rate to the nearest standard rate if within 2%; else round to 3 dp."""
    if fps <= 0:
        return 0.0
    best = min(STANDARD_FPS, key=lambda s: abs(s - fps))
    return float(best) if abs(best - fps) / best < 0.02 else round(fps, 3)


def seconds_to_ms(value: str | float | None) -> int | None:
    if value in (None, "", "N/A"):
        return None
    return round(float(value) * 1000)


def detect_vfr(pts_s: list[float], nominal_fps: float) -> tuple[bool, str | None, float]:
    """Decide VFR from sampled video packet timestamps (seconds, any order).

    Returns (is_vfr, reason, measured_fps). Tolerates container timestamp rounding (MKV stores ms,
    so a 60 fps stream shows 16/17 ms gaps) and a few isolated dropped frames.
    """
    pts = sorted(set(pts_s))
    if len(pts) < 3:
        return False, None, nominal_fps
    deltas = [b - a for a, b in zip(pts, pts[1:], strict=False)]
    median = statistics.median(deltas)
    measured = 1 / median if median > 0 else nominal_fps
    ref = 1 / nominal_fps if nominal_fps > 0 else median
    tol = max(0.0015, 0.10 * ref)
    off = [d for d in deltas if abs(d - ref) > tol]
    share = len(off) / len(deltas)
    if share > 0.02:
        return (
            True,
            f"{share:.0%} of frame gaps deviate from {1000 * ref:.2f} ms "
            f"(min {1000 * min(deltas):.2f} ms, max {1000 * max(deltas):.2f} ms)",
            measured,
        )
    return False, None, measured


def build_result(path: Path, data: dict, pts_s: list[float] | None) -> ProbeResult:
    """Turn ffprobe JSON (+ optional sampled packet pts) into a ProbeResult."""
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video: VideoInfo | None = None
    audio: list[AudioInfo] = []

    for s in streams:
        ctype = s.get("codec_type")
        tags = s.get("tags", {}) or {}
        disp = s.get("disposition", {}) or {}
        if ctype == "video" and video is None and not disp.get("attached_pic"):
            r, avg = parse_rate(s.get("r_frame_rate")), parse_rate(s.get("avg_frame_rate"))
            nominal = snap_fps(r if 0 < r <= 240 else avg)
            is_vfr, reason = False, None
            if r and avg and abs(r - avg) / r > 0.01:
                is_vfr, reason = True, f"r_frame_rate {r:.3f} != avg_frame_rate {avg:.3f}"
            if pts_s:
                v, why, measured = detect_vfr(pts_s, nominal or 0.0)
                if not nominal:
                    nominal = snap_fps(measured)
                if v and not is_vfr:
                    is_vfr, reason = True, why
            rotation = 0
            for sd in s.get("side_data_list", []) or []:
                if "rotation" in sd:
                    rotation = int(sd["rotation"])
            video = VideoInfo(
                index=s["index"],
                codec=s.get("codec_name", "unknown"),
                width=int(s.get("width", 0)),
                height=int(s.get("height", 0)),
                pix_fmt=s.get("pix_fmt"),
                r_frame_rate=s.get("r_frame_rate", "0/0"),
                avg_frame_rate=s.get("avg_frame_rate", "0/0"),
                fps=nominal,
                cfr_fps=max(1, round(nominal)) if nominal else 30,
                is_vfr=is_vfr,
                vfr_reason=reason,
                rotation=rotation,
            )
        elif ctype == "audio":
            audio.append(
                AudioInfo(
                    index=s["index"],
                    audio_index=len(audio),
                    codec=s.get("codec_name", "unknown"),
                    channels=int(s.get("channels", 0)),
                    channel_layout=s.get("channel_layout"),
                    sample_rate=int(s.get("sample_rate", 0)),
                    duration_ms=seconds_to_ms(s.get("duration")),
                    title=tags.get("title") or tags.get("TITLE"),
                    language=tags.get("language"),
                )
            )

    br = fmt.get("bit_rate")
    return ProbeResult(
        path=str(path),
        container=fmt.get("format_name", "unknown"),
        size_bytes=int(fmt.get("size") or path.stat().st_size),
        duration_ms=seconds_to_ms(fmt.get("duration")) or 0,
        bit_rate=int(br) if br not in (None, "N/A") else None,
        video=video,
        audio=audio,
    )


# ---------------------------------------------------------------- ffprobe calls


def sample_video_pts(path: Path, seconds: int = VFR_SCAN_SECONDS) -> list[float]:
    out = ffprobe_json([
        "-select_streams", "v:0", "-read_intervals", f"%+{seconds}",
        "-show_entries", "packet=pts_time", "-of", "csv=p=0", path,
    ])
    pts = []
    for line in out.splitlines():
        line = line.strip().rstrip(",")
        if line and line != "N/A":
            try:
                pts.append(float(line))
            except ValueError:
                continue
    return pts


def probe(path: str | Path, *, scan_vfr: bool = True) -> ProbeResult:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(path)
    data = json.loads(
        ffprobe_json(["-print_format", "json", "-show_format", "-show_streams", path])
    )
    has_video = any(s.get("codec_type") == "video" for s in data.get("streams", []))
    pts = sample_video_pts(path) if (scan_vfr and has_video) else None
    return build_result(path, data, pts)
