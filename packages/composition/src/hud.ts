// Where VALORANT's HUD ends up in the Short (C): the default HUD areas of a 16:9 frame, mapped
// through each POV's cleanup (A1) and the layout onto the 1080x1920 canvas. Pure; the same
// geometry as BaseLayer / layout_ffmpeg.py. Used by the pre-render QA ("a meme covers the
// killfeed") and by "move to a free spot".
import { blurFillPanel, centerCropRect, cleanupGeom, dualTopHeight, hudPanelGeom, pipInsetRect, type CleanGeom, type CleanupParams, type Rect } from "./layout.ts";
import { CANVAS, UI_ZONES } from "./safeZones.ts";
import type { CropParams, Layout } from "./types.generated";

/** VALORANT HUD at default settings, as fractions of the (uncleaned) recording. */
export const HUD_ZONES = [
  { name: "minimap", x: 0.01, y: 0.02, w: 0.21, h: 0.36 },
  { name: "score / round timer", x: 0.3, y: 0, w: 0.4, h: 0.09 },
  { name: "killfeed", x: 0.7, y: 0.08, w: 0.29, h: 0.22 },
  { name: "crosshair", x: 0.47, y: 0.46, w: 0.06, h: 0.08 },
  { name: "health / abilities / ammo", x: 0.25, y: 0.87, w: 0.5, h: 0.13 },
] as const;

export interface SrcInfo { w: number; h: number; cleanup?: CleanupParams | null }
export interface HudZone { name: string; box: Rect }

export const area = (b: Rect) => Math.max(0, b.w) * Math.max(0, b.h);
export function inter(a: Rect, b: Rect): Rect {
  const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
  return { x, y, w: Math.min(a.x + a.w, b.x + b.w) - x, h: Math.min(a.y + a.h, b.y + b.h) - y };
}

/** A rect of the original recording (px) -> the cleaned frame (px); null if all cut away. */
export function toClean(r: Rect, g: CleanGeom): Rect | null {
  const x0 = Math.max(r.x, g.x), x1 = Math.min(r.x + r.w, g.x + g.w);
  if (x1 <= x0) return null;
  let off = 0, y0 = Infinity, y1 = -Infinity;
  for (const [py, ph] of g.parts) {
    const a = Math.max(r.y, py), b = Math.min(r.y + r.h, py + ph);
    if (b > a) {
      y0 = Math.min(y0, off + a - py);
      y1 = Math.max(y1, off + b - py);
    }
    off += ph;
  }
  return y1 > y0 ? { x: x0 - g.x, y: y0, w: x1 - x0, h: y1 - y0 } : null;
}

/** One POV shown somewhere on the canvas: cleaned px -> canvas, visible inside `clip`. */
interface View { which: "main" | "second"; k: number; dx: number; dy: number; clip: Rect }

function cropView(which: View["which"], w: number, h: number, c: CropParams, top: number, bandH: number): View {
  const r = centerCropRect(w, h, c, 1080, bandH);
  const k = bandH / r.h;
  return { which, k, dx: -r.x * k, dy: top - r.y * k, clip: { x: 0, y: top, w: 1080, h: bandH } };
}

