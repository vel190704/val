"""Phase B layout polish: rounded PiP corners (ffmpeg), POV labels validation."""

import subprocess

import numpy as np
import pytest

from studio.media.layout_ffmpeg import SecondPov, base_video_args, pip_inset_rect, round_mask
from studio.schema.layout import Layout


def test_round_mask_filter():
    m = round_mask(100, 80, 12, 30)
    assert m.startswith("color=c=black:s=100x80:r=30:") and m.endswith("loop=loop=-1:size=1")
    assert "hypot" in m and "\\," in m  # commas escaped inside the expression


def _solid(path, color, size, dur=1):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c={color}:s={size}:r=30:d={dur}", "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _rgb(path, w=1080, h=1920):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(int)


@pytest.mark.ffmpeg
def test_rounded_pip_shows_the_main_pov_in_the_corners(tmp_path):
    main = _solid(tmp_path / "main.mp4", "blue", "1280x720")
    teammate = _solid(tmp_path / "mate.mp4", "red", "1280x720")
    L = Layout.model_validate({"type": "dual_pov", "dual": {
        "arrangement": "pip", "second_source_id": "b",
        "pip": {"x": 0.5, "y": 0.5, "w": 0.5, "border_px": 8, "border_color": "#00FF00",
                "radius_px": 60}}})
    out = tmp_path / "base.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, base_video_args(
        main, out, video_index=0, src_w=1280, src_h=720, layout=L, fps=30, seek_ms=0,
        duration_ms=1000, encoder="libx264",
        second=SecondPov(path=teammate, video_index=0, src_w=1280, src_h=720, seek_ms=0)))],
        check=True)
    px = _rgb(out)
    r, _ = pip_inset_rect(L.dual, 1280, 720)
    blue = lambda p: p[2] > 150 and p[0] < 80  # noqa: E731
    red = lambda p: p[0] > 150 and p[2] < 80 and p[1] < 80  # noqa: E731
    green = lambda p: p[1] > 150 and p[0] < 80  # noqa: E731
    assert blue(px[r.y + 3, r.x + 3])  # the very corner is cut away: main POV shows
    assert green(px[r.y + r.h // 2, r.x + 3])  # straight edge: border
    assert green(px[r.y + 20, r.x + 20])  # the border follows the curve
    assert red(px[r.y + r.h // 2, r.x + r.w // 2])  # inside: the teammate's picture


def test_labels_must_name_roster_players():
    from studio.schema import Composition

    base = {
        "project": {"id": "p", "title": "t"},
        "sources": [{"id": "a", "path": "a.mkv"},
                    {"id": "b", "path": "b.mkv", "role": "teammate_pov"}],
        "clip": {"source_id": "a", "in_ms": 0, "out_ms": 5000},
        "layout": {"type": "dual_pov", "dual": {"second_source_id": "b", "labels": {
            "enabled": True, "main_player_id": "nobody", "main_text": "Me"}}},
    }
    with pytest.raises(ValueError, match="labels: player not in roster"):
        Composition.model_validate(base)
    base["layout"]["dual"]["labels"]["main_player_id"] = None
    assert Composition.model_validate(base).layout.dual.labels.main_text == "Me"
