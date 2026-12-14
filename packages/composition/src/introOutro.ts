// Intro / outro templates (phase D): where they sit and when. Pure: the IntroOutro overlay draws
// them and the pre-render QA checks them like other text. Both are drawn over the gameplay (no
// time added before the action).
import type { Composition } from "./types.generated";

export const CARD = { x: 60, y: 300, w: 620, h: 84, gap: 14, max: 5, stagger_ms: 120 } as const;
// inside the caption-safe width (clear of YouTube's buttons); y is preferred, `slamY` moves it off
// the crosshairs (stacked dual POV has one at y≈530) and the "wait for it…" band (centre y≈770)
export const SLAM = { x: 60, y: 440, w: 840, font: 104, minY: 250, maxBottom: 1500 } as const;
export const HOOK_LABEL_BAND = { x: 0, y: 690, w: 1080, h: 160 } as const;

export interface Rect { x: number; y: number; w: number; h: number }
const hits = (a: Rect, b: Rect) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/** Top of a slam of height `h`: the nearest to SLAM.y that clears `avoid` (crosshairs) and the hook label. */
export function slamY(h: number, avoid: Rect[] = []): number {
  const all = [...avoid, HOOK_LABEL_BAND];
  for (let d = 0; d <= SLAM.maxBottom; d += 10) {
    for (const y of [SLAM.y + d, SLAM.y - d]) {
      if (y < SLAM.minY || y + h > SLAM.maxBottom) continue;
      if (!all.some((z) => hits({ x: SLAM.x, y, w: SLAM.w, h }, z))) return y;
    }
  }
  return SLAM.y;
}

export const slamLines = (text: string) => (text.length * SLAM.font * 0.46 > SLAM.w ? 2 : 1); // Anton is narrow
export const FOLLOW = { y: 1150, w: 760, h: 250 } as const;

export interface IntroBox { id: string; label: string; start: number; end: number; box: { x: number; y: number; w: number; h: number } }

/** Text a title slam shows (intro text, else the title bar). */
export const slamText = (c: Composition) => (c.intro?.text || c.title_bar.text || "").trim();

/** G3: a callout's box (same slam geometry, clear of the crosshairs and the hook label). */
export function calloutBox(text: string, avoid: Rect[] = []): Rect {
  const h = slamLines(text) * SLAM.font * 1.05;
  return { x: SLAM.x, y: slamY(h, avoid), w: SLAM.w, h };
}

/** Boxes on the 1080x1920 canvas, in output time (durationMs = the Short's length). `avoid` = crosshair boxes. */
export function introOutroBoxes(c: Composition, durationMs: number, avoid: Rect[] = []): IntroBox[] {
  const out: IntroBox[] = [];
  const it = c.intro;
  if (it && it.style === "player_cards" && c.roster.players.length) {
    const n = Math.min(CARD.max, c.roster.players.length);
    out.push({ id: "intro", label: "intro player cards", start: 0, end: it.duration_ms,
      box: { x: CARD.x, y: CARD.y, w: CARD.w, h: n * CARD.h + (n - 1) * CARD.gap } });
  } else if (it && it.style === "title_slam" && slamText(c)) {
    const h = slamLines(slamText(c)) * SLAM.font * 1.05;
    out.push({ id: "intro", label: "intro title", start: 0, end: it.duration_ms,
      box: { x: SLAM.x, y: slamY(h, avoid), w: SLAM.w, h } });
  }
  const o = c.outro;
  if (o && o.style === "follow_card") {
    out.push({ id: "outro", label: "outro card", start: Math.max(0, durationMs - o.duration_ms), end: durationMs,
      box: { x: (1080 - FOLLOW.w) / 2, y: FOLLOW.y, w: FOLLOW.w, h: FOLLOW.h } });
  }
  return out;
}
