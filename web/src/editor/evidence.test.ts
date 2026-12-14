// node --test src/editor/evidence.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { describe, type Observation } from "./evidence.ts";

const o = (kind: string, value: Record<string, unknown>, extra: Partial<Observation> = {}): Observation => ({
  id: "o", t_ms: 0, end_ms: 0, kind, value, confidence: 0.9, basis: "observed", evidence: {},
  verdict: "none", corrected: null, ...extra,
});

test("observations read as plain evidence, names exactly as read", () => {
  assert.equal(describe(o("round_end", { winner: "defenders" })), "round over: defenders won");
  assert.equal(describe(o("round_end", { result: "loss" })), "round over: loss");
  assert.equal(describe(o("player_action", { action: "defusing", name_text: "atPlayer" })), '"atPlayer" defusing');
  assert.equal(describe(o("killfeed_entry", { names_text: ["A", "B"] })), "killfeed shows A · B");
  assert.equal(describe(o("phase", { phase: "match_point" })), "match point phase");
  assert.equal(describe(o("health_drop", { from: 72, to: 28 }, { basis: "interpreted" })), "health 72 → 28");
});

test("a correction replaces what was read", () => {
  const x = o("killfeed_entry", { names_text: ["Alpba", "B"] }, { verdict: "corrected", corrected: { names_text: ["Alpha", "B"] } });
  assert.equal(describe(x), "killfeed shows Alpha · B");
});
