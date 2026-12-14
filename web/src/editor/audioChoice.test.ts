// node --test src/editor/audioChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { applyAudio, canApply, isApplied, removeDrop, type AudioSuggestion } from "./audioChoice.ts";

const sug = (kind: AudioSuggestion["kind"], data: Record<string, unknown>, o: Partial<AudioSuggestion> = {}): AudioSuggestion => ({
  kind, title: kind, reasons: [], evidence_ids: [], data, licence: "CC0", requires_confirm: false, needs_music: false, moment_key: null, warnings: [], ...o,
});
const withMusic = () => applyAudio(structuredClone(SAMPLE), sug("music", { asset_id: "lib_m", bpm: 120, beat_offset_ms: 40, source_offset_ms: 210 }));

test("music is set with the aligned start and its licence; the input is untouched", () => {
  const c = structuredClone(SAMPLE);
  const out = withMusic();
  assert.equal(c.audio.music ?? null, SAMPLE.audio.music ?? null);
  assert.deepEqual([out.audio.music?.asset_id, out.audio.music?.source_offset_ms, out.audio.music?.bpm, out.audio.music?.licence_note], ["lib_m", 210, 120, "CC0"]);
});

test("replacing the creator's music needs confirmation", () => {
  const s = sug("music", { asset_id: "lib_other" }, { requires_confirm: true });
  assert.throws(() => applyAudio(withMusic(), s));
  assert.equal(applyAudio(withMusic(), s, true).audio.music?.asset_id, "lib_other");
});

test("drops need music, stay sorted, survive a music change and can be removed", () => {
  const d1 = sug("drop", { start_ms: 2000, end_ms: 2600 }, { needs_music: true });
  assert.ok(!canApply(structuredClone(SAMPLE), d1));
  let c = applyAudio(withMusic(), d1);
  c = applyAudio(c, sug("drop", { start_ms: 500, end_ms: 900 }));
  assert.deepEqual(c.audio.music?.drops.map((x) => x.start_ms), [500, 2000]);
  assert.ok(isApplied(c, d1) && !canApply(c, d1));
  c = applyAudio(c, sug("music", { asset_id: "lib_x" }, { requires_confirm: true }), true);
  assert.equal(c.audio.music?.drops.length, 2);
  assert.deepEqual(removeDrop(c, 0).audio.music?.drops.map((x) => x.start_ms), [2000]);
});

test("align, sfx and level", () => {
  let c = applyAudio(withMusic(), sug("align", { source_offset_ms: 95 }));
  assert.equal(c.audio.music?.source_offset_ms, 95);
  c = applyAudio(c, sug("sfx", { asset_id: "lib_boom", start_ms: 1000, end_ms: 9_999_999, gain_db: -3 }));
  const sx = c.overlays.find((o) => o.type === "sfx" && o.asset_id === "lib_boom")!;
  assert.ok(sx.end_ms <= c.clip.out_ms - c.clip.in_ms);
  c = applyAudio(c, sug("level", { music_gain_normal: 0.35, enabled: true, duck_under: ["narration", "voice_chat", "my_mic"] }));
  assert.deepEqual([c.audio.ducking.music_gain_normal, c.audio.ducking.duck_under.length], [0.35, 3]);
  assert.ok(!canApply(c, sug("beat_note", {})));
});
