// node --test src/editor/variantChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { describeExtras, describeHooks, variantFromHooks } from "./variantChoice.ts";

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
