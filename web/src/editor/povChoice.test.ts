// node --test src/editor/povChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { rebaseClip } from "../../../packages/composition/src/rebase.ts";
import { applyPovChoice, applySuggestedCuts, cutsApplied, describeChoice, dismissKey, isApplied, type PovRecommendation } from "./povChoice.ts";
import { addCut, deleteCut, moveCut, setCutSource, suggestNewCut } from "./povCuts.ts";
import { empty, record, redo, undo } from "./history.ts";

const comp = () => {
  const c = structuredClone(SAMPLE);
  c.sources = [...c.sources.filter((s) => s.id === c.clip.source_id),
    { id: "mate", media_id: "m2", role: "teammate_pov", sync_offset_ms: -333, audio_tracks: [], cleanup: { trim: { left: 0, top: 0, right: 0, bottom: 0 }, cut_band: null } } as never];
  return c;
};
const rec = (extra: Partial<PovRecommendation> = {}): PovRecommendation => ({
  window: { in_ms: SAMPLE.clip.in_ms, out_ms: SAMPLE.clip.out_ms, payoff_ms: null, payoff: "", key: [0, 0] },
  povs: [{ source_id: "mate", label: "teammate POV" } as never], layout: "main", source_id: null, arrangement: null,
  swap: false, reasons: [], blocked: [], conflicts: [], notes: [], ...extra,
});

test("main keeps a single layout and turns dual into one POV", () => {
  const c = comp();
  const same = applyPovChoice(c, rec(), true, rebaseClip);
  assert.deepEqual(same.composition, c);
  assert.ok(isApplied(c, rec()));
  c.layout.type = "dual_pov";
  const one = applyPovChoice(c, rec(), true, rebaseClip).composition;
  assert.equal(one.layout.type, "center_crop");
  assert.equal(c.layout.type, "dual_pov"); // the input is never changed
});

test("dual and teammate set the layout and keep other dual settings", () => {
  const c = comp();
  c.layout.dual.separator_px = 8;
  const d = applyPovChoice(c, rec({ layout: "dual", source_id: "mate", arrangement: "pip", swap: true }), true, rebaseClip).composition;
  assert.equal(d.layout.type, "dual_pov");
  assert.deepEqual([d.layout.dual.second_source_id, d.layout.dual.arrangement, d.layout.dual.swap, d.layout.dual.separator_px], ["mate", "pip", true, 8]);
  // F4b: the teammate alone = a single-POV layout with one cut at 0
  c.layout.type = "dual_pov";
  const t = applyPovChoice(c, rec({ layout: "teammate", source_id: "mate" }), true, rebaseClip).composition;
  assert.equal(t.layout.type, "center_crop");
  assert.deepEqual(t.layout.pov_cuts, [{ id: "cut_1", at_ms: 0, source_id: "mate" }]);
  assert.ok(isApplied(t, rec({ layout: "teammate", source_id: "mate" })));
  assert.ok(!isApplied(t, rec()));
  assert.match(describeChoice(rec({ layout: "teammate", source_id: "mate" }), c), /teammate POV for the whole clip/);
  // back to yours: the cuts go, with a note
  const m = applyPovChoice(t, rec(), true, rebaseClip);
  assert.deepEqual(m.composition.layout.pov_cuts, []);
  assert.ok(m.notes.some((n) => /removed: your POV throughout/.test(n)));
});

test("Apply also uses the window as the clip; layout only doesn't", () => {
  const c = comp();
  const r = rec({ window: { in_ms: c.clip.in_ms + 1000, out_ms: c.clip.out_ms - 1000, payoff_ms: null, payoff: "", key: [0, 0] } });
  const full = applyPovChoice(c, r, false, rebaseClip);
  assert.deepEqual([full.composition.clip.in_ms, full.composition.clip.out_ms], [c.clip.in_ms + 1000, c.clip.out_ms - 1000]);
  assert.match(full.notes[0]!, /clip set to the recommended window/);
  const lay = applyPovChoice(c, r, true, rebaseClip);
  assert.deepEqual(lay.composition.clip, c.clip);
});

