"""Base-layer layouts as FFmpeg filtergraphs (no text; captions/overlays are Remotion's job).

All geometry is computed in Python from known source dimensions so it is unit-testable and the
browser preview (packages/composition/src/layout.ts) can reproduce it exactly.

center_crop  : 9:16 window around (center_x, center_y), height = src_h / zoom, scaled to output.
blurred_fill : cover-scaled, blurred, dimmed background + the gameplay panel fitted to the width
               (× panel_scale), placed at panel_y.
dual_pov     : two synced POVs, stacked top/bottom (each centre-cropped to its band) or
               picture-in-picture (one full-screen crop + the other's whole frame inset).
hud_remix    : center_crop or blurred_fill background + floating HUD panels (killfeed, minimap…)
               cropped from the source, scaled, bordered and overlaid.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from studio.media.cleanup import cleanup_chain
from studio.media.encoder import Encoder, h264_args
from studio.schema.layout import (
    BlurFillParams,
    CropParams,
    DualPov,
    HudPanel,
    Layout,
    SourceCleanup,
)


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


def dual_top_height(d: DualPov, out_h: int = 1920) -> int:
    return _even(out_h * d.split)


def pip_inset_rect(d: DualPov, src_w: int, src_h: int, out_w: int = 1080,
                   out_h: int = 1920) -> tuple[Rect, int]:
    """Inset rect on the canvas (border included) for a source of src_w×src_h, + border px."""
    w = _even(out_w * d.pip.w)
    h = min(_even(w * src_h / src_w), out_h)
    x = int(round(_clamp(d.pip.x * out_w - w / 2, 0, out_w - w)))
    y = int(round(_clamp(d.pip.y * out_h - h / 2, 0, out_h - h)))
    return Rect(x, y, w, h), min(d.pip.border_px, min(w, h) // 4)


def dual_pov_graph(d: DualPov, main_in: str, second_in: str, main_wh: tuple[int, int],
                   second_wh: tuple[int, int], out_w: int = 1080, out_h: int = 1920,
                   out_label: str = "[v]", fps: int = 30) -> str:
    """`main_in`/`second_in` are already time-aligned streams of the two POVs."""
    (a_in, a_wh, a_crop), (b_in, b_wh, b_crop) = (
        (main_in, main_wh, d.main_crop), (second_in, second_wh, d.second_crop))
    if d.swap:
        (a_in, a_wh, a_crop), (b_in, b_wh, b_crop) = (b_in, b_wh, b_crop), (a_in, a_wh, a_crop)
    if d.arrangement == "top_bottom":
        top_h = dual_top_height(d, out_h)
        bot_h = out_h - top_h
        return (f"{a_in}{center_crop_chain(*a_wh, a_crop, out_w, top_h)}[dtop];"
                f"{b_in}{center_crop_chain(*b_wh, b_crop, out_w, bot_h)}[dbot];"
                f"[dtop][dbot]vstack=inputs=2{out_label}")
    r, b = pip_inset_rect(d, *b_wh, out_w, out_h)
    color = "0x" + d.pip.border_color.lstrip("#")[:6]
    full = f"{a_in}{center_crop_chain(*a_wh, a_crop, out_w, out_h)}[dfull];"
    rad = min(d.pip.radius_px, min(r.w, r.h) // 2)
    if rad:
        # like CSS border-radius + overflow:hidden: the picture is rounded with radius - border
        # and sits on a rounded plate of the border colour
        iw, ih, ir = r.w - 2 * b, r.h - 2 * b, max(0, rad - b)
        pic = f"{b_in}scale={iw}:{ih}:flags=lanczos,setsar=1,format=yuva420p[dpic];"
        if ir:
            pic += (f"{round_mask(iw, ih, ir, fps)}[dmi];"
                    f"[dpic][dmi]alphamerge[dpicr];")
        else:
            pic = pic.replace("[dpic];", "[dpicr];")
        plate = (f"color=c={color}:s={r.w}x{r.h}:r={fps},format=yuva420p[dplate];"
                 f"[dplate][dpicr]overlay=x={b}:y={b}:format=auto:shortest=1,format=yuva420p[dpl];"
                 f"{round_mask(r.w, r.h, rad, fps)}[dmo];[dpl][dmo]alphamerge[dinset];")
        return (full + pic + plate
                + f"[dfull][dinset]overlay=x={r.x}:y={r.y}:format=auto{out_label}")
    inset = f"scale={r.w - 2 * b}:{r.h - 2 * b}:flags=lanczos"
    if b:
        inset += f",pad={r.w}:{r.h}:{b}:{b}:color={color}"
    return (full + f"{b_in}{inset},setsar=1[dinset];"
            f"[dfull][dinset]overlay=x={r.x}:y={r.y}:format=auto{out_label}")


def round_mask(w: int, h: int, r: int, fps: int) -> str:
    """A w×h grey alpha mask of a rectangle with radius-r corners (anti-aliased edge). Computed
    for one frame, then looped: geq per frame would cost ~5 ms a frame for nothing."""
    e = (f"255*clip({r}+0.5-hypot(X-clip(X\\,{r}\\,W-1-{r})\\,Y-clip(Y\\,{r}\\,H-1-{r}))"
         f"\\,0\\,1)")
    return (f"color=c=black:s={w}x{h}:r={fps}:d={1.5 / fps:.4f},format=gray,"  # one frame
            f"geq=lum='{e}',loop=loop=-1:size=1")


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
    if layout.type == "dual_pov":
        raise ValueError("dual_pov needs both POVs: use base_video_args(second=...)")
    raise ValueError(f"layout {layout.type!r} not supported yet")


@dataclass(frozen=True)
class SecondPov:
    """The other POV for dual_pov: its extract, where to seek in it, and how much black lead-in
    is needed when it starts after the clip does."""

    path: Path
    video_index: int
    src_w: int
    src_h: int
    seek_ms: int
    lead_ms: int = 0
    cleanup: SourceCleanup | None = None


_LABEL = re.compile(r"\[([A-Za-z_][A-Za-z0-9_]*)\]")


def prefix_labels(graph: str, prefix: str, keep: set[str]) -> str:
    """Rename a graph's own [labels] (layout graphs use fixed names like [bg]) so two copies can
    live in one filter_complex. Stream specifiers like [0:0] and `keep` stay."""
    return _LABEL.sub(lambda m: m[0] if m[0] in keep else f"[{prefix}{m[1]}]", graph)


def second_prep(k: int, second: SecondPov, fps: int, dur: str, out_label: str) -> str:
    """Another POV on the clip's exact 1/fps grid: black before it starts, last frame held."""
    prep = f"fps={fps}"
    if second.lead_ms:
        prep += f",tpad=start_duration={second.lead_ms / 1000:.3f}:color=black"
    prep += f",tpad=stop_mode=clone:stop_duration={dur},trim=duration={dur}"
    # fps again after the pads: the cloned tail's timestamps aren't on the exact grid, and
    # vstack then stalled the main POV by 2 frames where the teammate's recording ended (E3)
    return f"[{k}:{second.video_index}]{prep},setpts=PTS-STARTPTS,fps={fps}{out_label}"


