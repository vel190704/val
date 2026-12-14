// node --experimental-strip-types --test src/timeline.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { buildEditList, mapTime, switchTimes } from "./timeline.ts";
import { transitionSfx } from "./transitions.ts";

const cases = JSON.parse(readFileSync(new URL("./timeline.cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`edit list matches Python: ${c.name}`, () => {
    const el = buildEditList(c.hooks, c.clip_ms);
    assert.deepEqual(el, c.expect);
    for (const [t, side, want] of c.map) assert.equal(mapTime(el, t, side), want, `map(${t}, ${side})`);
    assert.deepEqual(switchTimes(el), c.switches);
    assert.deepEqual(transitionSfx(switchTimes(el), 261), c.whoosh_261);
  });
}

test("unmapTime inverts mapTime on main pieces", async () => {
  const { unmapTime } = await import("./timeline.ts");
  for (const c of cases) {
    const el = buildEditList(c.hooks, c.clip_ms);
    for (const p of el.pieces.filter((x: { kind: string }) => x.kind === "main")) {
      const mid = Math.round((p.src_start_ms + p.src_end_ms) / 2);
      assert.ok(Math.abs(unmapTime(el, mapTime(el, mid)) - mid) <= 2, `${c.name} @${mid}`);
    }
  }
});