test("one apply is one undo step", () => {
  const c = comp();
  const next = applyPovChoice(c, rec({ layout: "dual", source_id: "mate", arrangement: "top_bottom" }), false, rebaseClip).composition;
  const h = record(empty<typeof c>(), c, 1000, false);
  const u = undo(h, next)!;
  assert.equal(u.state.layout.type, c.layout.type);
  assert.equal(redo(u.h, u.state)!.state.layout.type, "dual_pov");
});

test("dismiss is per window and per suggestion", () => {
  assert.notEqual(dismissKey("p", rec()), dismissKey("p", rec({ layout: "dual", source_id: "mate", arrangement: "pip" })));
});

// ---------- F4b: POV cuts ----------

const long = () => { const c = comp(); c.clip = { ...c.clip, in_ms: 0, out_ms: 12000 }; return c; };
const cut = (at_ms: number, source_id: string) => ({ at_ms, main_ms: at_ms, source_id, label: "", gain: 25, reason: "r", evidence_ids: ["e"] });

test("suggested cuts apply on a single layout, one undo step, and say so", () => {
  const c = long();
  c.layout.type = "dual_pov";
  const r = rec({ window: { in_ms: 0, out_ms: 12000, payoff_ms: null, payoff: "", key: [0, 0] }, cuts: [cut(3000, "mate"), cut(8000, c.clip.source_id)] });
  const a = applySuggestedCuts(c, r, rebaseClip);
  assert.equal(a.composition.layout.type, "center_crop");
  assert.deepEqual(a.composition.layout.pov_cuts.map((x) => [x.at_ms, x.source_id]), [[3000, "mate"], [8000, c.clip.source_id]]);
  assert.ok(cutsApplied(a.composition, r) && !cutsApplied(c, r));
  assert.ok(a.notes.includes("2 POV cuts"));
  const h = record(empty<typeof c>(), c, 1000, false);
  const u = undo(h, a.composition)!;
  assert.deepEqual(u.state.layout.pov_cuts, []);
  assert.deepEqual(redo(u.h, u.state)!.state.layout.pov_cuts, a.composition.layout.pov_cuts);
});

test("cut edits are checked with the schema's rules before they apply", () => {
  const c = long();
  const me = c.clip.source_id;
  const one = addCut(c, 4000, "mate");
  assert.deepEqual(one.problems, []);
  const c1 = one.composition!;
  assert.equal(c.layout.pov_cuts.length, 0); // the input is never changed
  assert.match(addCut(c1, 5000, me).problems.join(), /at least 2.5 s/);
  assert.match(addCut(c1, 11000, me).problems.join(), /last piece/);
  assert.match(addCut(c1, 8000, "mate").problems.join(), /already showing/);
  const c2 = addCut(c1, 8000, me).composition!;
  assert.deepEqual(c2.layout.pov_cuts.map((x) => [x.id, x.at_ms]), [["cut_1", 4000], ["cut_2", 8000]]);
  assert.match(moveCut(c2, "cut_2", 5000).problems.join(), /at least 2.5 s/);
  assert.equal(moveCut(c2, "cut_2", 7000).composition!.layout.pov_cuts[1]!.at_ms, 7000);
  assert.match(setCutSource(c2, "cut_2", "mate").problems.join(), /already showing/);
  // deleting the switch to the teammate leaves "back to yours" pointless: it goes too
  assert.deepEqual(deleteCut(c2, "cut_1").composition!.layout.pov_cuts, []);
  assert.deepEqual(deleteCut(c2, "cut_2").composition!.layout.pov_cuts.map((x) => x.id), ["cut_1"]);
  assert.deepEqual(suggestNewCut(c), { atMs: 6000, sourceId: "mate" });
});

test("cut edits undo one at a time", () => {
  const c0 = long();
  const c1 = addCut(c0, 4000, "mate").composition!;
  const c2 = moveCut(c1, "cut_1", 5000).composition!;
  let h = record(empty<typeof c0>(), c0, 1000, false);
  h = record(h, c1, 5000, false);
  const u1 = undo(h, c2)!;
  assert.equal(u1.state.layout.pov_cuts[0]!.at_ms, 4000);
  const u2 = undo(u1.h, u1.state)!;
  assert.deepEqual(u2.state.layout.pov_cuts, []);
});
