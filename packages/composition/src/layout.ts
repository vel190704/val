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

/** Mirrors cleanup_geom() in backend/studio/media/cleanup.py (pinned by cleanup.cases.json). */
export interface CleanGeom {
  x: number;
  w: number;
  /** [y, h] row ranges kept, top to bottom */
  parts: [number, number][];
  h: number;
}

export interface CleanupParams {
  trim: { left: number; top: number; right: number; bottom: number };
  cut_band: { y0: number; y1: number } | null;
}

const ev2 = (v: number) => Math.floor(v / 2) * 2;

export function cleanupGeom(srcW: number, srcH: number, cl: CleanupParams | null | undefined): CleanGeom {
  if (!cl) return { x: 0, w: srcW, parts: [[0, srcH]], h: srcH };
  const t = cl.trim;
  const x0 = ev2(t.left * srcW);
  const x1 = srcW - ev2(t.right * srcW);
  const y0 = ev2(t.top * srcH);
  const y1 = srcH - ev2(t.bottom * srcH);
  const w = Math.floor((x1 - x0) / 2) * 2;
  if (w < 0.2 * srcW || y1 - y0 < 0.2 * srcH) return { x: 0, w: srcW, parts: [[0, srcH]], h: srcH };
  let parts: [number, number][] = [[y0, y1 - y0]];
  if (cl.cut_band) {
    const b0 = Math.min(Math.max(ev2(cl.cut_band.y0 * srcH), y0), y1);
    const b1 = Math.min(Math.max(ev2(cl.cut_band.y1 * srcH), y0), y1);
    parts = [[y0, b0 - y0], [b1, y1 - b1]];
  }
  parts = parts.filter(([, h]) => h >= 2).map(([y, h]) => [y, Math.floor(h / 2) * 2] as [number, number]);
  if (!parts.length) return { x: 0, w: srcW, parts: [[0, srcH]], h: srcH };
  return { x: x0, w, parts, h: parts.reduce((a, [, h]) => a + h, 0) };
}

export const isIdentityClean = (srcW: number, srcH: number, g: CleanGeom) =>
  g.x === 0 && g.w === srcW && g.parts.length === 1 && g.parts[0]?.[0] === 0 && g.parts[0]?.[1] === srcH;
