// node --test src/autofix.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { applyFixes, suggestFixes } from "./autofix.ts";
import { compositionQa, type QaInput } from "./qa.ts";
import { SAMPLE } from "./sample.ts";
import type { Composition } from "./types.generated";

const base = (): Composition => structuredClone(SAMPLE);
const FHD = { w: 1920, h: 1080 };
const HUD: QaInput = { mainSrc: FHD };
const meme = (o: Record<string, unknown> = {}) => ({
  type: "meme", id: "m1", start_ms: 500, end_ms: 2500, asset_id: "lib_meme", path: null,
  x: 0.5, y: 0.5, scale: 0.3, rotation_deg: 0, enter: "pop", motion: "none", muted: true, ...o,
}) as unknown as Composition["overlays"][number];
const about = (c: Composition, inp: QaInput, id: (s: string) => boolean) =>
  compositionQa(c, inp).filter((w) => ["hud", "safe_zone", "offscreen", "overlap"].includes(w.kind) && w.ids?.some(id));

function dual(offsetMs: number): { c: Composition; inp: QaInput } {
  const c = base();
  c.sources.push({ ...c.sources[0]!, id: "mate", path: "mate.mkv", role: "teammate_pov", sync_offset_ms: offsetMs });
  c.layout.type = "dual_pov";
  c.layout.dual.second_source_id = "mate";
  return { c, inp: { second: { durationMs: 3000, offsetMs } } };
}

test("nothing to fix: no suggestions", () => {
  assert.deepEqual(suggestFixes(base(), HUD), []);
});

test("a meme on the crosshair gets a free spot; the suggestion is data until applied", () => {
  const c = base();
  c.captions.enabled = false;
  c.overlays.push(meme());
  assert.ok(about(c, HUD, (i) => i === "m1").length);
  const fixes = suggestFixes(c, HUD);
  assert.equal(fixes.length, 1);
  const f = fixes[0]!;
  assert.equal(f.kind, "meme_spot");
  assert.ok(f.why.includes("crosshair"), f.why);
  assert.equal((c.overlays[0] as { x: number }).x, 0.5); // suggesting changes nothing
  const { composition } = applyFixes(c, fixes);
  assert.deepEqual(about(composition, HUD, (i) => i === "m1"), []);
  assert.equal((c.overlays[0] as { x: number }).x, 0.5); // applying returns a new document
});

test("captions over the crosshair move to the cheapest clear position", () => {
  const c = base();
  c.captions.style_overrides.position = "center";
  const isCap = (i: string) => i.startsWith("cap:");
  assert.ok(about(c, HUD, isCap).length);
  const f = suggestFixes(c, HUD).find((x) => x.kind === "caption_place");
  assert.ok(f && f.kind === "caption_place");
  assert.deepEqual(f.from, { position: "center", yOffsetPx: 0 });
  const after = applyFixes(c, [f]).composition;
  assert.deepEqual(about(after, HUD, isCap), []);
  assert.equal(after.captions.style_overrides.position, f.to.position);
  assert.equal(after.captions.segments.length, c.captions.segments.length); // text untouched
});

test("teammate starting late and ending early: clip range inside the recording, items rebased", () => {
  const { c, inp } = dual(-700); // recording covers main time 700..3700 ms; clip is 0..4000
  assert.equal(compositionQa(c, inp).filter((w) => w.kind === "pov_gap").length, 2);
  const f = suggestFixes(c, inp).find((x) => x.kind === "clip_range");
  assert.ok(f && f.kind === "clip_range");
  assert.deepEqual(f.to, { inMs: 700, outMs: 3700 });
  const { composition, notes } = applyFixes(c, [f]);
  assert.deepEqual([composition.clip.in_ms, composition.clip.out_ms], [700, 3700]);
  assert.deepEqual(compositionQa(composition, inp).filter((w) => w.kind === "pov_gap"), []);
  // c2 was at clip 2000..4000 = source 2000..4000 -> new clip time 1300..3000 (clipped at the end)
  const c2 = composition.captions.segments.find((s) => s.id === "c2")!;
  assert.deepEqual([c2.start_ms, c2.end_ms], [1300, 3000]);
  assert.deepEqual(notes, f.notes);
});

test("no clip suggestion when the recordings barely overlap", () => {
  const { c, inp } = dual(-3500); // covers 3500..6500: only 500 ms of the clip
  assert.equal(suggestFixes(c, inp).filter((x) => x.kind === "clip_range").length, 0);
});

test("a positive offset that already covers the clip needs no fix", () => {
  const { c, inp } = dual(0);
  c.clip.out_ms = 3000;
  for (const s of c.captions.segments) s.end_ms = Math.min(s.end_ms, 3000);
  assert.deepEqual(suggestFixes(c, inp).filter((x) => x.kind === "clip_range"), []);
});
