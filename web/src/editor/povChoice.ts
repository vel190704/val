// F4a: the POV recommendation as the Layout step shows and applies it (pure; povChoice.test.ts).
import type { Composition } from "@studio/composition";

type Rebase = (c: Composition, inMs: number, outMs: number) => { composition: Composition; notes: unknown[] };

export interface PovFactor { factor: string; points: number; max: number; note: string; evidence_ids: string[] }
export interface PovRef { kind: string; main_ms: number; main_end_ms: number; confidence: number; povs: string[]; evidence_ids: string[]; text: string }
export interface PovReport {
  source_id: string; media_id: string; label: string; role: string;
  sync: "main" | "sure" | "unsure" | "manual" | "never"; sync_note: string; analysed: boolean;
  coverage: { fraction: number; covered: [number, number] | null; gaps: string[]; key: number | null; setup: number | null; aftermath: number | null };
  usefulness: { score: number; factors: PovFactor[]; unknown: string[] };
  evidence: { personal: PovRef[]; unique: PovRef[]; shared: PovRef[]; uncompared: PovRef[]; conflicting: PovRef[] };
}
export interface PovRecommendation {
  window: { in_ms: number; out_ms: number; payoff_ms: number | null; payoff: string; key: [number, number]; evidence_end_ms?: number | null };
  povs: PovReport[]; layout: "main" | "teammate" | "dual"; source_id: string | null;
  arrangement: "top_bottom" | "pip" | null; swap: boolean;
  reasons: string[]; blocked: string[]; conflicts: string[]; notes: string[];
}

export const CATEGORY_WORDS: Record<keyof PovReport["evidence"], string> = {
  personal: "its own HUD",
  unique: "visible only here (not who did it)",
  shared: "seen in several POVs (doesn't separate them)",
  uncompared: "no other analysed POV covered this time",
  conflicting: "read differently in another POV (not counted)",
};

/** What applying would do, in words. */
export function describeChoice(r: PovRecommendation, c: Composition): string {
  const name = (id: string | null) => r.povs.find((p) => p.source_id === id)?.label ?? "the teammate POV";
  if (r.layout === "main") return c.layout.type === "dual_pov" ? "one POV: yours (crop around the crosshair)" : "keep your POV (no change)";
  if (r.layout === "teammate") return `${name(r.source_id)} full-screen with yours small (picture-in-picture; a teammate-only picture comes with POV cuts)`;
  return r.arrangement === "pip"
    ? `two POVs, picture-in-picture: ${r.swap ? name(r.source_id) : "yours"} full-screen`
    : `two POVs stacked: yours on top, ${name(r.source_id)} below`;
}

/** One composition change: the layout (and, unless `layoutOnly`, the window as the clip when it
 * differs). Other layout settings (crops, labels, separator, HUD panels) are kept. */
export function applyPovChoice(c: Composition, r: PovRecommendation, layoutOnly: boolean, rebaseClip: Rebase): { composition: Composition; notes: string[] } {
  let out: Composition = structuredClone(c);
  const notes: string[] = [];
  if (!layoutOnly && (r.window.in_ms !== c.clip.in_ms || r.window.out_ms !== c.clip.out_ms)) {
    const rb = rebaseClip(out, r.window.in_ms, r.window.out_ms);
    out = rb.composition;
    notes.push(`clip set to the recommended window (${rb.notes.length} item${rb.notes.length === 1 ? "" : "s"} moved or trimmed)`);
  }
  const L = out.layout;
  if (r.layout === "main") {
    if (L.type === "dual_pov") { L.type = "center_crop"; notes.push("one POV: yours"); }
  } else {
    L.type = "dual_pov";
    L.dual.second_source_id = r.source_id;
    L.dual.arrangement = r.layout === "teammate" ? "pip" : r.arrangement ?? "top_bottom";
    L.dual.swap = r.layout === "teammate" ? true : r.swap;
    notes.push(r.layout === "teammate" ? "teammate full-screen, yours as the inset" : `two POVs (${L.dual.arrangement === "pip" ? "picture-in-picture" : "stacked"})`);
  }
  return { composition: out, notes };
}

/** Same recommendation already in place? (then Apply has nothing to do) */
export function isApplied(c: Composition, r: PovRecommendation): boolean {
  const L = c.layout;
  if (r.layout === "main") return L.type !== "dual_pov";
  const arrangement = r.layout === "teammate" ? "pip" : r.arrangement;
  const swap = r.layout === "teammate" ? true : r.swap;
  return L.type === "dual_pov" && L.dual.second_source_id === r.source_id && L.dual.arrangement === arrangement && L.dual.swap === swap;
}

/** Key for "dismissed" (remembered in the browser per window, never in project.json). */
export const dismissKey = (projectId: string, r: PovRecommendation) =>
  `pov-dismissed:${projectId}:${r.window.in_ms}-${r.window.out_ms}:${r.layout}:${r.source_id ?? ""}:${r.arrangement ?? ""}:${r.swap}`;
