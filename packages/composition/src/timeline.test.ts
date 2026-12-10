// node --experimental-strip-types --test src/timeline.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { buildEditList, mapTime } from "./timeline.ts";

const cases = JSON.parse(readFileSync(new URL("./timeline.cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`edit list matches Python: ${c.name}`, () => {
    const el = buildEditList(c.hooks, c.clip_ms);
    assert.deepEqual(el, c.expect);
    for (const [t, side, want] of c.map) assert.equal(mapTime(el, t, side), want, `map(${t}, ${side})`);
  });
}
