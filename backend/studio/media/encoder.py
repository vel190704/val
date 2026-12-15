"""H.264 encoder selection: NVENC when it actually works, libx264 otherwise.

Detection runs a real 0.1 s encode — an encoder can be listed by `ffmpeg -encoders` and still fail
(no driver, no free NVENC session). Override with STUDIO_FORCE_ENCODER=libx264|h264_nvenc.
"""

from __future__ import annotations

import functools
import logging
import os
import re
import subprocess
from collections.abc import Callable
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


# D-069A: what NVENC says when it can't encode right now (sessions held by OBS / Discord / a game,
# VRAM full, driver reset). Matched on ffmpeg's stderr only, never on the command line.
NVENC_FAILURE = re.compile(
    r"OpenEncodeSession|NV_ENC_ERR|nvenc.*(?:error|fail|unsupported|out of memory)|"
    r"CUDA_ERROR|cuda(?:Init)?.*(?:fail|error)|No capable devices found|"
    r"InitializeEncoder failed|Error while opening encoder|Cannot load lib(?:cuda|nvidia-encode)",
    re.I)


def nvenc_failure(stderr: str) -> str | None:
    """The stderr line that says NVENC itself failed, or None."""
    for line in stderr.splitlines():
        if NVENC_FAILURE.search(line):
            return line.strip()[:300]
    return None


def run_encode(make_args: Callable[[Encoder], list], encoder: Encoder,
               **run_kw) -> tuple[Encoder, str | None]:  # noqa: ANN003
    """Run an H.264 encode; if NVENC fails *as an encoder* (not the input, not a filter), run it
    again on libx264. Returns (encoder used, why NVENC was dropped or None). The detected
    encoder is cached per process, so this is what copes with NVENC going away mid-session.
    A cancel (BaseException) is never retried."""
    from studio.media.ffmpeg import FFmpegError, run_ffmpeg

    try:
        run_ffmpeg(make_args(encoder), **run_kw)
        return encoder, None
    except FFmpegError as e:
        why = nvenc_failure(e.stderr or "") if encoder == "h264_nvenc" else None
        if why is None:
            raise
    log.warning("NVENC failed (%s); encoding this step on the CPU (libx264) instead", why)
    run_ffmpeg(make_args("libx264"), **run_kw)
    return "libx264", why
