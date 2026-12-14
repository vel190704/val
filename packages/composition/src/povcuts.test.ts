// node --experimental-strip-types --test src/povcuts.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { povCutSegments, splitPieceByPov } from "./pov.ts";
const msToFrame = (ms: number, fps: number) => Math.round((ms / 1000) * fps); // = props.ts::msToFrame
import { buildEditList, replayKey } from "./timeline.ts";

const golden = JSON.parse(readFileSync(new URL("./povcuts.cases.json", import.meta.url), "utf8"));
const cases = golden.segments;
const HOOKS = {
  cold_open: { from_ms: 5000, to_ms: 6000, label: null, speed: 1 },
  freeze_frames: [{ id: "f", at_ms: 3500, hold_ms: 500, label: null }],
  replays: [{ id: "r", from_ms: 2000, to_ms: 5000, speed: 0.5, label: null }],
  speed_ramps: [{ id: "s", from_ms: 6000, to_ms: 8000, speed: 2 }], loop_ending: { enabled: false, crossfade_ms: 400 }, flash_ms: 0,
};

for (const c of cases) {
  const segs = povCutSegments({ layoutType: c.layout, clipSourceId: "me", clipDurationMs: c.clip_ms, cuts: c.cuts });
  test(`povCutSegments matches Python: ${c.name}`, () => {
    assert.deepEqual(segs, c.expect);
    assert.deepEqual(segs.map((s) => [msToFrame(s.start_ms, c.fps), msToFrame(s.end_ms, c.fps)]), c.frames);
  });
  test(`each output frame shows the POV the render's base video has there: ${c.name}`, () => {
    // the render joins the base video at the cut frames (clip time); the preview must show
    // the same POV on every output frame, through any edit list
    const srcAt = (clipFrame: number) => {
      const i = c.frames.findIndex(([a, b]: [number, number]) => a <= clipFrame && clipFrame < b);
      return segs[i === -1 ? segs.length - 1 : i]!.source_id;
    };
    for (const hooks of [{ ...HOOKS, cold_open: null, freeze_frames: [], replays: [], speed_ramps: [] }, HOOKS]) {
      const el = buildEditList(hooks as never, c.clip_ms);
      for (const p of el.pieces) {
        const parts = splitPieceByPov(p, segs, c.fps);
        const len = msToFrame(p.out_end_ms, c.fps) - msToFrame(p.out_start_ms, c.fps);
        assert.equal(parts[0]!.fromFrame, 0);
        assert.equal(parts.at(-1)!.toFrame, len);
        const startF = msToFrame(p.src_start_ms, c.fps);
        for (const part of parts) {
          for (let k = part.fromFrame; k < part.toFrame; k++) {
            const clipF = p.speed === 0 ? startF : Math.floor(startF + k * p.speed + 1e-9);
            assert.equal(part.source_id, srcAt(clipF), `${p.kind} frame ${k} (clip frame ${clipF})`);
          }
        }
      }
    }
  });
}

// ---------- QA per POV piece (F4b) ----------
import { compositionQa } from "./qa.ts";
import { povCutProblems } from "./pov.ts";
import { SAMPLE } from "./sample.ts";
import type { Composition } from "./types.generated";

const withCuts = (cuts: { at_ms: number; source_id: string }[], o: Partial<Composition["layout"]> = {}): Composition => {
  const c = structuredClone(SAMPLE) as Composition;
  c.clip = { ...c.clip, in_ms: 0, out_ms: 8000 };
  c.sources = [...c.sources, { ...c.sources[0]!, id: "mate", role: "teammate_pov", media_id: null, path: "mate.mp4", sync_offset_ms: 0 }];
  c.layout = { ...c.layout, ...o, pov_cuts: cuts.map((x, i) => ({ id: `c${i}`, ...x })) };
  c.captions = { ...c.captions, segments: [] };
  return c;
};
const MATE = { w: 1920, h: 1080, offsetMs: 0, durationMs: 20000, sync: "sure" };
const bigMeme = { type: "meme", id: "m1", start_ms: 4000, end_ms: 6000, asset_id: "x", path: null, x: 0.5, y: 0.93, scale: 0.9,
  rotation_deg: 0, enter: "pop", exit: "fade", muted: true } as unknown as Composition["overlays"][number];

