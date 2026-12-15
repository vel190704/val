// node --test src/editor/variantChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { describeExtras, describeHooks, musicOptions, musicValue, povOptions, povValue, setVariantMusic, setVariantPov, variantFromHooks } from "./variantChoice.ts";

const comp = () => {
  const c = structuredClone(SAMPLE);
  c.sources = [...c.sources.filter((s) => s.id === c.clip.source_id),
    { id: "mate", media_id: "m2", role: "teammate_pov", sync_offset_ms: 0, audio_tracks: [], cleanup: { trim: { left: 0, top: 0, right: 0, bottom: 0 }, cut_band: null } } as never];
  return c;
};

test("a variant from the hooks above changes nothing else", () => {
  const c = comp();
  const v = variantFromHooks(c, "v_x");
  assert.deepEqual(v.hooks, c.hooks);
  assert.notEqual(v.hooks, c.hooks); // a copy
  assert.deepEqual(describeExtras(v, c), []);
  assert.equal(describeHooks({ ...v.hooks, cold_open: null, freeze_frames: [], replays: [], speed_ramps: [], loop_ending: { ...v.hooks.loop_ending, enabled: false } }), "no hooks");
});

test("POV, music and memes are described against the Short", () => {
  const c = comp();
  const v = variantFromHooks(c, "v_x");
  v.layout = { ...structuredClone(c.layout), pov_cuts: [{ id: "c", at_ms: 0, source_id: "mate" }] };
  v.music_mode = "off";
  v.memes = [];
  const memes = c.overlays.filter((o) => o.type === "meme").length;
  assert.deepEqual(describeExtras(v, c), ["POV: teammate POV (mate) throughout", ...(c.audio.music ? ["no music"] : []), ...(memes ? ["no memes"] : [])]);
  v.layout = { ...v.layout, pov_cuts: [{ id: "a", at_ms: 3000, source_id: "mate" }, { id: "b", at_ms: 6000, source_id: c.clip.source_id }] };
  assert.equal(describeExtras(v, c)[0], "POV: 2 switches");
  v.layout = { ...v.layout, type: "dual_pov", pov_cuts: [], dual: { ...v.layout.dual, second_source_id: "mate", arrangement: "pip" } };
  assert.equal(describeExtras(v, c)[0], "POV: both (picture-in-picture, with teammate POV (mate))");
  v.music_mode = "set";
  v.music = { asset_id: "lib1", path: null, start_ms: 0, source_offset_ms: 0, loop: true, fade_in_ms: 500, fade_out_ms: 1500, licence_note: "CC0", bpm: null, beat_offset_ms: null, drops: [] };
  assert.equal(describeExtras(v, c)[1], "own music");
});

test("what equals the Short is not listed (e.g. \"Previous main\" right after a promote)", () => {
  const c = comp();
  const v = variantFromHooks(c, "v_prev");
  v.layout = structuredClone(c.layout);
  v.memes = structuredClone(c.overlays.filter((o) => o.type === "meme")) as never;
  if (c.audio.music) { v.music_mode = "set"; v.music = structuredClone(c.audio.music); } else v.music_mode = "off";
  assert.deepEqual(describeExtras(v, c), []);
});

const name = (sid: string) => (sid === "mate" ? "Bravo" : "you");

