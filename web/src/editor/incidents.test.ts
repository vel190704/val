// node --test src/editor/incidents.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { effective, evidenceLine, ordered, povs, type Incident, type IncidentEvidence } from "./incidents.ts";

const ev = (extra: Partial<IncidentEvidence> = {}): IncidentEvidence => ({
  id: "e", source: "hud_ocr", media_id: "m", source_id: "s", pov: "your POV", recording_ms: 10000,
  recording_end_ms: 11000, main_ms: 10000, main_end_ms: 11000, kind: "round_end", value: {},
  raw: ["DEFENDERS WON"], confidence: 0.9, basis: "observed", verdict: "none", ...extra,
});
const inc = (extra: Partial<Incident> = {}): Incident => ({
  id: "i", key: "k", start_ms: 10000, end_ms: 11000, kind: "round_end", title: "round banner",
  confidence: 0.9, basis: "observed", facts: [], evidence: [ev()], contradictions: [],
  summary: [{ text: "built", evidence_ids: ["e"] }], clip: { in_ms: 5000, out_ms: 13000, reason: "r" },
  status: "candidate", override: null, built_at: "", ...extra,
});
const fmt = (ms: number) => `${ms / 1000}s`;

test("the creator's corrections win", () => {
  assert.deepEqual(effective(inc()).clip, { in_ms: 5000, out_ms: 13000, reason: "r" });
  const e = effective(inc({ override: { title: "Retake", clip: { in_ms: 1, out_ms: 2 } } }));
  assert.equal(e.title, "Retake");
  assert.deepEqual(e.clip, { in_ms: 1, out_ms: 2 });
  assert.equal(e.summary[0]!.text, "built");
  assert.ok(e.corrected);
});

test("evidence keeps its own recording time and the raw text", () => {
  assert.equal(evidenceLine(ev(), fmt), "your POV · HUD · 10s · 90% · read: “DEFENDERS WON”");
  const mate = ev({ pov: "teammate POV", recording_ms: 9667, main_ms: 10000, verdict: "confirmed" });
  assert.equal(evidenceLine(mate, fmt),
    "teammate POV · HUD · 9.667s in its recording = 10s here · 90% · read: “DEFENDERS WON” · confirmed");
});

test("order: confirmed, then candidates by time, rejected last; POV chips", () => {
  const xs = ordered([inc({ id: "r", status: "rejected", start_ms: 0 }), inc({ id: "b", start_ms: 9 }),
    inc({ id: "a", start_ms: 1 }), inc({ id: "c", status: "confirmed", start_ms: 50 })]);
  assert.deepEqual(xs.map((x) => x.id), ["c", "a", "b", "r"]);
  assert.deepEqual(povs(inc({ evidence: [ev(), ev({ pov: "teammate POV" }), ev()] })), ["your POV", "teammate POV"]);
});