test("HUD zones are checked per POV piece, with that recording's size", () => {
  const c = withCuts([{ at_ms: 3000, source_id: "mate" }]);
  c.overlays = [bigMeme];
  const main43 = { w: 1440, h: 1080 }; // no known HUD at 4:3
  const w = compositionQa(c, { mainSrc: main43, others: { mate: MATE } }).filter((x) => x.kind === "hud");
  assert.equal(w.length, 1);
  assert.match(w[0]!.message, /on the teammate POV/);
  // the same meme before the cut, on your POV: nothing
  c.overlays = [{ ...bigMeme, start_ms: 500, end_ms: 2500 } as typeof bigMeme];
  assert.deepEqual(compositionQa(c, { mainSrc: main43, others: { mate: MATE } }).filter((x) => x.kind === "hud"), []);
});

test("invalid, ignored, uncovered and unverified cuts are warned about", () => {
  const k = (c: Composition, inp = {}) => compositionQa(c, inp).filter((x) => x.kind.startsWith("pov")).map((x) => `${x.kind}: ${x.message}`);
  assert.match(k(withCuts([{ at_ms: 1000, source_id: "mate" }]), { others: { mate: MATE } }).join("|"), /pov_cut: .*at least 2.5 s/);
  assert.match(k(withCuts([{ at_ms: 3000, source_id: "mate" }], { type: "dual_pov" }), {}).join("|"), /ignored: the dual layout/);
  // the teammate starts 1 s after the cut (black) and ends 0.5 s before the clip does (held)
  const late = { ...MATE, offsetMs: -4000, durationMs: 3500 };
  const msgs = k(withCuts([{ at_ms: 3000, source_id: "mate" }]), { others: { mate: late } });
  assert.ok(msgs.some((m) => /pov_gap: cut to the teammate POV at 3.0 s: its recording starts 1.0 s later/.test(m)), msgs.join("\n"));
  assert.ok(msgs.some((m) => /pov_gap: the teammate POV ends 0.5 s before/.test(m)), msgs.join("\n"));
  assert.match(k(withCuts([{ at_ms: 3000, source_id: "mate" }]), { others: { mate: { ...MATE, sync: "manual" } } }).join("|"), /pov_sync: .*not verified/);
  assert.match(k(withCuts([{ at_ms: 3000, source_id: "mate" }]), {}).join("|"), /pov_cut: the teammate POV has no video/);
  assert.deepEqual(k(withCuts([{ at_ms: 3000, source_id: "mate" }]), { others: { mate: MATE } }), []);
  assert.deepEqual(k(withCuts([])), []);
});

test("povCutProblems agrees with the schema on which cut lists are valid", () => {
  assert.ok(golden.validity.length >= 10);
  for (const v of golden.validity) {
    assert.equal(povCutProblems(v.cuts, "me", ["me", "mate", "mate2"], v.clip_ms).length === 0, v.ok, JSON.stringify(v));
  }
});

test("G2: a replay from the teammate's angle is checked like a cut to it", () => {
  const k = (c: Composition, inp = {}) => compositionQa(c, inp).filter((x) => x.ids.includes("replay")).map((x) => `${x.kind}: ${x.message}`);
  const c = withCuts([]);
  c.hooks = { ...c.hooks, replays: [{ id: "r", from_ms: 4000, to_ms: 6000, speed: 0.5, label: "REPLAY", source_id: "mate" }] };
  assert.deepEqual(k(c, { others: { mate: MATE } }), []);
  assert.match(k(c, {}).join("|"), /pov_cut: replay from the teammate POV .*no video/);
  assert.match(k(c, { others: { mate: { ...MATE, sync: "unsure" } } }).join("|"), /pov_sync: replay from the teammate POV: sync not verified/);
  assert.match(k(c, { others: { mate: { ...MATE, offsetMs: -5000 } } }).join("|"), /pov_gap: .*starts 1.0 s into the replay/);
  // the edit list carries the replay's source and its base-video key
  const el = buildEditList(c.hooks, 8000);
  const p = el.pieces.find((x) => x.kind === "replay")!;
  assert.deepEqual([p.source_id, replayKey(p)], ["mate", "mate@4000-6000"]);
});