test("a variant's POV is set directly, keeping the rest of its layout", () => {
  const c = comp();
  c.layout.crop.zoom = 1.2 as never;
  let v = variantFromHooks(c, "v_x");
  assert.equal(povValue(v, c), "short");
  const opts = povOptions(v, c, name).map((o) => o.value);
  assert.deepEqual(opts, ["short", "above", "mine", "only:mate", "dual:top_bottom:mate", "dual:pip:mate"]);
  v = setVariantPov(v, c, "only:mate");
  assert.deepEqual(v.layout!.pov_cuts, [{ id: "cut_1", at_ms: 0, source_id: "mate" }]);
  assert.equal(v.layout!.crop.zoom, 1.2); // the Short's crop came along
  assert.equal(povValue(v, c), "only:mate");
  assert.deepEqual(describeExtras(v, c), ["POV: teammate POV (mate) throughout"]);
  v = setVariantPov(v, c, "dual:pip:mate");
  assert.equal(v.layout!.type, "dual_pov");
  assert.equal(v.layout!.dual.arrangement, "pip");
  assert.equal(povValue(v, c), "dual:pip:mate");
  v = setVariantPov(v, c, "mine");
  assert.equal(v.layout!.type, c.layout.type === "dual_pov" ? "center_crop" : c.layout.type);
  assert.deepEqual(v.layout!.pov_cuts, []);
  assert.equal(setVariantPov(v, c, "short").layout, null);
  assert.throws(() => setVariantPov(v, c, "dual:pip:nobody"), /isn't in this Short/);
  // switches copied from the layout above, then shown as the variant's own when the Short changes
  c.layout.pov_cuts = [{ id: "a", at_ms: 3000, source_id: "mate" }, { id: "b", at_ms: 6000, source_id: c.clip.source_id }];
  v = setVariantPov(v, c, "above");
  assert.equal(povValue(v, c), "above");
  c.layout.pov_cuts = [];
  assert.equal(povValue(v, c), "custom");
  assert.equal(povOptions(v, c, name).at(-1)!.label, "its own 2 switches");
  assert.equal(setVariantPov(v, c, "custom"), v);
});

test("a teammate throughout is refused on a clip too short for a POV piece", () => {
  const c = comp();
  c.clip.out_ms = c.clip.in_ms + 2000;
  const v = variantFromHooks(c, "v_x");
  assert.ok(povOptions(v, c, name).find((o) => o.value === "only:mate")!.disabled);
  assert.throws(() => setVariantPov(v, c, "only:mate"));
});

test("a variant's music is set directly: keep, copy, off or a library track", () => {
  const c = comp();
  c.audio.music = { asset_id: "short", path: null, start_ms: 0, source_offset_ms: 1234, loop: true, fade_in_ms: 500, fade_out_ms: 1500, licence_note: "CC0", bpm: 100, beat_offset_ms: 50, drops: [{ start_ms: 1000, end_ms: 2000 }] };
  const lib = [{ id: "short", name: "Mine", licence: "CC0" }, { id: "hype", name: "Hype", licence: "CC-BY", attribution: "Someone", bpm: 128, beat_offset_ms: 20 }];
  let v = variantFromHooks(c, "v_x");
  assert.equal(musicValue(v, c), "keep");
  assert.deepEqual(musicOptions(v, c, lib).map((o) => o.value), ["keep", "above", "off", "set:short", "set:hype"]);
  v = setVariantMusic(v, c, "set:hype", lib);
  assert.equal(v.music_mode, "set");
  assert.deepEqual([v.music!.asset_id, v.music!.source_offset_ms, v.music!.bpm, v.music!.beat_offset_ms, v.music!.licence_note, v.music!.drops], ["hype", 0, 128, 20, "CC-BY · Someone", []]);
  assert.equal(musicValue(v, c), "set:hype");
  assert.deepEqual(describeExtras(v, c), ["own music"]);
  v = setVariantMusic(v, c, "set:short", lib); // the Short's own track keeps its timing and drops
  assert.deepEqual(v.music, c.audio.music);
  assert.notEqual(v.music, c.audio.music);
  assert.equal(musicValue(v, c), "above");
  v = setVariantMusic(v, c, "off", lib);
  assert.deepEqual([v.music_mode, v.music], ["off", null]);
  assert.deepEqual(describeExtras(v, c), ["no music"]);
  v = setVariantMusic(v, c, "keep", lib);
  assert.deepEqual([v.music_mode, v.music], ["keep", null]);
  assert.throws(() => setVariantMusic(v, c, "set:gone", lib), /isn't in the library/);
  c.audio.music = null;
  assert.ok(musicOptions(v, c, lib).find((o) => o.value === "above")!.disabled);
  assert.throws(() => setVariantMusic(v, c, "above", lib));
});

test("D-068: a variant edit is one undo step and undo/redo never touch the Short", async () => {
  const { withVariant, writeVariantEdit } = await import("../../../packages/composition/src/variant.ts");
  const { empty, record, undo, redo } = await import("./history.ts");
  const c = comp();
  c.variants = [variantFromHooks(c, "v1")];
  const edit = (x: typeof c, fn: (a: typeof c) => void) => { const a = structuredClone(withVariant(x, "v1")); fn(a); return writeVariantEdit(x, "v1", a); };
  let h = empty<typeof c>();
  h = record(h, c, 1000);
  const c1 = edit(c, (a) => { a.audio.ducking.music_gain_normal = 0.1; });
  h = record(h, c1, 5000);
  const c2 = edit(c1, (a) => { a.overlays = a.overlays.filter((o) => o.type !== "meme"); });
  for (const x of [c1, c2]) {
    assert.deepEqual({ ...x, variants: [] }, { ...c, variants: [] }); // the Short never changes
  }
  assert.equal(c2.variants[0]!.ducking!.music_gain_normal, 0.1);
  const u = undo(h, c2)!;
  assert.deepEqual(u.state, c1);
  const u2 = undo(u.h, u.state)!;
  assert.deepEqual(u2.state, c);
  assert.deepEqual(redo(u2.h, u2.state)!.state, c1);
});
