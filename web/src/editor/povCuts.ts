// F4b: editing POV cuts (pure; povCuts.test.ts). Every edit is checked with the schema's own
// rules (pov.ts::povCutProblems) before it is applied, so the editor never sends an invalid
// list; each applied edit is one `update()` = one undo step.
import type { Composition } from "@studio/composition";
import { povCutProblems, povCutSegments } from "@studio/composition/pov"; // no React: node tests load it

type Cut = Composition["layout"]["pov_cuts"][number];
export interface CutEdit { composition: Composition | null; problems: string[] }

const clipMs = (c: Composition) => c.clip.out_ms - c.clip.in_ms;

export function segmentsOf(c: Composition) {
  return povCutSegments({ layoutType: c.layout.type, clipSourceId: c.clip.source_id, clipDurationMs: clipMs(c), cuts: c.layout.pov_cuts ?? [] });
}

/** The new cut list, checked; `composition` is null when the edit would be invalid. */
export function withCuts(c: Composition, cuts: Cut[]): CutEdit {
  const sorted = [...cuts].sort((a, b) => a.at_ms - b.at_ms);
  const problems = povCutProblems(sorted, c.clip.source_id, c.sources.map((s) => s.id), clipMs(c));
  if (problems.length) return { composition: null, problems };
  const out = structuredClone(c);
  out.layout.pov_cuts = sorted;
  return { composition: out, problems: [] };
}

const newId = (c: Composition) => {
  const ids = new Set((c.layout.pov_cuts ?? []).map((x) => x.id));
  let i = ids.size + 1;
  while (ids.has(`cut_${i}`)) i++;
  return `cut_${i}`;
};

/** Switch to `sourceId` at clip time `atMs`. */
export const addCut = (c: Composition, atMs: number, sourceId: string) =>
  withCuts(c, [...(c.layout.pov_cuts ?? []), { id: newId(c), at_ms: Math.round(atMs), source_id: sourceId }]);
export const moveCut = (c: Composition, id: string, atMs: number) =>
  withCuts(c, (c.layout.pov_cuts ?? []).map((x) => (x.id === id ? { ...x, at_ms: Math.round(atMs) } : x)));
export const setCutSource = (c: Composition, id: string, sourceId: string) =>
  withCuts(c, (c.layout.pov_cuts ?? []).map((x) => (x.id === id ? { ...x, source_id: sourceId } : x)));
/** Removing a cut can leave two neighbours on the same POV: the later one goes too. */
export function deleteCut(c: Composition, id: string): CutEdit {
  const kept = (c.layout.pov_cuts ?? []).filter((x) => x.id !== id);
  const out: Cut[] = [];
  let showing = c.clip.source_id;
  for (const x of kept) {
    if (x.source_id === showing) continue;
    out.push(x);
    showing = x.source_id;
  }
  return withCuts(c, out);
}

/** Where a new cut most likely goes: the middle of the longest piece (≥ 2 × 2.5 s), on the
 * first other recording. */
export function suggestNewCut(c: Composition): { atMs: number; sourceId: string } | null {
  const segs = segmentsOf(c);
  const best = [...segs].sort((a, b) => (b.end_ms - b.start_ms) - (a.end_ms - a.start_ms))[0]!;
  if (best.end_ms - best.start_ms < 5000) return null;
  const other = c.sources.find((s) => s.id !== best.source_id);
  return other ? { atMs: Math.round((best.start_ms + best.end_ms) / 2 / 100) * 100, sourceId: other.id } : null;
}