def pov_cuts_graph(layout: Layout, pieces: list[tuple[int, int, int]], main_in: str,
                   main_wh: tuple[int, int], others: list[tuple[str, tuple[int, int]]],
                   out_w: int, out_h: int) -> list[str]:
    """F4b: each source laid out on its own (own size, cleanup done before), then the clip's
    frames [f0, f1) of piece i taken from source k and joined. `pieces`: (f0, f1, k), k = 0
    the main POV, k ≥ 1 `others[k - 1]` (label, cleaned size). All inputs are on one exact
    1/fps grid starting at clip frame 0, so frame f of every stream is clip frame f."""
    used = sorted({k for _, _, k in pieces})
    parts, n_use = [], {k: sum(1 for p in pieces if p[2] == k) for k in used}
    for k in used:
        lab, (w, h) = (main_in, main_wh) if k == 0 else others[k - 1]
        g = layout_graph(layout, lab, w, h, out_w, out_h, f"[lay{k}]")
        parts.append(prefix_labels(g, f"s{k}_", {lab, f"[lay{k}]"}))
        if n_use[k] > 1:
            parts.append(f"[lay{k}]split={n_use[k]}" + "".join(f"[lay{k}_{j}]"
                                                               for j in range(n_use[k])))
    seen = dict.fromkeys(used, 0)
    outs = []
    for i, (f0, f1, k) in enumerate(pieces):
        src = f"[lay{k}]" if n_use[k] == 1 else f"[lay{k}_{seen[k]}]"
        seen[k] += 1
        parts.append(f"{src}trim=start_frame={f0}:end_frame={f1},setpts=PTS-STARTPTS[g{i}]")
        outs.append(f"[g{i}]")
    if len(outs) == 1:
        parts.append(f"{outs[0]}null[v]")
    else:
        parts.append("".join(outs) + f"concat=n={len(outs)}:v=1:a=0[v]")
    return parts


