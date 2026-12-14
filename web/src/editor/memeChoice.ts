// F5: meme suggestions as the Memes step shows and applies them (pure; memeChoice.test.ts).
import type { Composition, Meme } from "@studio/composition";

export interface MemeSuggestion {
  asset_id: string; name: string; kind: string; fit: number; category: string;
  start_ms: number; end_ms: number; enter: Meme["enter"]; motion: Meme["motion"]; scale: number; muted: boolean;
  reasons: string[]; evidence_ids: string[]; sfx: { asset_id: string; name: string; reasons: string[] } | null; warnings: string[];
}
export interface ContextCategory { category: string; label: string; confidence: number; basis: string; reason: string; evidence_ids: string[] }
export interface MomentMemes {
  moment: { key: string; title: string; start_ms: number; end_ms: number; payoff: string; outcome: string; payoff_ms: number | null; reaction: { kind: string; text: string } | null };
  context: { categories: ContextCategory[]; not_detectable: Record<string, string>; notes: string[]; signals: string[] };
  suggestions: MemeSuggestion[]; skipped: string[];
}
export interface MemesResponse { moments: MomentMemes[]; notes: string[]; categories: Record<string, string> }

/** The suggestion as overlays (meme, and its sound effect when picked). `place` moves the new
 * meme to a free spot (the editor's freeSpot search); ids are made unique. One update. */
export function applyMemeSuggestion(c: Composition, s: MemeSuggestion, withSfx: boolean,
  place?: (c: Composition, m: Meme) => { x: number; y: number } | null): Composition {
  const out = structuredClone(c);
  const ids = new Set(out.overlays.map((o) => o.id));
  const id = (p: string) => { let i = 1; while (ids.has(`${p}${i}`)) i++; ids.add(`${p}${i}`); return `${p}${i}`; };
  const clip = out.clip.out_ms - out.clip.in_ms;
  const m: Meme = {
    id: id("ai_meme_"), type: "meme", asset_id: s.asset_id, path: null,
    start_ms: Math.max(0, Math.min(clip - 1, s.start_ms)), end_ms: Math.min(clip, s.end_ms),
    x: 0.5, y: 0.35, scale: s.scale, rotation_deg: 0, enter: s.enter, motion: s.motion, muted: s.muted,
  };
  out.overlays.push(m);
  const spot = place?.(out, m);
  if (spot) Object.assign(m, spot);
  if (withSfx && s.sfx)
    out.overlays.push({ id: id("ai_sfx_"), type: "sfx", asset_id: s.sfx.asset_id, path: null, start_ms: m.start_ms, end_ms: Math.min(clip, m.start_ms + 1500), gain_db: -6 });
  return out;
}

/** Already in the Short (same asset at about the same time)? */
export const isUsed = (c: Composition, s: MemeSuggestion) =>
  c.overlays.some((o) => o.type === "meme" && o.asset_id === s.asset_id && Math.abs(o.start_ms - s.start_ms) < 1000);

export const memeDismissKey = (projectId: string, m: MomentMemes, s: MemeSuggestion) => `meme-dismissed:${projectId}:${m.moment.key}:${s.asset_id}`;
