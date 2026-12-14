// node --test src/editor/povChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { rebaseClip } from "../../../packages/composition/src/rebase.ts";
import { applyPovChoice, describeChoice, dismissKey, isApplied, type PovRecommendation } from "./povChoice.ts";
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
  const t = applyPovChoice(c, rec({ layout: "teammate", source_id: "mate" }), true, rebaseClip).composition;
  assert.deepEqual([t.layout.dual.arrangement, t.layout.dual.swap], ["pip", true]);
  assert.ok(isApplied(t, rec({ layout: "teammate", source_id: "mate" })));
  assert.match(describeChoice(rec({ layout: "teammate", source_id: "mate" }), c), /teammate POV full-screen/);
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
