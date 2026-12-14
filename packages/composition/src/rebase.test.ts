// node --experimental-strip-types --test src/rebase.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { describeNote, rebaseClip } from "./rebase.ts";

const cases = JSON.parse(readFileSync(new URL("./rebase.cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`rebase matches Python: ${c.name}`, () => {
    const got = rebaseClip(c.doc, c.in_ms, c.out_ms);
    assert.deepEqual(got.composition, c.expect);
    assert.deepEqual(got.notes, c.notes);
    for (const n of got.notes) assert.ok(describeNote(n).length > 5);
  });
}

test("the input is not changed", () => {
  const c = cases[0];
  const before = JSON.stringify(c.doc);
  rebaseClip(c.doc, c.in_ms, c.out_ms);
  assert.equal(JSON.stringify(c.doc), before);
});

test("start back and forth is exact (integer arithmetic)", () => {
  const d0 = cases[0].doc;
  let c = d0;
  for (const i of [1200, 1100, 1350, 1000]) c = rebaseClip(c, i, 11000).composition;
  // nothing before 1000 ms was clipped on the way except what 1350 cut; compare an item that never was
  const m = (x: typeof d0) => x.overlays.find((o: { id: string }) => o.id === "m1");
  assert.deepEqual(m(c), m(d0));
});
