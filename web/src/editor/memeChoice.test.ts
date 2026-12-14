// node --test src/editor/memeChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { applyMemeSuggestion, isUsed, type MemeSuggestion } from "./memeChoice.ts";
import { empty, record, undo } from "./history.ts";

const sug = (o: Partial<MemeSuggestion> = {}): MemeSuggestion => ({
  asset_id: "lib_goat", name: "goat", kind: "meme_image", fit: 0.8, category: "clutch", start_ms: 1000, end_ms: 2800,
  enter: "bounce", motion: "pulse", scale: 0.5, muted: true, reasons: ["r"], evidence_ids: ["e"], sfx: null, warnings: [], ...o,
});

test("a suggestion becomes a meme overlay, placed by the editor, without changing the input", () => {
  const c = structuredClone(SAMPLE);
  const n0 = c.overlays.length;
  const out = applyMemeSuggestion(c, sug(), true, () => ({ x: 0.3, y: 0.6 }));
  assert.equal(c.overlays.length, n0);
  const m = out.overlays[out.overlays.length - 1]!;
  assert.deepEqual([m.type, m.start_ms, m.end_ms, (m as { x: number }).x, (m as { enter: string }).enter], ["meme", 1000, 2800, 0.3, "bounce"]);
  assert.ok(isUsed(out, sug()) && !isUsed(c, sug()));
});

test("its sound effect comes along only when asked, and ids stay unique", () => {
  const c = structuredClone(SAMPLE);
  const s = sug({ sfx: { asset_id: "lib_horn", name: "horn", reasons: [] } });
  const a = applyMemeSuggestion(applyMemeSuggestion(c, s, true), s, false);
  const ids = a.overlays.map((o) => o.id);
  assert.equal(new Set(ids).size, ids.length);
  assert.equal(a.overlays.filter((o) => o.type === "sfx" && o.asset_id === "lib_horn").length, 1);
});

test("times stay inside the clip and one apply is one undo step", () => {
  const c = structuredClone(SAMPLE);
  const clip = c.clip.out_ms - c.clip.in_ms;
  const out = applyMemeSuggestion(c, sug({ start_ms: clip + 500, end_ms: clip + 3000 }), false);
  const m = out.overlays[out.overlays.length - 1]!;
  assert.ok(m.start_ms < clip && m.end_ms <= clip);
  const u = undo(record(empty<typeof c>(), c, 0, false), out)!;
  assert.equal(u.state.overlays.length, c.overlays.length);
});
