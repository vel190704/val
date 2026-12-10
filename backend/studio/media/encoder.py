"""H.264 encoder selection: NVENC when it actually works, libx264 otherwise.

Detection runs a real 0.1 s encode — an encoder can be listed by `ffmpeg -encoders` and still fail
(no driver, no free NVENC session). Override with STUDIO_FORCE_ENCODER=libx264|h264_nvenc.
"""

from __future__ import annotations

import functools
import logging
import os
import subprocess
from typing import Literal

log = logging.getLogger("studio.encoder")

Encoder = Literal["h264_nvenc", "libx264"]
Speed = Literal["fast", "quality"]


@functools.cache
def detect_h264_encoder() -> Encoder:
    from studio.config import get_settings

    forced = os.environ.get("STUDIO_FORCE_ENCODER") or get_settings().force_encoder
    if forced in ("h264_nvenc", "libx264"):
        return forced  # type: ignore[return-value]
    argv = [
        "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1",
        "-c:v", "h264_nvenc", "-f", "null", "-",
    ]
    try:
        ok = subprocess.run(argv, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    enc: Encoder = "h264_nvenc" if ok else "libx264"
    log.info("h264 encoder: %s", enc)
    return enc


def h264_args(encoder: Encoder, quality: int = 20, speed: Speed = "quality") -> list[str]:
    """Video codec args. `quality` is CQ for NVENC / CRF for x264 (lower = better)."""
    if encoder == "h264_nvenc":
        preset = "p5" if speed == "quality" else "p2"
        return [
            "-c:v", "h264_nvenc", "-preset", preset, "-tune", "hq",
            "-rc", "vbr", "-cq", str(quality), "-b:v", "0",
            "-profile:v", "high", "-pix_fmt", "yuv420p",
        ]
    preset = "medium" if speed == "quality" else "veryfast"
    return [
        "-c:v", "libx264", "-preset", preset, "-crf", str(quality),
        "-profile:v", "high", "-pix_fmt", "yuv420p",
    ]
