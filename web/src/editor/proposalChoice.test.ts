// node --test src/editor/proposalChoice.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { SAMPLE } from "../../../packages/composition/src/sample.ts";
import { applyProposal, blockedBy, type Proposal, type ProposalItem } from "./proposalChoice.ts";

const item = (id: string, kind: string, data: Record<string, unknown>, needs_clip = false): ProposalItem =>
  ({ id, kind, title: id, reasons: ["r"], data, evidence_ids: [], needs_clip, confidence: null, warnings: [] });

function proposal(inMs: number, outMs: number): Proposal {
  return {
    moment_key: "m", title: "t", summary: [], evidence: [], in_ms: inMs, out_ms: outMs, mood: "hype",
    event_confidence: 0.8, entertainment: 0.5, uncertainty: [], captions: { state: "none", lines: [], note: "" },
    story: {} as Proposal["story"],
    items: [
      item("clip", "clip", { in_ms: inMs, out_ms: outMs }),
      item("hooks", "hooks", { hooks: { cold_open: null, freeze_frames: [], replays: [{ id: "story_replay", from_ms: 500, to_ms: 1500, speed: 0.5, label: "REPLAY" }], speed_ramps: [], loop_ending: { enabled: true, crossfade_ms: 400 }, flash_ms: 120 } }, true),
      item("meme0", "meme", { suggestion: { asset_id: "lib_goat", name: "goat", kind: "meme_image", fit: 0.8, category: "clutch", start_ms: 800, end_ms: 2000, enter: "pop", motion: "none", scale: 0.5, muted: true, reasons: [], evidence_ids: [], sfx: null, warnings: [] } }, true),
      item("drop0", "drop", { suggestion: { kind: "drop", title: "d", reasons: [], evidence_ids: [], data: { start_ms: 900, end_ms: 1400 }, licence: null, requires_confirm: false, needs_music: true, moment_key: null, warnings: [] } }, true),
      item("music0", "music", { suggestion: { kind: "music", title: "anthem", reasons: [], evidence_ids: [], data: { asset_id: "lib_m", bpm: 120, beat_offset_ms: 0, source_offset_ms: 50 }, licence: "CC0", requires_confirm: false, needs_music: false, moment_key: null, warnings: [] } }),
      item("transition", "transition", { style: "zoom" }),
      item("title", "title", { style: "title_slam", text: "CLUTCH" }),
    ],
  };
}

test("everything picked: clip first, then hooks, memes, music before its drop, transition, title", () => {
  const c = structuredClone(SAMPLE);
  const p = proposal(c.clip.in_ms + 200, c.clip.out_ms);
  const all = new Set(p.items.map((i) => i.id));
  const { comp } = applyProposal(c, p, all);
  assert.deepEqual([comp.clip.in_ms, comp.hooks.replays[0]?.id, comp.audio.music?.asset_id, comp.audio.music?.drops.length, comp.transition.style, comp.intro.text],
    [c.clip.in_ms + 200, "story_replay", "lib_m", 1, "zoom", "CLUTCH"]);
  assert.ok(comp.overlays.some((o) => o.type === "meme" && o.asset_id === "lib_goat"));
});

test("clip-timed items need the clip, drops need music", () => {
  const c = structuredClone(SAMPLE);
  const p = proposal(c.clip.in_ms + 200, c.clip.out_ms);
  const hooks = p.items.find((i) => i.id === "hooks")!, drop = p.items.find((i) => i.id === "drop0")!;
  assert.match(blockedBy(p, c, new Set(["hooks"]), hooks) ?? "", /clip/);
  assert.equal(blockedBy(p, c, new Set(["hooks", "clip"]), hooks), null);
  assert.match(blockedBy(p, c, new Set(["clip", "drop0"]), drop) ?? "", /music/);
  assert.throws(() => applyProposal(c, p, new Set(["hooks"])));
  const same = proposal(c.clip.in_ms, c.clip.out_ms);
  assert.equal(blockedBy(same, c, new Set(["hooks"]), same.items[1]!), null);
});

test("G3: callouts and punch-ins become overlays; the punch-in aims at the crosshair", () => {
  const c = structuredClone(SAMPLE);
  const p = proposal(c.clip.in_ms, c.clip.out_ms);
  p.items.push(item("callout", "callout", { overlay: { type: "callout", text: "CLUTCH", start_ms: 1000, end_ms: 99_999, evidence_ids: ["o1"] } }, true));
  p.items.push({ ...item("punch", "zoom", { overlay: { type: "zoom_punch", start_ms: 900, end_ms: 1600, zoom: 1.35, ease_ms: 120, center: "crosshair" } }, true), default_on: false });
  const { comp } = applyProposal(c, p, new Set(["callout", "punch"]), undefined, { x: 0.5, y: 0.42 });
  const co = comp.overlays.find((o) => o.type === "callout")!;
  const z = comp.overlays.find((o) => o.type === "zoom_punch" && o.id.startsWith("ai_"))!;
  assert.ok(co.end_ms <= c.clip.out_ms - c.clip.in_ms && (co as { text: string }).text === "CLUTCH");
  assert.deepEqual([(z as { center_x: number }).center_x, (z as { center_y: number }).center_y, "center" in z], [0.5, 0.42, false]);
});
