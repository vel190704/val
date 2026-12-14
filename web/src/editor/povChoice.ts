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
  /** F4b: suggested mid-clip switches (window clock) and why there are (no) switches */
  cuts?: SuggestedCut[]; cut_notes?: string[];
}
export interface SuggestedCut { at_ms: number; main_ms: number; source_id: string; label: string; gain: number; reason: string; evidence_ids: string[] }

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
  if (r.layout === "teammate") return `${name(r.source_id)} for the whole clip (one POV)`;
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
  if (r.layout === "dual") {
    L.type = "dual_pov";
    L.dual.second_source_id = r.source_id;
    L.dual.arrangement = r.arrangement ?? "top_bottom";
    L.dual.swap = r.swap;
    notes.push(`two POVs (${L.dual.arrangement === "pip" ? "picture-in-picture" : "stacked"})`);
    if (L.pov_cuts.length) notes.push("POV cuts kept, but the dual layout ignores them");
    return { composition: out, notes };
  }
  if (L.type === "dual_pov") { L.type = "center_crop"; notes.push("one POV at a time"); }
  // F4b: a single POV for the whole clip = no cuts (yours) or one cut at 0 (the teammate's)
  const want = r.layout === "teammate" ? [{ id: "cut_1", at_ms: 0, source_id: r.source_id! }] : [];
  if (L.pov_cuts.length && r.layout === "main") notes.push(`${L.pov_cuts.length} POV cut${L.pov_cuts.length > 1 ? "s" : ""} removed: your POV throughout`);
  if (r.layout === "teammate") notes.push("the teammate POV for the whole clip (a POV cut at 0)");
  L.pov_cuts = want;
  return { composition: out, notes };
}

/** F4b: the suggested switches, on a single-POV layout. Cut times are on the window's clock,
 * so the clip is set to the window first when it differs (never with layoutOnly). */
export function applySuggestedCuts(c: Composition, r: PovRecommendation, rebaseClip: Rebase): { composition: Composition; notes: string[] } {
  let out: Composition = structuredClone(c);
  const notes: string[] = [];
  if (r.window.in_ms !== c.clip.in_ms || r.window.out_ms !== c.clip.out_ms) {
    const rb = rebaseClip(out, r.window.in_ms, r.window.out_ms);
    out = rb.composition;
    notes.push(`clip set to the recommended window (${rb.notes.length} item${rb.notes.length === 1 ? "" : "s"} moved or trimmed)`);
  }
  if (out.layout.type === "dual_pov") { out.layout.type = "center_crop"; notes.push("one POV at a time"); }
  out.layout.pov_cuts = (r.cuts ?? []).map((x, i) => ({ id: `cut_${i + 1}`, at_ms: x.at_ms, source_id: x.source_id }));
  notes.push(`${out.layout.pov_cuts.length} POV cut${out.layout.pov_cuts.length === 1 ? "" : "s"}`);
  return { composition: out, notes };
}

export function cutsApplied(c: Composition, r: PovRecommendation): boolean {
  const want = (r.cuts ?? []).map((x) => `${x.at_ms}:${x.source_id}`).join(",");
  return c.layout.type !== "dual_pov" && c.layout.pov_cuts.map((x) => `${x.at_ms}:${x.source_id}`).join(",") === want
    && r.window.in_ms === c.clip.in_ms && r.window.out_ms === c.clip.out_ms;
}

/** Same recommendation already in place? (then Apply has nothing to do) */
export function isApplied(c: Composition, r: PovRecommendation): boolean {
  const L = c.layout;
  if (r.layout === "main") return L.type !== "dual_pov" && L.pov_cuts.length === 0;
  if (r.layout === "teammate") return L.type !== "dual_pov" && L.pov_cuts.length === 1 && L.pov_cuts[0]!.at_ms === 0 && L.pov_cuts[0]!.source_id === r.source_id;
  return L.type === "dual_pov" && L.dual.second_source_id === r.source_id && L.dual.arrangement === r.arrangement && L.dual.swap === r.swap;
}

/** Key for "dismissed" (remembered in the browser per window, never in project.json). */
export const dismissKey = (projectId: string, r: PovRecommendation) =>
  `pov-dismissed:${projectId}:${r.window.in_ms}-${r.window.out_ms}:${r.layout}:${r.source_id ?? ""}:${r.arrangement ?? ""}:${r.swap}`;
