// node --test src/transitions.test.ts
import assert from "node:assert/strict";
import { test } from "node:test";
import { HOOK_LABEL_BAND, introOutroBoxes, SLAM, slamY } from "./introOutro.ts";
import { compositionQa } from "./qa.ts";
import { SAMPLE } from "./sample.ts";
import { buildEditList, switchTimes } from "./timeline.ts";
import { transitionAt } from "./transitions.ts";
import type { Composition } from "./types.generated";

const base = (): Composition => structuredClone(SAMPLE);

test("switches: teaser→main and around a replay; speed ramps are not switches", () => {
  const c = base();
  c.hooks.cold_open = { from_ms: 6000, to_ms: 8000, speed: 1, label: null };
  c.hooks.replays = [{ id: "r", from_ms: 2000, to_ms: 4000, speed: 0.5, label: null }];
  c.hooks.speed_ramps = [{ id: "s", from_ms: 500, to_ms: 1000, speed: 0.5 }];
  const el = buildEditList(c.hooks, 10000);
  // teaser 0-2000 | main 2000-… (ramp inside) | replay after clip 4 s | main
  const sw = switchTimes(el);
  assert.equal(sw.length, 3);
  assert.equal(sw[0], 2000);
  const rep = el.pieces.find((p) => p.kind === "replay")!;
  assert.deepEqual(sw.slice(1), [rep.out_start_ms, rep.out_end_ms]);
});

test("each style peaks at the switch and is gone a duration away", () => {
  const sw = [5000];
  const tr = (style: "cut" | "flash" | "dip" | "zoom" | "whip") => ({ style, duration_ms: 300 });
  assert.deepEqual(transitionAt(5000, sw, tr("cut")), { scale: 1, dx: 0, blur: 0, white: 0, black: 0 });
  assert.ok(transitionAt(5000, sw, tr("flash")).white > 0.85 && transitionAt(4990, sw, tr("flash")).white === 0);
  assert.equal(transitionAt(5000, sw, tr("dip")).black, 1);
  assert.equal(transitionAt(5150, sw, tr("dip")).black, 0);
  assert.ok(transitionAt(5000, sw, tr("zoom")).scale > 1.17);
  assert.ok(transitionAt(4930, sw, tr("whip")).dx < 0 && transitionAt(5070, sw, tr("whip")).dx > 0);
  assert.equal(transitionAt(5400, sw, tr("whip")).dx, 0);
  for (const t of [4880, 4950, 5000, 5050, 5120]) { // the shifted, zoomed picture still covers the frame
    const fx = transitionAt(t, sw, tr("whip"));
    assert.ok((1080 * fx.scale - 1080) / 2 >= Math.abs(fx.dx) - 0.01, `t=${t}`);
  }
});

test("intro / outro boxes and their QA", () => {
  const c = base();
  c.intro = { style: "title_slam", duration_ms: 1500, text: "no way" };
  c.outro = { style: "follow_card", duration_ms: 2000, text: "Follow for more" };
  const b = introOutroBoxes(c, 10000);
  assert.deepEqual(b.map((x) => [x.id, x.start, x.end]), [["intro", 0, 1500], ["outro", 8000, 10000]]);
  c.overlays = [{ type: "chat_card", id: "k", start_ms: 8500, end_ms: 9500, sender_username: "Jett", sender_player_id: null,
    message: "gg", channel: "team", highlight: true, position: "bottom" }] as Composition["overlays"];
  const w = compositionQa(c);
  assert.ok(w.some((x) => x.kind === "overlap" && /outro card/.test(x.message)), JSON.stringify(w));
  c.intro = { style: "player_cards", duration_ms: 1500, text: null };
  assert.equal(introOutroBoxes(c, 10000).filter((x) => x.id === "intro").length, c.roster.players.length ? 1 : 0);
});

test("title slam keeps off crosshairs and the hook label", () => {
  assert.equal(slamY(110), SLAM.y); // single POV: crosshair near the middle, preferred spot is free
  const stackedAim = { x: 483, y: 485, w: 113, h: 85 }; // teammate's crosshair (stacked dual POV)
  const y = slamY(110, [stackedAim]);
  const box = { x: SLAM.x, y, w: SLAM.w, h: 110 };
  assert.ok(y + 110 <= stackedAim.y || y >= stackedAim.y + stackedAim.h);
  assert.ok(y + 110 <= HOOK_LABEL_BAND.y || y >= HOOK_LABEL_BAND.y + HOOK_LABEL_BAND.h, JSON.stringify(box));
  assert.ok(y >= SLAM.minY && y + 110 <= SLAM.maxBottom);
});
