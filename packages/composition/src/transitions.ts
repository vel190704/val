// Transitions at the edit's switches (phase D). Pure: what the frame at output time `t` looks
// like near a switch. TransitionWrap applies scale/dx/blur to the gameplay; the overlay draws the
// white/black.
import type { Transition } from "./types.generated";

export interface TransitionFx { scale: number; dx: number; blur: number; white: number; black: number }
const WHIP_PX = 240;
const NONE: TransitionFx = { scale: 1, dx: 0, blur: 0, white: 0, black: 0 };

export function transitionAt(t: number, switches: number[], tr: Pick<Transition, "style" | "duration_ms">): TransitionFx {
  if (tr.style === "cut" || !switches.length) return NONE;
  const d = tr.duration_ms, half = d / 2;
  // the nearest switch (they are at least a piece apart, usually seconds)
  const s = switches.reduce((a, b) => (Math.abs(b - t) < Math.abs(a - t) ? b : a));
  if (tr.style === "flash") {
    return t >= s && t < s + d ? { ...NONE, white: 0.9 * (1 - (t - s) / d) } : NONE;
  }
  const u = (t - s) / half; // -1 .. 1 around the switch
  if (Math.abs(u) >= 1) return NONE;
  const k = 1 - Math.abs(u);
  if (tr.style === "dip") return { ...NONE, black: k };
  if (tr.style === "zoom") return { ...NONE, scale: 1 + 0.18 * k, blur: 6 * k };
  // whip: the old shot flies out to the left, the new one comes in from the right; zoomed just
  // enough that the shifted picture still covers the frame (no black edge)
  const dx = u < 0 ? -WHIP_PX * (1 + u) ** 2 : WHIP_PX * (1 - u) ** 2;
  return { ...NONE, dx, scale: 1 + (2 * Math.abs(dx)) / 1080 + 0.03 * k, blur: 22 * k };
}

/** A transition whoosh plays at most this long, in the preview and the render (pipeline.py). */
export const WHOOSH_MAX_MS = 1500;

/** [output start, length] of the whoosh at each switch, centred on the transition.
 * Mirrors timeline.py::transition_sfx (floor of half the duration); pinned by timeline.cases.json. */
export const transitionSfx = (switches: number[], durationMs: number): [number, number][] =>
  switches.map((t) => [Math.max(0, t - Math.floor(durationMs / 2)), WHOOSH_MAX_MS]);
