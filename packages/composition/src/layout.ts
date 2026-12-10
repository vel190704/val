// Mirrors backend/studio/media/layout_ffmpeg.py so the preview matches the export.
import type { BlurFillParams, CropParams } from "./types.generated";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

const even = (v: number) => Math.max(2, Math.round(v / 2) * 2);
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export function centerCropRect(
  srcW: number,
  srcH: number,
  crop: CropParams,
  outW = 1080,
  outH = 1920,
): Rect {
  let ch = srcH / crop.zoom;
  let cw = (ch * outW) / outH;
  if (cw > srcW) {
    cw = srcW / crop.zoom;
    ch = (cw * outH) / outW;
  }
  cw = Math.min(even(cw), srcW - (srcW % 2));
  ch = Math.min(even(ch), srcH - (srcH % 2));
  const x = clamp(crop.center_x * srcW - cw / 2, 0, srcW - cw);
  const y = clamp(crop.center_y * srcH - ch / 2, 0, srcH - ch);
  return { x: Math.round(x), y: Math.round(y), w: cw, h: ch };
}

export function blurFillPanel(
  srcW: number,
  srcH: number,
  p: BlurFillParams,
  outW = 1080,
  outH = 1920,
): { sw: number; sh: number; vis: Rect } {
  const sw = even(outW * p.panel_scale);
  const sh = even((sw * srcH) / srcW);
  const visW = Math.min(sw, outW);
  const visH = Math.min(sh, outH);
  const x = Math.floor((outW - visW) / 2);
  const y = Math.round(clamp(p.panel_y * outH - visH / 2, 0, outH - visH));
  return { sw, sh, vis: { x, y, w: visW, h: visH } };
}

export interface HudPanelGeom {
  /** source rect (px of the original source) */
  src: Rect;
  /** panel rect on the 1080x1920 canvas, border included */
  dst: Rect;
  border: number;
}

/** Mirrors hud_panel_geom() in layout_ffmpeg.py. */
export function hudPanelGeom(
  srcW: number,
  srcH: number,
  p: { src_x: number; src_y: number; src_w: number; src_h: number; dst_x: number; dst_y: number; dst_w: number; border_px: number },
  outW = 1080,
  outH = 1920,
): HudPanelGeom {
  const sw = Math.min(even(p.src_w * srcW), srcW - (srcW % 2));
  const sh = Math.min(even(p.src_h * srcH), srcH - (srcH % 2));
  const sx = Math.round(clamp(p.src_x * srcW, 0, srcW - sw));
  const sy = Math.round(clamp(p.src_y * srcH, 0, srcH - sh));
  const dw = even(p.dst_w * outW);
  const dh = Math.min(even((dw * sh) / sw), outH);
  const dx = Math.round(clamp(p.dst_x * outW - dw / 2, 0, outW - dw));
  const dy = Math.round(clamp(p.dst_y * outH - dh / 2, 0, outH - dh));
  const border = Math.min(p.border_px, Math.floor(Math.min(dw, dh) / 4));
  return { src: { x: sx, y: sy, w: sw, h: sh }, dst: { x: dx, y: dy, w: dw, h: dh }, border };
}

/** Mirrors dual_top_height / pip_inset_rect in layout_ffmpeg.py. */
export function dualTopHeight(split: number, outH = 1920): number {
  return even(outH * split);
}

export function pipInsetRect(
  pip: { x: number; y: number; w: number; border_px: number },
  srcW: number,
  srcH: number,
  outW = 1080,
  outH = 1920,
): { rect: Rect; border: number } {
  const w = even(outW * pip.w);
  const h = Math.min(even((w * srcH) / srcW), outH);
  const x = Math.round(clamp(pip.x * outW - w / 2, 0, outW - w));
  const y = Math.round(clamp(pip.y * outH - h / 2, 0, outH - h));
  return { rect: { x, y, w, h }, border: Math.min(pip.border_px, Math.floor(Math.min(w, h) / 4)) };
}
