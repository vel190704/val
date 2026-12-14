// Auto Fix (E6): concrete, reviewable changes for what the pre-render QA finds. Suggestions are
// data (what changes, from -> to, why); nothing changes until the creator picks some and
// `applyFixes` runs (the editor saves a version first and applies them as one undo step).
//  - a meme over the HUD / YouTube's UI / another overlay -> the nearest free spot;
//  - captions over the HUD / YouTube's UI / an overlay -> another position or offset;
//  - a teammate POV that starts after / ends before the clip -> a clip range inside it
//    (moved with rebaseClip, so captions, overlays and hooks keep their moments).
import type { CaptionStyle } from "./captions/presets.ts";
import { resolveCaptionStyle } from "./captions/presets.ts";
import { memeBox } from "./geometry.ts";
import { freeSpot, hudZones } from "./hud.ts";
import { boxesDuring, compositionQa, fmtMs, memeAspect, type QaInput, type QaWarning } from "./qa.ts";
import { describeNote, rebaseClip } from "./rebase.ts";
import { CANVAS } from "./safeZones.ts";
import type { Composition } from "./types.generated";

type Pos = CaptionStyle["position"];
interface Base { id: string; title: string; why: string }
export type AutoFix =
  | (Base & { kind: "meme_spot"; overlayId: string; from: { x: number; y: number }; to: { x: number; y: number } })
  | (Base & { kind: "caption_place"; from: { position: Pos; yOffsetPx: number }; to: { position: Pos; yOffsetPx: number } })
  | (Base & { kind: "clip_range"; from: { inMs: number; outMs: number }; to: { inMs: number; outMs: number }; notes: string[] });

const MOVABLE: QaWarning["kind"][] = ["hud", "safe_zone", "offscreen", "overlap"];
const CLIP_MIN_MS = 1000;
const POS_NAME: Record<Pos, string> = { lower_third: "lower third", center: "centre", upper_third: "upper third" };
const r4 = (v: number) => Math.round(v * 10000) / 10000;

const problems = (qa: QaWarning[], match: (id: string) => boolean) =>
  qa.filter((w) => MOVABLE.includes(w.kind) && w.ids?.some(match));

function moveMeme(c: Composition, id: string, x: number, y: number): Composition {
  return { ...c, overlays: c.overlays.map((o) => (o.id === id && o.type === "meme" ? { ...o, x, y } : o)) };
}

function placeCaptions(c: Composition, position: Pos, yOffsetPx: number): Composition {
  return { ...c, captions: { ...c.captions, style_overrides: { ...c.captions.style_overrides, position, y_offset_px: yOffsetPx } } };
}

function memeFixes(c: Composition, inp: QaInput): AutoFix[] {
  const out: AutoFix[] = [];
  const qa = compositionQa(c, inp);
  const zones = hudZones(c.layout, inp.mainSrc, inp.secondSrc);
  for (const m of c.overlays) {
    if (m.type !== "meme") continue;
    const before = problems(qa, (i) => i === m.id);
    if (!before.length) continue;
    const spot = freeSpot(memeBox(m, memeAspect(m, inp)), zones, boxesDuring(c, m.id, inp));
    if (!spot) continue;
    const to = { x: r4(spot.cx / CANVAS.w), y: r4(spot.cy / CANVAS.h) };
    if (Math.abs(to.x - m.x) < 0.005 && Math.abs(to.y - m.y) < 0.005) continue;
    // only suggest what actually helps
    const after = problems(compositionQa(moveMeme(c, m.id, to.x, to.y), inp), (i) => i === m.id);
    if (after.length >= before.length) continue;
    out.push({
      id: `meme:${m.id}`, kind: "meme_spot", overlayId: m.id, from: { x: m.x, y: m.y }, to,
      title: `Move the meme at ${fmtMs(m.start_ms)} to a free spot`,
      why: before.map((w) => w.message).join("; "),
    });
  }
  return out;
}

