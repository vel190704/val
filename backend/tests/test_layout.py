import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # golden_util

from studio.media.layout_ffmpeg import (
    Rect,
    base_video_args,
    blur_fill_panel,
    blurred_fill_graph,
    center_crop_rect,
    layout_graph,
)
from studio.schema.layout import BlurFillParams, CropParams, Layout


def test_center_crop_rect_1080p():
    r = center_crop_rect(1920, 1080, CropParams())
    assert (r.w, r.h) == (608, 1080) and r.x == (1920 - 608) // 2 and r.y == 0


def test_center_crop_zoom_and_clamp():
    r = center_crop_rect(1920, 1080, CropParams(zoom=2.0))
    assert (r.w, r.h) == (304, 540) and r.y == 270
    left = center_crop_rect(1920, 1080, CropParams(center_x=0.0))
    assert left.x == 0
    right = center_crop_rect(1920, 1080, CropParams(center_x=1.0, zoom=1.5))
    assert right.x + right.w == 1920


def test_center_crop_portrait_source():
    r = center_crop_rect(720, 1280, CropParams())
    assert r.w <= 720 and r.h <= 1280 and abs(r.w / r.h - 1080 / 1920) < 0.01


def test_blur_fill_panel_geometry():
    sw, sh, vis = blur_fill_panel(1920, 1080, BlurFillParams())
    assert (sw, sh) == (1080, 608) and vis == Rect(0, (1920 - 608) // 2, 1080, 608)
    sw, sh, vis = blur_fill_panel(1920, 1080, BlurFillParams(panel_scale=1.5, panel_y=0.0))
    assert sw == 1620 and vis.w == 1080 and vis.y == 0


def test_graphs_have_labels():
    g = blurred_fill_graph("[0:0]", "[v]", 1920, 1080, BlurFillParams(blur=40, dim=0.5))
    assert g.startswith("[0:0]split=2") and g.endswith("[v]")
    assert "gblur=sigma=10" in g and "lutyuv=y=val*0.5" in g
    cc = layout_graph(Layout(), "[0:0]", 1920, 1080)
    assert cc == "[0:0]crop=608:1080:656:0,scale=1080:1920:flags=lanczos,setsar=1[v]"


def test_hud_panel_geometry_and_graph():
    from studio.media.layout_ffmpeg import hud_panel_geom
    from studio.schema.layout import HudPanel, HudRemix

    p = HudPanel(id="k", src_x=0.70, src_y=0.08, src_w=0.29, src_h=0.22, dst_x=0.5, dst_y=0.17,
                 dst_w=0.86, border_px=4)
    s, d, b = hud_panel_geom(1920, 1080, p)
    assert s == Rect(1344, 86, 556, 238) and b == 4
    assert d.w == 928 and d.h == 398 and d.x == 76 and d.y == 127
    # source rect is clamped inside the frame
    s2, _, _ = hud_panel_geom(1920, 1080, HudPanel(id="x", src_x=0.95, src_y=0.95, src_w=0.2,
                                                    src_h=0.2))
    assert s2.x + s2.w <= 1920 and s2.y + s2.h <= 1080
    lay = Layout(type="hud_remix", hud=HudRemix(panels=[p, p.model_copy(update={"id": "m"})]))
    g = layout_graph(lay, "[0:0]", 1920, 1080)
    assert g.startswith("[0:0]split=3[hbg][hp0][hp1]") and g.endswith("[v]")
    assert "pad=928:398:4:4:color=0xFFFFFF" in g and g.count("overlay=") == 2
    # no enabled panels -> just the background
    off = Layout(type="hud_remix", hud=HudRemix(panels=[p.model_copy(update={"enabled": False})]))
    assert layout_graph(off, "[0:0]", 1920, 1080) == layout_graph(Layout(), "[0:0]", 1920, 1080)


def test_base_video_args():
    a = [str(x) for x in base_video_args(
        "e.mkv", "b.mp4", video_index=0, src_w=1920, src_h=1080, layout=Layout(), fps=60,
        seek_ms=2000, duration_ms=5000, encoder="libx264")]
    assert a[:4] == ["-ss", "2.000", "-t", "5.000"] and "-an" in a
    assert a[a.index("-r") + 1] == "60"


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.parametrize("layout,name", [
    (Layout(type="center_crop"), "layout_center_crop"),
    (Layout(type="center_crop", crop=CropParams(center_x=0.3, zoom=1.6)), "layout_crop_zoom"),
    (Layout(type="blurred_fill"), "layout_blurred_fill"),
    (Layout(type="hud_remix"), "layout_hud_remix"),
])
def test_layout_golden(tmp_path, fixture_path, layout, name):
    from golden_util import assert_matches_golden

    from studio.media.encoder import detect_h264_encoder
    from studio.media.ffmpeg import run_ffmpeg
    from studio.media.probe import probe
    from studio.render.validate import extract_frame

    src = fixture_path("cfr_1080p60_2a.mp4")
    out = tmp_path / "base.mp4"
    run_ffmpeg(base_video_args(src, out, video_index=0, src_w=1920, src_h=1080, layout=layout,
                               fps=60, seek_ms=500, duration_ms=2000,
                               encoder=detect_h264_encoder()))
    info = probe(out)
    assert (info.video.width, info.video.height, info.video.cfr_fps) == (1080, 1920, 60)
    assert abs(info.duration_ms - 2000) <= 17 and info.audio == []
    png = extract_frame(out, 1000, tmp_path / "f.png")
    assert_matches_golden(png, name)


def test_dual_pov_graphs():
    from studio.media.layout_ffmpeg import dual_pov_graph, pip_inset_rect
    from studio.schema.layout import DualPov, PipBox

    d = DualPov(second_source_id="b")
    g = dual_pov_graph(d, "[0:0]", "[pov2]", (1920, 1080), (1280, 720))
    assert "[0:0]crop=" in g and "scale=1080:960" in g and g.endswith("vstack=inputs=2[v]")
    swapped = dual_pov_graph(d.model_copy(update={"swap": True}), "[0:0]", "[pov2]",
                             (1920, 1080), (1280, 720))
    assert swapped.startswith("[pov2]crop=")
    p = DualPov(second_source_id="b", arrangement="pip", pip=PipBox(x=0.72, y=0.24, w=0.42))
    r, b = pip_inset_rect(p, 1280, 720)
    assert (r.w, r.h, b) == (454, 256, 6) and r.x == 551 and r.y == 333
    gp = dual_pov_graph(p, "[0:0]", "[pov2]", (1920, 1080), (1280, 720))
    assert "pad=454:256:6:6" in gp and "overlay=x=551:y=333" in gp
    with pytest.raises(ValueError, match="both POVs"):
        layout_graph(Layout(type="dual_pov", dual=d), "[0:0]", 1920, 1080)


@pytest.mark.ffmpeg
@pytest.mark.slow
@pytest.mark.parametrize("arrangement", ["top_bottom", "pip"])
def test_dual_pov_golden(tmp_path, fixture_path, arrangement):
    from golden_util import assert_matches_golden

    from studio.media.encoder import detect_h264_encoder
    from studio.media.ffmpeg import run_ffmpeg
    from studio.media.layout_ffmpeg import SecondPov
    from studio.media.probe import probe
    from studio.render.validate import extract_frame
    from studio.schema.layout import DualPov

    lay = Layout(type="dual_pov", dual=DualPov(second_source_id="b", arrangement=arrangement))
    out = tmp_path / "base.mp4"
    second = SecondPov(path=fixture_path("cfr_720p30_2a.mkv"), video_index=0, src_w=1280,
                       src_h=720, seek_ms=0, lead_ms=500)
    run_ffmpeg(base_video_args(fixture_path("cfr_1080p60_2a.mp4"), out, video_index=0,
                               src_w=1920, src_h=1080, layout=lay, fps=30, seek_ms=500,
                               duration_ms=2000, encoder=detect_h264_encoder(), second=second))
    info = probe(out)
    assert (info.video.width, info.video.height) == (1080, 1920)
    assert abs(info.duration_ms - 2000) <= 34
    # at 0.2 s the second POV is still in its black lead-in
    lead = extract_frame(out, 200, tmp_path / "lead.png")
    png = extract_frame(out, 1000, tmp_path / "f.png")
    assert lead.exists()
    assert_matches_golden(png, f"layout_dual_{arrangement}")
