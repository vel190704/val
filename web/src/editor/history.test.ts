// node --test src/editor/history.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { empty, LIMIT, record, redo, undo } from "./history.ts";

test("edits in quick succession are one undo step; a pause starts a new one", () => {
  let h = empty<number>();
  h = record(h, 0, 1000); // 0 -> 1
  h = record(h, 1, 1300); // 1 -> 2 (same drag)
  h = record(h, 2, 1500); // 2 -> 3
  h = record(h, 3, 5000); // 3 -> 4 (new step)
  assert.deepEqual(h.past, [0, 3]);
  const u1 = undo(h, 4)!;
  assert.equal(u1.state, 3);
  const u2 = undo(u1.h, 3)!;
  assert.equal(u2.state, 0);
  assert.equal(undo(u2.h, 0), null);
  const r1 = redo(u2.h, 0)!;
  assert.equal(r1.state, 3);
  assert.equal(redo(r1.h, 3)!.state, 4);
});

test("a new edit after undo drops the redo branch; unmerged edits are separate steps", () => {
  let h = record(empty<string>(), "a", 1000);
  const u = undo(h, "b")!;
  h = record(u.h, "a", 1100, false);
  assert.deepEqual(h.future, []);
  h = record(h, "c", 1150, false);
  assert.deepEqual(h.past, ["a", "c"]);
});

test("an undo right after an edit doesn't merge the next edit into the undone step", () => {
  let h = record(empty<number>(), 0, 1000);
  h = undo(h, 1)!.h;
  h = record(h, 0, 1100);
  assert.deepEqual(h.past, [0]);
});

test("history is capped", () => {
  let h = empty<number>();
  for (let i = 0; i < LIMIT + 20; i++) h = record(h, i, 0, false);
  assert.equal(h.past.length, LIMIT);
  assert.equal(h.past[0], 20);
});
