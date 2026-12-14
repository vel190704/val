// node --test src/hud.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { covers, freeSpot, hudZones, toClean } from "./hud.ts";
import { cleanupGeom } from "./layout.ts";
import { boxesDuring, compositionQa } from "./qa.ts";
import { SAMPLE } from "./sample.ts";
import type { Composition } from "./types.generated";

const base = (): Composition => structuredClone(SAMPLE);
const FHD = { w: 1920, h: 1080 };
const names = (c: Composition, main = FHD, second: typeof FHD | null = null) => hudZones(c.layout, main, second).map((z) => z.name);
const meme = (o: Record<string, unknown> = {}) => ({
  type: "meme", id: "m1", start_ms: 500, end_ms: 2500, asset_id: "lib_meme", path: null,
  x: 0.5, y: 0.5, scale: 0.4, rotation_deg: 0, enter: "pop", motion: "none", muted: true, ...o,
}) as unknown as Composition["overlays"][number];

test("centre crop shows the top bar, crosshair and bottom HUD, not the minimap or killfeed", () => {
  assert.deepEqual(names(base()), ["the score / round timer", "the crosshair", "the health / abilities / ammo"]);
  const x = hudZones(base().layout, FHD).find((z) => z.name === "the crosshair")!.box;
  assert.ok(Math.abs(x.x + x.w / 2 - 540) < 4 && Math.abs(x.y + x.h / 2 - 960) < 4, JSON.stringify(x));
});

test("blurred fill shows the whole frame, minimap and killfeed included", () => {
  const c = base();
  c.layout.type = "blurred_fill";
  assert.deepEqual(names(c).sort(), ["the crosshair", "the health / abilities / ammo", "the killfeed", "the minimap", "the score / round timer"]);
});

test("a cut band moves what's below it up; a trimmed edge drops what was there", () => {
  const g = cleanupGeom(1920, 1080, { trim: { left: 0, top: 0, right: 0, bottom: 0 }, cut_band: { y0: 0.75, y1: 0.85 } });
  const bottom = toClean({ x: 480, y: 940, w: 960, h: 140 }, g)!;
  assert.equal(bottom.y, 940 - 108);
  assert.equal(toClean({ x: 0, y: 820, w: 100, h: 80 }, g), null); // inside the band
  const t = cleanupGeom(1920, 1080, { trim: { left: 0.25, top: 0, right: 0, bottom: 0 }, cut_band: null });
  assert.equal(toClean({ x: 20, y: 20, w: 400, h: 380 }, t), null); // minimap trimmed away
});

test("two POVs: each POV's HUD is named; the PiP inset itself is a zone", () => {
  const c = base();
  c.layout.type = "dual_pov";
  c.layout.dual.second_source_id = "s2";
  const n = names(c, FHD, FHD);
  assert.ok(n.includes("your crosshair") && n.includes("the teammate's crosshair"), n.join());
  c.layout.dual.arrangement = "pip";
  assert.ok(names(c, FHD, FHD).includes("the teammate's picture"));
});

test("other footage (not 16:9) has no known HUD", () => {
  assert.deepEqual(names(base(), { w: 1080, h: 1920 }), []);
});

test("QA: a meme on the crosshair is reported; moved to the free spot it isn't", () => {
  const c = base();
  c.overlays = [meme()];
  const w = compositionQa(c, { mainSrc: FHD });
  assert.deepEqual(w.map((x) => x.kind), ["hud"]);
  assert.match(w[0]!.message, /meme .* covers the crosshair/);
  assert.deepEqual(compositionQa(c), []); // without the source size: no HUD check
  const side = 1080 * 0.4;
  const spot = freeSpot({ x: 540 - side / 2, y: 960 - side / 2, w: side, h: side }, hudZones(c.layout, FHD), boxesDuring(c, "m1"))!;
  c.overlays = [meme({ x: spot.cx / 1080, y: spot.cy / 1920 })];
  assert.deepEqual(compositionQa(c, { mainSrc: FHD }), []);
});

test("covers needs a real share of the zone", () => {
  const z = { x: 0, y: 0, w: 200, h: 200 };
  assert.equal(covers({ x: 190, y: 190, w: 100, h: 100 }, z), false);
  assert.equal(covers({ x: 100, y: 0, w: 100, h: 200 }, z), true);
});
