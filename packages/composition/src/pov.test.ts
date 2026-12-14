// node --experimental-strip-types --test src/pov.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { povSegments, povWindow } from "./pov.ts";
import { buildEditList } from "./timeline.ts";

const cases = JSON.parse(readFileSync(new URL("./pov.cases.json", import.meta.url), "utf8"));
const HOOKS = {
  cold_open: { from_ms: 2000, to_ms: 3000, label: null, speed: 1 },
  freeze_frames: [{ id: "f", at_ms: 200, hold_ms: 500, label: null }],
  replays: [{ id: "r", from_ms: 100, to_ms: 900, speed: 0.5, label: null }],
  speed_ramps: [], loop_ending: { enabled: false, crossfade_ms: 400 }, flash_ms: 0,
};

for (const c of cases) {
  test(`povWindow matches Python: ${c.name}`, () => {
    assert.deepEqual(povWindow(c.in_ms, c.out_ms, c.offset_ms, c.duration_ms), c.expect);
  });
  test(`povSegments agree with the window: ${c.name}`, () => {
    const len = c.out_ms - c.in_ms;
    const w = c.expect;
    for (const hooks of [{ ...HOOKS, cold_open: null, freeze_frames: [], replays: [] }, HOOKS]) {
      const el = buildEditList(hooks as never, len);
      for (const p of el.pieces) {
        const segs = povSegments(p, c.in_ms, c.offset_ms, c.duration_ms);
        // the piece is covered exactly, in order
        assert.equal(segs[0]!.fromMs, 0);
        assert.equal(segs.at(-1)!.toMs, p.out_end_ms - p.out_start_ms);
        for (let i = 1; i < segs.length; i++) assert.equal(segs[i]!.fromMs, segs[i - 1]!.toMs);
        for (const s of segs) {
          const t = p.speed === 0 ? p.src_start_ms : p.src_start_ms + s.fromMs * p.speed; // clip time
          if (s.kind === "black") assert.ok(t < w.lead_ms + 1, `black at clip ${t}`);
          if (s.kind === "video") {
            assert.ok(s.fileMs >= w.lo - 1 && s.fileMs < c.duration_ms, `file ${s.fileMs}`);
            assert.ok(Math.abs(s.fileMs - (c.in_ms + c.offset_ms + t)) <= 1);
          }
          if (s.kind === "last") assert.equal(s.fileMs, c.duration_ms - 1);
        }
      }
    }
  });
}

test("the first project: 333 ms of black, then the recording from its start", () => {
  const p = { kind: "main" as const, src_start_ms: 0, src_end_ms: 14549, speed: 1, out_start_ms: 0, out_end_ms: 14549, label: null };
  assert.deepEqual(povSegments(p, 0, -333, 14528), [
    { kind: "black", fromMs: 0, toMs: 333, fileMs: 0 },
    { kind: "video", fromMs: 333, toMs: 14549, fileMs: 0 },
  ]);
  // a recording that ends 3.5 s before the clip end: its last frame is held
  const q = { ...p, src_end_ms: 8000, out_end_ms: 8000 };
  assert.deepEqual(povSegments(q, 1000, 500, 6000).map((s) => [s.kind, s.fromMs, s.toMs]), [["video", 0, 4500], ["last", 4500, 8000]]);
});
