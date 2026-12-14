// node --test src/editor/moments.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { edgeWords, effective, eventWords, refLine, type Moment, type MomentRef } from "./moments.ts";

const m = (extra: Partial<Moment> = {}): Moment => ({
  id: "m", key: "k", start_ms: 0, end_ms: 1, title: "round banner", why: [], event_confidence: 0.927,
  event_basis: "observed", entertainment: { score: 22, breakdown: [], missing: [], coverage: "2 of 4" },
  evidence: [], uncertain: [], clip: { in_ms: 5000, out_ms: 13000, edges: [
    { edge: "in", basis: "heuristic", reason: "4 s lead-up" }, { edge: "out", basis: "evidence", reason: "the reaction ends" },
    { edge: "in", basis: "evidence", reason: "moved to keep the line" }] },
  incident_ids: [], anchor: "event", status: "candidate", override: null, built_at: "", ...extra,
});

test("edits win, numbers stay apart", () => {
  assert.deepEqual(effective(m()), { title: "round banner", in_ms: 5000, out_ms: 13000, edited: false });
  assert.deepEqual(effective(m({ override: { in_ms: 6000 } })), { title: "round banner", in_ms: 6000, out_ms: 13000, edited: true });
  assert.equal(eventWords(m()), "93%");
  assert.equal(eventWords(m({ event_confidence: null, anchor: "reaction" })), "no gameplay claim");
  assert.equal(eventWords(m({ event_confidence: 1, event_basis: "confirmed by you" })), "100% (confirmed by you)");
});

test("each edge says whether it is evidence or a rule of thumb", () => {
  assert.equal(edgeWords(m()), "in: moved to keep the line · out: the reaction ends");
  assert.equal(edgeWords(m({ clip: { in_ms: 0, out_ms: 1, edges: [{ edge: "in", basis: "heuristic", reason: "4 s lead-up" }] } })),
    "in: 4 s lead-up (rule of thumb)");
});

test("evidence keeps its recording time", () => {
  const r: MomentRef = { type: "observation", id: "o", pov: "teammate POV", recording_ms: 9667, main_ms: 10000,
    main_end_ms: 11000, kind: "round_end", raw: ["DEFEND ERSWON"], confidence: 0.85, note: "none" };
  assert.equal(refLine(r, (ms) => `${ms / 1000}s`), "teammate POV · HUD · 9.667s in its recording = 10s here · 85% · read: “DEFEND ERSWON”");
});
