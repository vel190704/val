// node --experimental-strip-types --test src/timeline.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { buildEditList, mapTime, switchTimes } from "./timeline.ts";
import { transitionSfx } from "./transitions.ts";

const cases = JSON.parse(readFileSync(new URL("./timeline.cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`edit list matches Python: ${c.name}`, () => {
    const el = buildEditList(c.hooks, c.clip_ms);
    assert.deepEqual(el, c.expect);
    for (const [t, side, want] of c.map) assert.equal(mapTime(el, t, side), want, `map(${t}, ${side})`);
    assert.deepEqual(switchTimes(el), c.switches);
    assert.deepEqual(transitionSfx(switchTimes(el), 261), c.whoosh_261);
  });
}

test("unmapTime inverts mapTime on main pieces", async () => {
  const { unmapTime } = await import("./timeline.ts");
  for (const c of cases) {
    const el = buildEditList(c.hooks, c.clip_ms);
    for (const p of el.pieces.filter((x: { kind: string }) => x.kind === "main")) {
      const mid = Math.round((p.src_start_ms + p.src_end_ms) / 2);
      assert.ok(Math.abs(unmapTime(el, mapTime(el, mid)) - mid) <= 2, `${c.name} @${mid}`);
    }
  }
});

test("D-068: the music's start / end map like timeline.py::music_span", async () => {
  const { musicSpan } = await import("./timeline.ts");
  for (const c of cases) {
    const el = buildEditList(c.hooks, c.clip_ms);
    const m = (end: number | null) => ({ audio: { music: { start_ms: 1500, end_ms: end } } }) as never;
    assert.deepEqual(musicSpan(m(7200), el), c.music_span, c.name);
    assert.deepEqual(musicSpan(m(null), el), [c.music_span[0], null], c.name);
  }
});

test("music drops map through the main pass like timeline.py::music_drop_ranges", async () => {
  const { SAMPLE } = await import("./sample.ts");
  const { musicDropRanges } = await import("./timeline.ts");
  const c = structuredClone(SAMPLE);
  c.clip = { ...c.clip, in_ms: 0, out_ms: 12000 };
  c.hooks = { ...c.hooks, cold_open: null, replays: [], speed_ramps: [], freeze_frames: [{ id: "f", at_ms: 3000, hold_ms: 1000, label: null }] };
  c.audio.music = { asset_id: null, path: "m.m4a", start_ms: 0, source_offset_ms: 0, loop: true, fade_in_ms: 0, fade_out_ms: 0, licence_note: null, bpm: null, beat_offset_ms: null, drops: [{ start_ms: 4000, end_ms: 5000 }] };
  const el = buildEditList(c.hooks, c.clip.out_ms - c.clip.in_ms);
  assert.deepEqual(musicDropRanges(c, el), [[5000, 6000]]); // same case as test_audio_suggest.py
});
