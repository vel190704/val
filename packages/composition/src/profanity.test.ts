import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { bleepRanges, maskText, maskComposition } from "./profanity.ts";
import { buildEditList } from "./timeline.ts";
import { SAMPLE } from "./sample.ts";

const cases = JSON.parse(readFileSync(new URL("./profanity.cases.json", import.meta.url), "utf8")) as { text: string; masked: string; extra: string[] }[];

test("profanity.cases.json", () => {
  for (const c of cases) assert.equal(maskText(c.text, c.extra), c.masked, c.text);
});

test("maskComposition masks captions, words and cards only when enabled", () => {
  const c = structuredClone(SAMPLE);
  c.captions.segments = [{ id: "s", start_ms: 0, end_ms: 1000, text: "oh shit", words: [{ w: "oh", s: 0, e: 400, emph: false }, { w: "shit", s: 400, e: 900, emph: true }], speaker_player_id: null, uncertain: false }];
  assert.equal(maskComposition(c), c);
  c.profanity = { mask_text: true, bleep: "off", extra_words: [] };
  const m = maskComposition(c);
  assert.equal(m.captions.segments[0]!.text, "oh s***");
  assert.equal(m.captions.segments[0]!.words[1]!.w, "s***");
  assert.equal(c.captions.segments[0]!.text, "oh shit"); // not mutated
});

test("bleep ranges follow replays (same numbers as test_profanity.py)", () => {
  const c = structuredClone(SAMPLE);
  c.clip = { ...c.clip, in_ms: 0, out_ms: 10000 };
  c.captions.segments = [{ id: "c1", start_ms: 1000, end_ms: 3000, text: "what the fuck bro", speaker_player_id: null, uncertain: false,
    words: [{ w: "what", s: 1000, e: 1300, emph: false }, { w: "the", s: 1300, e: 1500, emph: false }, { w: "fuck", s: 2000, e: 2400, emph: false }, { w: "bro", s: 2400, e: 2800, emph: false }] }];
  assert.deepEqual(bleepRanges(c, buildEditList(c.hooks, 10000)), [[1960, 2440]]);
  c.hooks.replays = [{ id: "r", from_ms: 1500, to_ms: 3000, speed: 0.5, label: null }] as typeof c.hooks.replays;
  assert.deepEqual(bleepRanges(c, buildEditList(c.hooks, 10000)), [[1960, 2440], [3920, 4880]]);
});
