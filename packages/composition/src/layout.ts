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