function views(L: Layout, main: CleanGeom, second: CleanGeom | null): { views: View[]; extra: HudZone[] } {
  const extra: HudZone[] = [];
  const bg = (type: string): View => {
    if (type === "blurred_fill") {
      const { sw, sh, vis } = blurFillPanel(main.w, main.h, L.blur_fill);
      const k = sw / main.w;
      return { which: "main", k, dx: vis.x + (vis.w - sw) / 2, dy: vis.y + (vis.h - sh) / 2, clip: vis };
    }
    return cropView("main", main.w, main.h, L.crop, 0, 1920);
  };
  if (L.type === "dual_pov" && second) {
    const d = L.dual;
    const A = { which: "main" as const, g: main, c: d.main_crop };
    const B = { which: "second" as const, g: second, c: d.second_crop };
    const [first, other] = d.swap ? [B, A] : [A, B];
    if (d.arrangement === "top_bottom") {
      const top = dualTopHeight(d.split);
      return { views: [cropView(first.which, first.g.w, first.g.h, first.c, 0, top), cropView(other.which, other.g.w, other.g.h, other.c, top, 1920 - top)], extra };
    }
    const { rect, border } = pipInsetRect(d.pip, other.g.w, other.g.h);
    const inner = { x: rect.x + border, y: rect.y + border, w: rect.w - 2 * border, h: rect.h - 2 * border };
    extra.push({ name: other.which === "second" ? "the teammate's picture" : "your picture", box: rect });
    const inset: View = { which: other.which, k: inner.w / other.g.w, dx: inner.x, dy: inner.y, clip: inner };
    return { views: [cropView(first.which, first.g.w, first.g.h, first.c, 0, 1920), inset], extra };
  }
  if (L.type === "hud_remix") {
    for (const p of L.hud.panels.filter((p) => p.enabled)) {
      extra.push({ name: p.name ? `the ${p.name} panel` : "a HUD panel", box: hudPanelGeom(main.w, main.h, p).dst });
    }
    return { views: [bg(L.hud.background)], extra };
  }
  return { views: [bg(L.type)], extra };
}

/** VALORANT-shaped recording (16:9 or 16:10)? Other footage has no known HUD. */
const isValorantShape = (s: SrcInfo) => s.w / s.h > 1.55 && s.w / s.h < 1.85;

/** HUD areas visible in the Short, on the canvas. Empty when the source size is unknown. */
export function hudZones(L: Layout, main: SrcInfo | null | undefined, second?: SrcInfo | null): HudZone[] {
  if (!main) return [];
  const gm = cleanupGeom(main.w, main.h, main.cleanup);
  const gs = second ? cleanupGeom(second.w, second.h, second.cleanup) : null;
  const { views: vs, extra } = views(L, gm, L.type === "dual_pov" ? gs : null);
  const out: HudZone[] = [...extra];
  for (const v of vs) {
    const src = v.which === "main" ? main : second!;
    const g = v.which === "main" ? gm : gs!;
    if (!isValorantShape(src)) continue;
    const who = L.type === "dual_pov" ? (v.which === "main" ? "your " : "the teammate's ") : "the ";
    for (const z of HUD_ZONES) {
      const c = toClean({ x: z.x * src.w, y: z.y * src.h, w: z.w * src.w, h: z.h * src.h }, g);
      if (!c) continue;
      const box = inter({ x: v.dx + c.x * v.k, y: v.dy + c.y * v.k, w: c.w * v.k, h: c.h * v.k }, v.clip);
      if (area(box) >= 400) out.push({ name: who + z.name, box });
    }
  }
  return out;
}

/** Does `box` hide a meaningful part of a zone? (a quarter of what's visible, or a lot of it) */
export const covers = (box: Rect, z: Rect) => {
  const o = area(inter(box, z));
  return o >= 400 && (o >= 0.25 * area(z) || o >= 40000);
};

/** The nearest spot (box centre) where `box` covers no HUD zone and no YouTube UI; null if none. */
export function freeSpot(box: Rect, zones: HudZone[], others: Rect[] = []): { cx: number; cy: number } | null {
  const avoid = [...zones.map((z) => z.box), ...UI_ZONES, ...others];
  const cx0 = box.x + box.w / 2, cy0 = box.y + box.h / 2;
  let best: { cx: number; cy: number; d: number } | null = null;
  for (let cy = box.h / 2; cy <= CANVAS.h - box.h / 2; cy += 20) {
    for (let cx = box.w / 2; cx <= CANVAS.w - box.w / 2; cx += 20) {
      const b = { x: cx - box.w / 2, y: cy - box.h / 2, w: box.w, h: box.h };
      if (avoid.some((z) => area(inter(b, z)) > 0)) continue;
      const d = (cx - cx0) ** 2 + (cy - cy0) ** 2;
      if (!best || d < best.d) best = { cx, cy, d };
    }
  }
  return best ? { cx: best.cx, cy: best.cy } : null;
}
