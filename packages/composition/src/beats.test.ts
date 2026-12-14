// node --test src/beats.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { beatGridOut, nearestBeat, snapMusicOffset, snapZoomPunches } from "./beats.ts";
import { memeMotion } from "./motion.ts";
import { SAMPLE } from "./sample.ts";
import { buildEditList } from "./timeline.ts";
import type { Composition, Music } from "./types.generated";

const music = (o: Partial<Music> = {}): Music => ({ asset_id: "lib_m", path: null, start_ms: 0, source_offset_ms: 0, loop: true, fade_in_ms: 0, fade_out_ms: 0, licence_note: null, ...o });
const A = { bpm: 120, beat_offset_ms: 100 };

test("the grid follows the music's start and offset", () => {
  const el = buildEditList(SAMPLE.hooks, 10000);
  assert.deepEqual(beatGridOut(music(), A, el), { periodMs: 500, phaseMs: 100 });
  assert.deepEqual(beatGridOut(music({ source_offset_ms: 300 }), A, el), { periodMs: 500, phaseMs: 300 }); // 100-300 = -200 -> 300
  assert.equal(beatGridOut(music(), { bpm: 0, beat_offset_ms: 0 }, el), null);
});

test("snapping the offset puts a beat on the target, moving it less than half a beat", () => {
  const el = buildEditList(SAMPLE.hooks, 10000);
  for (const t of [0, 1234, 4321, 9999]) {
    const off = snapMusicOffset(music({ source_offset_ms: 50 }), A, el, t);
    assert.ok(off >= 0);
    const g = beatGridOut(music({ source_offset_ms: off }), A, el)!;
    assert.ok(Math.abs(nearestBeat(g, t) - t) <= 1, `t=${t} off=${off}`);
  }
});

test("zoom punches near a beat jump onto it; far ones stay", () => {
  const c: Composition = structuredClone(SAMPLE);
  c.overlays = [
    { type: "zoom_punch", id: "z1", start_ms: 1180, end_ms: 1600, center_x: 0.5, center_y: 0.5, zoom: 1.4, ease_ms: 120 },
    { type: "zoom_punch", id: "z2", start_ms: 1000, end_ms: 1400, center_x: 0.5, center_y: 0.5, zoom: 1.4, ease_ms: 120 },
  ] as Composition["overlays"];
  const el = buildEditList(c.hooks, 10000);
  const out = snapZoomPunches(c, el, { periodMs: 500, phaseMs: 100 }, 90);
  assert.deepEqual(out.map((o) => [o.start_ms, o.end_ms]), [[1100, 1520], [1000, 1400]]);
});

test("pulse peaks on the beat; shake settles down", () => {
  const g = { periodMs: 500, phaseMs: 100 };
  assert.ok(memeMotion("pulse", 100, 1000, g).scale > 1.07); // output 1100 = a beat
  assert.ok(memeMotion("pulse", 350, 1000, g).scale < 1.02);
  const amp = (t0: number) => Math.max(...Array.from({ length: 50 }, (_, i) => Math.abs(memeMotion("shake", t0 + i * 7, 0, null).rot)));
  assert.ok(amp(0) > 2 * amp(2000));
});
