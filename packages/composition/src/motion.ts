// Meme motion while shown (C). Pure: t = ms since the meme appeared; startMs = its output start.
import type { BeatGrid } from "./props.ts";

export interface Motion { dx: number; dy: number; scale: number; rot: number }
const NONE: Motion = { dx: 0, dy: 0, scale: 1, rot: 0 };

/** ms since the last beat at output time `at` (120 BPM from the meme's start without a grid). */
export function sinceBeat(at: number, startMs: number, beats: BeatGrid | null): number {
  const period = beats?.periodMs ?? 500;
  const phase = beats ? beats.phaseMs : startMs;
  return (((at - phase) % period) + period) % period;
}

export function memeMotion(kind: string | undefined, t: number, startMs: number, beats: BeatGrid | null): Motion {
  if (kind === "bob") {
    return { ...NONE, dy: Math.sin((t / 1000) * 2 * Math.PI * 0.8) * 16, rot: Math.sin((t / 1000) * 2 * Math.PI * 0.4) * 2 };
  }
  if (kind === "shake") {
    // an impact: strong for the first ~0.5 s, then a light tremble
    const k = 0.25 + 0.75 * Math.exp(-t / 250);
    const s = t / 1000;
    return {
      dx: (Math.sin(s * 71) + Math.sin(s * 113)) * 7 * k,
      dy: (Math.sin(s * 89) + Math.sin(s * 131)) * 6 * k,
      scale: 1,
      rot: Math.sin(s * 97) * 4 * k,
    };
  }
  if (kind === "pulse") {
    const d = sinceBeat(startMs + t, startMs, beats);
    return { ...NONE, scale: 1 + 0.08 * Math.exp(-d / 120) };
  }
  return NONE;
}
