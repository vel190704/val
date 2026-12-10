"""540p browser proxy: H.264 + AAC in MP4 with faststart and 1 s GOPs for snappy scrubbing.

The proxy is always CFR at the source's nominal rate so preview time == project time.
All audio tracks are kept (browsers play the first; the editor can switch later).
"""

from __future__ import annotations

from pathlib import Path

from studio.media.encoder import Encoder, h264_args
from studio.media.probe import ProbeResult


def proxy_args(
    src: Path, dst: Path, info: ProbeResult, encoder: Encoder, height: int = 540,
    audio_outputs: dict[int, Path] | None = None,
) -> list:
    """`audio_outputs` {stream_index: path.m4a}: extra outputs in the same pass (one read of a
    possibly slow NTFS source) so the browser preview can mix tracks individually."""
    if info.video is None:
        raise ValueError("proxy needs a video stream")
    fps = info.video.cfr_fps
    args: list = ["-i", src, "-map", f"0:{info.video.index}"]
    for a in info.audio:
        args += ["-map", f"0:{a.index}"]
    args += [
        "-vf", f"scale=-2:'min({height},ih)':flags=bicubic",
        "-fps_mode", "cfr", "-r", str(fps), "-g", str(fps),
        *h264_args(encoder, quality=28, speed="fast"),
    ]
    if info.audio:
        args += ["-c:a", "aac", "-b:a", "128k", "-ac", "2", "-ar", "48000"]
    args += ["-sn", "-dn", "-map_metadata", "-1", "-movflags", "+faststart", dst]
    for idx, path in (audio_outputs or {}).items():
        args += ["-map", f"0:{idx}", "-vn", "-c:a", "aac", "-b:a", "96k", "-ac", "2",
                 "-ar", "48000", "-movflags", "+faststart", path]
    return args
