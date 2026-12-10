"""Base-layer layouts as FFmpeg filtergraphs (no text; captions/overlays are Remotion's job).

All geometry is computed in Python from known source dimensions so it is unit-testable and the
browser preview (packages/composition/src/layout.ts) can reproduce it exactly.

center_crop  : 9:16 window around (center_x, center_y), height = src_h / zoom, scaled to output.
blurred_fill : cover-scaled, blurred, dimmed background + the gameplay panel fitted to the width
               (× panel_scale), placed at panel_y.
hud_remix    : center_crop or blurred_fill background + floating HUD panels (killfeed, minimap…)
               cropped from the source, scaled, bordered and overlaid.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from studio.media.encoder import Encoder, h264_args
from studio.schema.layout import BlurFillParams, CropParams, HudPanel, Layout


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def center_crop_rect(src_w: int, src_h: int, crop: CropParams,
                     out_w: int = 1080, out_h: int = 1920) -> Rect:
    ch = src_h / crop.zoom
    cw = ch * out_w / out_h
    if cw > src_w:  # source narrower than the target aspect (already portrait-ish)
        cw = src_w / crop.zoom
        ch = cw * out_h / out_w
    cw, ch = min(_even(cw), src_w - src_w % 2), min(_even(ch), src_h - src_h % 2)
    x = _clamp(crop.center_x * src_w - cw / 2, 0, src_w - cw)
    y = _clamp(crop.center_y * src_h - ch / 2, 0, src_h - ch)
    return Rect(int(round(x)), int(round(y)), cw, ch)


def center_crop_chain(src_w: int, src_h: int, crop: CropParams,
                      out_w: int = 1080, out_h: int = 1920) -> str:
    r = center_crop_rect(src_w, src_h, crop, out_w, out_h)
    return f"crop={r.w}:{r.h}:{r.x}:{r.y},scale={out_w}:{out_h}:flags=lanczos,setsar=1"


def blur_fill_panel(src_w: int, src_h: int, p: BlurFillParams,
                    out_w: int = 1080, out_h: int = 1920) -> tuple[int, int, Rect]:
    """Returns (scaled_w, scaled_h, placed) where placed is the visible panel on the canvas.
    If the scaled panel is wider than the canvas it is centre-cropped to the canvas width."""
    sw = _even(out_w * p.panel_scale)
    sh = _even(sw * src_h / src_w)
    vis_w = min(sw, out_w)
    vis_h = min(sh, out_h)
    x = (out_w - vis_w) // 2
    y = int(round(_clamp(p.panel_y * out_h - vis_h / 2, 0, out_h - vis_h)))
    return sw, sh, Rect(x, y, vis_w, vis_h)


def blurred_fill_graph(in_label: str, out_label: str, src_w: int, src_h: int,
                       p: BlurFillParams, out_w: int = 1080, out_h: int = 1920) -> str:
    small_w, small_h = out_w // 4, out_h // 4  # blur at quarter res: same look, ~16× cheaper
    sigma = max(0.1, p.blur / 4)
    k = round(1 - p.dim, 3)
    sw, sh, vis = blur_fill_panel(src_w, src_h, p, out_w, out_h)
    fg = f"scale={sw}:{sh}:flags=lanczos"
    if sw > out_w or sh > out_h:
        fg += f",crop={vis.w}:{vis.h}"
    return (
        f"{in_label}split=2[bgsrc][fgsrc];"
        f"[bgsrc]scale={small_w}:{small_h}:force_original_aspect_ratio=increase,"
        f"crop={small_w}:{small_h},gblur=sigma={sigma:g},"
        f"scale={out_w}:{out_h}:flags=bicubic,lutyuv=y=val*{k:g},setsar=1[bg];"
        f"[fgsrc]{fg},setsar=1[fg];"
        f"[bg][fg]overlay=x={vis.x}:y={vis.y}:format=auto{out_label}"
    )


def hud_panel_geom(src_w: int, src_h: int, p: HudPanel, out_w: int = 1080,
                   out_h: int = 1920) -> tuple[Rect, Rect, int]:
    """(source rect, canvas rect incl. border, border px). Mirrored by layout.ts hudPanelGeom."""
    sw = min(_even(p.src_w * src_w), src_w - src_w % 2)
    sh = min(_even(p.src_h * src_h), src_h - src_h % 2)
    sx = int(round(_clamp(p.src_x * src_w, 0, src_w - sw)))
    sy = int(round(_clamp(p.src_y * src_h, 0, src_h - sh)))
    dw = _even(p.dst_w * out_w)
    dh = min(_even(dw * sh / sw), out_h)
    dx = int(round(_clamp(p.dst_x * out_w - dw / 2, 0, out_w - dw)))
    dy = int(round(_clamp(p.dst_y * out_h - dh / 2, 0, out_h - dh)))
    border = min(p.border_px, min(dw, dh) // 4)
    return Rect(sx, sy, sw, sh), Rect(dx, dy, dw, dh), border


def hud_remix_graph(layout: Layout, video_in: str, src_w: int, src_h: int,
                    out_w: int, out_h: int, out_label: str) -> str:
    panels = [p for p in layout.hud.panels if p.enabled]
    bg = Layout(type=layout.hud.background, crop=layout.crop, blur_fill=layout.blur_fill)
    if not panels:
        return layout_graph(bg, video_in, src_w, src_h, out_w, out_h, out_label)
    parts = [f"{video_in}split={len(panels) + 1}[hbg]" + "".join(
        f"[hp{i}]" for i in range(len(panels)))]
    parts.append(layout_graph(bg, "[hbg]", src_w, src_h, out_w, out_h, "[hc0]"))
    for i, p in enumerate(panels):
        s, d, b = hud_panel_geom(src_w, src_h, p, out_w, out_h)
        color = "0x" + p.border_color.lstrip("#")[:6]
        chain = f"crop={s.w}:{s.h}:{s.x}:{s.y},scale={d.w - 2 * b}:{d.h - 2 * b}:flags=lanczos"
        if b:
            chain += f",pad={d.w}:{d.h}:{b}:{b}:color={color}"
        parts.append(f"[hp{i}]{chain},setsar=1[hpp{i}]")
        nxt = out_label if i == len(panels) - 1 else f"[hc{i + 1}]"
        parts.append(f"[hc{i}][hpp{i}]overlay=x={d.x}:y={d.y}:format=auto{nxt}")
    return ";".join(parts)


def layout_graph(layout: Layout, video_in: str, src_w: int, src_h: int,
                 out_w: int = 1080, out_h: int = 1920, out_label: str = "[v]") -> str:
    """Full filter_complex for the layout. `video_in` like "[0:0]"."""
    if layout.type == "center_crop":
        return f"{video_in}{center_crop_chain(src_w, src_h, layout.crop, out_w, out_h)}{out_label}"
    if layout.type == "blurred_fill":
        return blurred_fill_graph(video_in, out_label, src_w, src_h, layout.blur_fill,
                                  out_w, out_h)
    if layout.type == "hud_remix":
        return hud_remix_graph(layout, video_in, src_w, src_h, out_w, out_h, out_label)
    raise ValueError(f"layout {layout.type!r} not supported yet")


def base_video_args(
    src: Path, dst: Path, *, video_index: int, src_w: int, src_h: int, layout: Layout,
    fps: int, seek_ms: int, duration_ms: int, encoder: Encoder, quality: int = 16,
    out_w: int = 1080, out_h: int = 1920,
) -> list:
    """Encode the laid-out base video (no audio) for [seek, seek+duration] of `src`.

    High quality on purpose: Remotion re-encodes it once more with the captions on top.
    """
    graph = layout_graph(layout, f"[0:{video_index}]", src_w, src_h, out_w, out_h, "[v]")
    return [
        "-ss", f"{seek_ms / 1000:.3f}", "-t", f"{duration_ms / 1000:.3f}", "-i", src,
        "-filter_complex", graph, "-map", "[v]", "-an",
        "-fps_mode", "cfr", "-r", str(fps), "-g", str(fps),
        *h264_args(encoder, quality=quality, speed="quality"),
        "-movflags", "+faststart", dst,
    ]