function captionFix(c: Composition, inp: QaInput): AutoFix | null {
  if (!c.captions.enabled || !c.captions.segments.length) return null;
  const isCap = (i: string) => i.startsWith("cap:");
  const before = problems(compositionQa(c, inp), isCap);
  if (!before.length) return null;
  const st = resolveCaptionStyle(c.captions.style_preset, c.captions.style_overrides);
  let best: { position: Pos; yOffsetPx: number; n: number; cost: number } | null = null;
  for (const position of ["lower_third", "upper_third", "center"] as const) {
    for (let dy = -400; dy <= 400; dy += 20) {
      const n = problems(compositionQa(placeCaptions(c, position, dy), inp), isCap).length;
      // fewest problems; then the smallest change (same position, small offset)
      const cost = (position === st.position ? 0 : 1000) + Math.abs(dy - (position === st.position ? st.yOffsetPx : 0));
      if (!best || n < best.n || (n === best.n && cost < best.cost)) best = { position, yOffsetPx: dy, n, cost };
    }
  }
  if (!best || best.n >= before.length) return null;
  const fixed = before.length - best.n;
  return {
    id: "captions", kind: "caption_place",
    from: { position: st.position, yOffsetPx: st.yOffsetPx }, to: { position: best.position, yOffsetPx: best.yOffsetPx },
    title: `Captions: ${POS_NAME[best.position]}${best.yOffsetPx ? `, offset ${best.yOffsetPx > 0 ? "+" : ""}${best.yOffsetPx} px` : ""}`,
    why: before.map((w) => w.message).join("; ") + (best.n ? ` (${fixed} of ${before.length} solved)` : ""),
  };
}

function clipFix(c: Composition, inp: QaInput): AutoFix | null {
  const sec = inp.second;
  if (c.layout.type !== "dual_pov" || !sec) return null;
  const gaps = compositionQa(c, inp).filter((w) => w.kind === "pov_gap");
  if (!gaps.length) return null;
  // the teammate's recording covers main time [-offset, duration - offset]
  const inMs = Math.max(c.clip.in_ms, Math.ceil(-sec.offsetMs / 10) * 10);
  const outMs = Math.min(c.clip.out_ms, Math.floor((sec.durationMs - sec.offsetMs) / 10) * 10);
  if (outMs - inMs < CLIP_MIN_MS || (inMs === c.clip.in_ms && outMs === c.clip.out_ms)) return null;
  const { notes } = rebaseClip(c, inMs, outMs);
  const parts = [
    inMs !== c.clip.in_ms ? `start ${fmtMs(c.clip.in_ms)} → ${fmtMs(inMs)}` : "",
    outMs !== c.clip.out_ms ? `end ${fmtMs(c.clip.out_ms)} → ${fmtMs(outMs)}` : "",
  ].filter(Boolean);
  return {
    id: "clip", kind: "clip_range", from: { inMs: c.clip.in_ms, outMs: c.clip.out_ms }, to: { inMs, outMs },
    title: `Clip ${parts.join(", ")} (inside the teammate's recording)`,
    why: gaps.map((w) => w.message).join("; "),
    notes: notes.map(describeNote),
  };
}

/** Suggestions for the current edit (none = nothing found that a move or a trim would fix).
 * Later suggestions assume the earlier ones are taken; suggest again after applying some. */
export function suggestFixes(c: Composition, inp: QaInput = {}): AutoFix[] {
  const memes = memeFixes(c, inp);
  const after = applyFixes(c, memes).composition;
  const cap = captionFix(after, inp);
  const clip = clipFix(c, inp);
  return [...memes, ...(cap ? [cap] : []), ...(clip ? [clip] : [])];
}

/** Applies the chosen fixes (clip range last: it moves everything on the clip timeline). */
export function applyFixes(c: Composition, fixes: AutoFix[]): { composition: Composition; notes: string[] } {
  let out = c;
  const notes: string[] = [];
  for (const f of fixes) {
    if (f.kind === "meme_spot") out = moveMeme(out, f.overlayId, f.to.x, f.to.y);
    else if (f.kind === "caption_place") out = placeCaptions(out, f.to.position, f.to.yOffsetPx);
  }
  for (const f of fixes) {
    if (f.kind !== "clip_range") continue;
    const r = rebaseClip(out, f.to.inMs, f.to.outMs);
    out = r.composition;
    notes.push(...r.notes.map(describeNote));
  }
  return { composition: out, notes };
}
