"""Contact sheet: a cols×rows JPEG grid of evenly spaced thumbnails.

n small sequential ffmpeg runs (fast input-seek to the centre of each slice, grab 1 scaled frame)
then one tile pass over the thumbnails. Memory stays at one decoder (~190 MB at 1080p).

Tried and rejected:
- keyframe-only decode + fps filter: repeats frames / blank tiles when keyframes are sparse.
- one process with n seeked inputs: correct, but n concurrent decoders (~750 MB at 1080p).
"""

from __future__ import annotations

from pathlib import Path

from studio.media.probe import ProbeResult


def thumb_times_ms(duration_ms: int, n: int) -> list[int]:
    """Centre of each of n equal slices."""
    return [round((i + 0.5) * duration_ms / n) for i in range(n)]


def thumb_args(src: Path, dst: Path, video_index: int, t_ms: int, thumb_w: int = 320) -> list:
    return [
        "-ss", f"{t_ms / 1000:.3f}", "-i", src, "-map", f"0:{video_index}",
        "-vf", f"scale={thumb_w}:-2,setsar=1", "-frames:v", "1", "-q:v", "4", "-update", "1", dst,
    ]


def tile_args(pattern: Path, dst: Path, cols: int = 4, rows: int = 4) -> list:
    """`pattern` is an image2 sequence pattern like .../t%02d.jpg."""
    return [
        "-framerate", "1", "-i", pattern,
        "-vf", f"tile={cols}x{rows}:padding=4:margin=4",
        "-frames:v", "1", "-q:v", "4", "-update", "1", dst,
    ]


def contact_sheet_commands(
    src: Path, dst: Path, info: ProbeResult, workdir: Path, cols: int = 4, rows: int = 4
) -> list[list]:
    """All ffmpeg arg lists to run in order. Thumbnails go to `workdir` (caller cleans up)."""
    if info.video is None:
        raise ValueError("contact sheet needs a video stream")
    n = cols * rows
    cmds = [
        thumb_args(src, workdir / f"t{i:02d}.jpg", info.video.index, t)
        for i, t in enumerate(thumb_times_ms(info.duration_ms, n))
    ]
    cmds.append(tile_args(workdir / "t%02d.jpg", dst, cols, rows))
    return cmds
