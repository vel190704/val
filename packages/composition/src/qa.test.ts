// node --test src/qa.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { compositionQa, lineCount, textWidth } from "./qa.ts";
import { SAMPLE } from "./sample.ts";
import type { Composition } from "./types.generated";

const base = (): Composition => structuredClone(SAMPLE);
const kinds = (c: Composition, inp = {}) => compositionQa(c, inp).map((w) => w.kind);

const meme = (o: Partial<Record<string, unknown>> = {}) => ({
  type: "meme", id: "m1", start_ms: 500, end_ms: 2500, asset_id: "lib_meme", path: null,
  x: 0.5, y: 0.35, scale: 0.6, rotation_deg: 0, enter: "pop", exit: "fade", muted: true, ...o,
}) as unknown as Composition["overlays"][number];
const chat = (o: Partial<Record<string, unknown>> = {}) => ({
  type: "chat_card", id: "k1", start_ms: 1000, end_ms: 3000, sender_username: "Jett#1",
  sender_player_id: null, message: "rotate B", channel: "team", highlight: true, position: "middle", ...o,
}) as unknown as Composition["overlays"][number];

test("the sample Short is clean", () => {
  assert.deepEqual(compositionQa(base()), []);
});

test("line estimates", () => {
  assert.equal(lineCount("short", 80, 840), 1);
  assert.ok(lineCount("this caption line is far too long to fit on two lines at this size", 96, 840) > 2);
  assert.ok(textWidth("WWW", 50, "Anton") < textWidth("WWW", 50, "Montserrat", true));
});

test("a meme over a chat card at the same time overlaps; at different times it doesn't", () => {
  const c = base();
  c.overlays = [meme({ y: 0.45 }), chat()];
  const w = compositionQa(c);
  assert.deepEqual(w.map((x) => x.kind), ["overlap"]);
  assert.equal(w[0]!.atMs, 1000);
  assert.match(w[0]!.message, /chat card .* overlap/);
  c.overlays = [meme({ y: 0.45, end_ms: 900 }), chat()];
  assert.deepEqual(kinds(c), []);
});

test("overlap times follow the edit (output time, after a cold open)", () => {
  const c = base();
  c.overlays = [meme({ y: 0.45 }), chat()];
  c.hooks.cold_open = { from_ms: 3000, to_ms: 3500, speed: 1, label: null } as Composition["hooks"]["cold_open"];
  const w = compositionQa(c);
  assert.equal(w[0]!.kind, "overlap");
  assert.ok(w[0]!.atMs > 1000, `mapped after the teaser: ${w[0]!.atMs}`);
});

test("text under YouTube's UI and memes off screen", () => {
  const c = base();
  c.captions.style_overrides.y_offset_px = 120; // lower-third captions pushed into the title area
  assert.ok(kinds(c).includes("safe_zone"));
  const d = base();
  d.overlays = [chat({ position: "bottom", message: "a long message that wraps onto a few lines so the card grows down into the bottom area of the screen" }),
    chat({ id: "k2", position: "bottom", message: "and another one", start_ms: 1500 })];
  assert.ok(kinds(d).includes("safe_zone"));
  const e = base();
  e.overlays = [meme({ x: 0.95, scale: 0.8 })];
  assert.ok(kinds(e).includes("offscreen"));
});

test("captions that wrap onto 3+ lines", () => {
  const c = base();
  c.captions.segments[1]!.text = "okay so this one is a very long caption that nobody can read in time";
  const w = compositionQa(c);
  assert.ok(w.some((x) => x.kind === "caption_long" && x.atMs === 2000));
});

test("a long title runs into the logo; a short one doesn't", () => {
  const c = base();
  c.branding.handle = "@valclips";
  c.branding.position = "top_left";
  c.title_bar.text = "gekko miss";
  assert.deepEqual(kinds(c), []);
  c.title_bar.text = "the worst gekko flash you will ever see in ranked";
  assert.ok(kinds(c).includes("overlap"));
});

test("dual POV: the teammate's recording doesn't cover the whole clip", () => {
  const c = base();
  c.layout.type = "dual_pov";
  c.clip = { source_id: "src", in_ms: 1000, out_ms: 5000 };
  // their recording starts 1.5 s after ours (offset -1500) and is only 3 s long
  const w = compositionQa(c, { second: { offsetMs: -1500, durationMs: 3000 } });
  assert.deepEqual(w.map((x) => x.kind), ["pov_gap", "pov_gap"]);
  assert.match(w[0]!.message, /starts 0:00.5 into the clip/);
  assert.match(w[1]!.message, /ends 0:00.5 before the clip/);
  assert.deepEqual(kinds(c, { second: { offsetMs: 0, durationMs: 60_000 } }), []);
  // a file 16 ms shorter than the clip: not worth a warning
  assert.deepEqual(kinds(c, { second: { offsetMs: 0, durationMs: 4984 } }), []);
});

test("POV tags are checked like other text", () => {
  const c = base();
  c.layout.type = "dual_pov";
  c.layout.dual.labels = { enabled: true, main_player_id: null, second_player_id: null, main_text: "Me", second_text: "Pavithran" };
  assert.deepEqual(kinds(c), []);
  c.title_bar.text = "a very very long title that fills the whole bar width";
  c.layout.dual.arrangement = "pip"; // the full POV's tag sits at the top left, under the title
  assert.ok(kinds(c, { secondDims: { w: 1280, h: 720 } }).includes("overlap"));
});

test("G3: a callout is a text box in QA (overlapping a chat card at the same moment)", async () => {
  const { compositionQa } = await import("./qa.ts");
  const c = structuredClone(SAMPLE);
  c.overlays = [
    { id: "co", type: "callout", text: "CLUTCH", start_ms: 500, end_ms: 2000, evidence_ids: [] },
    { id: "big", type: "meme", asset_id: null, path: "m.png", start_ms: 500, end_ms: 2000, x: 0.5, y: 0.3, scale: 1, rotation_deg: 0, enter: "none", motion: "none", muted: true },
  ] as typeof c.overlays;
  const w = compositionQa(c, {});
  assert.ok(w.some((x) => x.kind === "overlap" && x.ids.includes("co")), JSON.stringify(w.map((x) => x.message)));
});
