// node --test src/editor/storyChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { applyStory, hooksNeedClip, partsOf, type StoryPlan } from "./storyChoice.ts";

const plan = (o: Partial<StoryPlan> = {}): StoryPlan => ({
  moment_key: "m", title: "t", in_ms: SAMPLE.clip.in_ms, out_ms: SAMPLE.clip.out_ms, payoff_ms: 2000, mood: "hype",
  sections: [], decisions: [], missing: [], duration_ms: 0, target_s: [12, 35], score: 1,
  hooks: {
    cold_open: { from_ms: 1500, to_ms: 2500, speed: 1, label: null }, freeze_frames: [],
    replays: [{ id: "story_replay", from_ms: 1000, to_ms: 2400, speed: 0.5, label: "REPLAY" }],
    speed_ramps: [], loop_ending: { enabled: true, crossfade_ms: 400 }, flash_ms: 120,
  },
  ...o,
});

test("chosen parts replace that kind of hook; the rest stay", () => {
  const c = structuredClone(SAMPLE);
  c.hooks.freeze_frames = [{ id: "mine", at_ms: 500, hold_ms: 800, label: null }];
  const { comp } = applyStory(c, plan(), new Set(["replay"]));
  assert.equal(comp.hooks.replays[0]?.id, "story_replay");
  assert.equal(comp.hooks.cold_open ?? null, c.hooks.cold_open ?? null);
  assert.equal(comp.hooks.freeze_frames[0]?.id, "mine");
  assert.equal(c.hooks.replays.length, SAMPLE.hooks.replays.length); // input untouched
});

test("a different clip goes through rebase, and hooks without it are refused", () => {
  const c = structuredClone(SAMPLE);
  const p = plan({ in_ms: c.clip.in_ms + 500, out_ms: c.clip.out_ms });
  assert.ok(partsOf(p, c).includes("clip"));
  assert.ok(hooksNeedClip(p, c, new Set(["replay"])));
  assert.throws(() => applyStory(c, p, new Set(["replay"])));
  const { comp } = applyStory(c, p, new Set(["clip", "replay", "cold_open"]));
  assert.deepEqual([comp.clip.in_ms, comp.clip.out_ms], [p.in_ms, p.out_ms]);
  assert.equal(comp.hooks.cold_open?.from_ms, 1500);
});
