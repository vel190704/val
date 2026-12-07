"""CFR range extract (decision D-002).

When the creator sets clip in/out we cut [in − pad, out + pad] from the original and re-encode it
to constant frame rate. Video: NVENC (libx264 fallback), 1 s GOP. Audio: every stream kept as
48 kHz PCM so cuts are sample-accurate and transcription/mixing never fight AAC priming delay.

Times stay relative to the ORIGINAL source; the extract's own t=0 is `window.start_ms`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from studio.media.encoder import Encoder, h264_args
from studio.media.probe import ProbeResult


@dataclass(frozen=True)
class ExtractWindow:
    start_ms: int
    end_ms: int

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms

    def contains(self, in_ms: int, out_ms: int) -> bool:
        return self.start_ms <= in_ms and out_ms <= self.end_ms

    def to_extract_ms(self, source_ms: int) -> int:
        """Map a source-timeline ms to the extract's timeline."""
        return source_ms - self.start_ms


def extract_window(in_ms: int, out_ms: int, source_duration_ms: int, pad_ms: int) -> ExtractWindow:
    if not 0 <= in_ms < out_ms:
        raise ValueError(f"invalid range in={in_ms} out={out_ms}")
    if in_ms >= source_duration_ms:
        raise ValueError(f"in_ms {in_ms} is beyond source duration {source_duration_ms}")
    return ExtractWindow(
        start_ms=max(0, in_ms - pad_ms),
        end_ms=min(source_duration_ms, out_ms + pad_ms),
    )


def _s(ms: int) -> str:
    return f"{ms / 1000:.3f}"


def extract_args(
    src: Path, dst: Path, info: ProbeResult, window: ExtractWindow, encoder: Encoder,
    quality: int = 18,
) -> list:
    if info.video is None:
        raise ValueError("extract needs a video stream")
    fps = info.video.cfr_fps
    args: list = [
        "-ss", _s(window.start_ms), "-i", src, "-t", _s(window.duration_ms),
        "-map", f"0:{info.video.index}",
    ]
    for a in info.audio:
        args += ["-map", f"0:{a.index}"]
    args += [
        "-fps_mode", "cfr", "-r", str(fps), "-g", str(fps),
        *h264_args(encoder, quality=quality, speed="quality"),
    ]
    if info.audio:
        args += ["-c:a", "pcm_s16le", "-ar", "48000"]
    # NB: no `-avoid_negative_ts make_zero` — it shifts first DTS to 0, so B-frame delay pushes
    # every stream to start at ~50 ms. Default muxing keeps start_time == 0.
    args += ["-sn", "-dn", dst]
    return args
