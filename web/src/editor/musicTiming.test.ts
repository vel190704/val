// node --test src/editor/musicTiming.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { withVariant, writeVariantEdit } from "../../../packages/composition/src/variant.ts";
import { addDropAt, removeDrop, setDrop, setFades, setMusicEnd, setMusicStart } from "./musicTiming.ts";

const comp = () => {
  const c = structuredClone(SAMPLE);
  c.clip = { ...c.clip, in_ms: 0, out_ms: 10000 };
  c.audio.music = { asset_id: "t", path: null, start_ms: 0, source_offset_ms: 1500, loop: true, fade_in_ms: 500, fade_out_ms: 1500, licence_note: "CC0", bpm: null, beat_offset_ms: null, drops: [], end_ms: null };
  return c;
};

test("start, end and fades are separate settings, checked against each other", () => {
  let c = comp();
  c = setMusicStart(c, 1200);
  c = setMusicEnd(c, 8000);
  c = setFades(c, 0, 700);
  const m = c.audio.music!;
  assert.deepEqual([m.start_ms, m.source_offset_ms, m.end_ms, m.fade_in_ms, m.fade_out_ms], [1200, 1500, 8000, 0, 700]);
  assert.throws(() => setMusicEnd(c, 1000), /stop after it starts/);
  assert.throws(() => setMusicStart(c, 9000), /start before it stops/);
  assert.throws(() => setMusicStart(c, 10000), /clip is only 10.00 s long/);
  assert.equal(setMusicEnd(c, 99999).audio.music!.end_ms, 10000); // clamped to the clip
  assert.equal(setMusicEnd(c, null).audio.music!.end_ms, null); // to the end of the Short
  assert.equal(comp().audio.music!.end_ms, null); // the input is never changed
});

test("drops: add at the playhead, edit, remove; no overlaps", () => {
  let c = addDropAt(comp(), 3000);
  c = addDropAt(c, 1000, 400);
  assert.deepEqual(c.audio.music!.drops, [{ start_ms: 1000, end_ms: 1400 }, { start_ms: 3000, end_ms: 3500 }]);
  assert.throws(() => addDropAt(c, 3200), /already a drop/);
  assert.throws(() => addDropAt(c, 9950), /too close/);
  c = setDrop(c, 1, 2000, 2600);
  assert.deepEqual(c.audio.music!.drops[1], { start_ms: 2000, end_ms: 2600 });
  assert.throws(() => setDrop(c, 0, 1900, 2100), /overlap/);
  assert.equal(removeDrop(c, 0).audio.music!.drops.length, 1);
});

test("timing edits in variant mode go into the variant's own music only", () => {
  const c = comp();
  c.variants = [{ id: "v", name: "V", hooks: structuredClone(c.hooks), title_text: null, layout: null, music_mode: "keep", music: null, memes: null, ducking: null }];
  const out = writeVariantEdit(c, "v", setMusicEnd(addDropAt(withVariant(c, "v"), 4000), 6000));
  assert.deepEqual(out.audio, c.audio);
  const v = out.variants[0]!;
  assert.equal(v.music_mode, "set");
  assert.deepEqual([v.music!.end_ms, v.music!.drops, v.music!.licence_note], [6000, [{ start_ms: 4000, end_ms: 4500 }], "CC0"]);
});