def base_video_args(
    src: Path, dst: Path, *, video_index: int, src_w: int, src_h: int, layout: Layout,
    fps: int, seek_ms: int, duration_ms: int, encoder: Encoder, quality: int = 16,
    out_w: int = 1080, out_h: int = 1920, second: SecondPov | None = None,
    cleanup: SourceCleanup | None = None,
    pov_pieces: list[tuple[int, int, int]] | None = None, others: list[SecondPov] | None = None,
) -> list:
    """Encode the laid-out base video (no audio) for [seek, seek+duration] of `src`.

    High quality on purpose: Remotion re-encodes it once more with the captions on top.
    `pov_pieces` (F4b, single-POV layouts): clip frames [f0, f1) from source k (0 = `src`,
    k ≥ 1 = `others[k - 1]`). None or one main piece = the usual single-source graph.
    """
    dur = f"{duration_ms / 1000:.3f}"
    inputs: list = ["-ss", f"{seek_ms / 1000:.3f}", "-t", dur, "-i", src]
    cut = (layout.type != "dual_pov" and pov_pieces is not None
           and (len(pov_pieces) > 1 or pov_pieces[0][2] != 0))
    pre: list[str] = []  # cleanup chains run before the layout sees the frames
    main_in = f"[0:{video_index}]"
    if layout.type == "dual_pov" or cut:
        # E3: both POVs on one exact 1/fps time base before vstack/overlay pairs their frames.
        # The extract's MKV timestamps are ms-rounded (33/34 ms); against the second POV's
        # fps-filtered stream, framesync repeated and dropped main frames (0,1,1,1,2,3,4,4,6…).
        pre.append(f"{main_in}fps={fps},setpts=PTS-STARTPTS[main0]")
        main_in = "[main0]"
    if cleanup is not None:
        chain, src_w, src_h = cleanup_chain(main_in, "[clean0]", src_w, src_h, cleanup, "c0")
        if chain:
            pre.append(chain)
            main_in = "[clean0]"
    if layout.type == "dual_pov":
        if second is None:
            raise ValueError("dual_pov: the second POV is missing")
        inputs += ["-ss", f"{second.seek_ms / 1000:.3f}", "-t", dur, "-i", second.path]
        pre.append(second_prep(1, second, fps, dur, "[pov2]"))
        pov2, w2, h2 = "[pov2]", second.src_w, second.src_h
        if second.cleanup is not None:
            chain, w2, h2 = cleanup_chain("[pov2]", "[clean1]", w2, h2, second.cleanup, "c1")
            if chain:
                pre.append(chain)
                pov2 = "[clean1]"
        graph = ";".join([*pre, dual_pov_graph(layout.dual, main_in, pov2, (src_w, src_h),
                                               (w2, h2), out_w, out_h, "[v]", fps)])
    elif cut:
        assert pov_pieces is not None
        labelled: list[tuple[str, tuple[int, int]]] = []
        for k, o in enumerate(others or [], start=1):
            inputs += ["-ss", f"{o.seek_ms / 1000:.3f}", "-t", dur, "-i", o.path]
            pre.append(second_prep(k, o, fps, dur, f"[pov{k}]"))
            lab, w, h = f"[pov{k}]", o.src_w, o.src_h
            if o.cleanup is not None:
                chain, w, h = cleanup_chain(lab, f"[clean{k}]", w, h, o.cleanup, f"c{k}")
                if chain:
                    pre.append(chain)
                    lab = f"[clean{k}]"
            labelled.append((lab, (w, h)))
        if all(k != 0 for _, _, k in pov_pieces):  # G2 replay base: only another POV shows
            pre.append(f"{main_in}nullsink")
        graph = ";".join([*pre, *pov_cuts_graph(layout, pov_pieces, main_in, (src_w, src_h),
                                                labelled, out_w, out_h)])
    else:
        graph = ";".join([*pre, layout_graph(layout, main_in, src_w, src_h, out_w, out_h,
                                             "[v]")])
    return [
        *inputs,
        "-filter_complex", graph, "-map", "[v]", "-an", "-t", dur,
        "-fps_mode", "cfr", "-r", str(fps), "-g", str(fps),
        *h264_args(encoder, quality=quality, speed="quality"),
        "-movflags", "+faststart", dst,
    ]
