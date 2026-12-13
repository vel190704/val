// node --experimental-strip-types --test src/cleanup.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { cleanupGeom, isIdentityClean } from "./layout.ts";

// Written by backend/tests/test_cleanup.py (STUDIO_UPDATE_GOLDENS=1): the export's crop geometry.
const cases = JSON.parse(readFileSync(new URL("./cleanup.cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`cleanup geometry matches Python: ${c.src.join("x")} ${JSON.stringify(c.cleanup)}`, () => {
    const g = cleanupGeom(c.src[0], c.src[1], c.cleanup);
    assert.deepEqual({ x: g.x, w: g.w, parts: g.parts, h: g.h }, { x: c.x, w: c.w, parts: c.parts, h: c.h });
  });
}

test("no cleanup is the identity", () => {
  assert.ok(isIdentityClean(848, 478, cleanupGeom(848, 478, null)));
  assert.ok(!isIdentityClean(848, 478, cleanupGeom(848, 478, cases[1].cleanup)));
});

test("an impossible cleanup falls back to the whole frame instead of breaking the preview", () => {
  const g = cleanupGeom(101, 100, { trim: { left: 0.4, top: 0, right: 0.4, bottom: 0 }, cut_band: null });
  assert.ok(isIdentityClean(101, 100, g));
});
