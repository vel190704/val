// Music beats on the Short's timeline (C). The library analyses each music file once (bpm + the
// first beat, studio/beats.py); here that grid is placed on the output timeline. One steady
// tempo is assumed, and a looping track restarts its grid at the loop point (not modelled).
import type { BeatGrid } from "./props.ts";
import { mapTime, type EditList } from "./timeline.ts";
import type { Composition, Music, ZoomPunch } from "./types.generated";

export interface MusicBeats { bpm: number | null; beat_offset_ms: number | null }

/** Beats in output time: beat k plays at phaseMs + k * periodMs. null without a tempo. */
export function beatGridOut(m: Music | null | undefined, a: MusicBeats | null | undefined, el: EditList): BeatGrid | null {
  if (!m || !a?.bpm || a.bpm <= 0) return null;
  const periodMs = 60000 / a.bpm;
  const startOut = mapTime(el, m.start_ms);
  const phase = startOut + (a.beat_offset_ms ?? 0) - m.source_offset_ms;
  return { periodMs, phaseMs: ((phase % periodMs) + periodMs) % periodMs };
}

export function nearestBeat(g: BeatGrid, t: number): number {
  return g.phaseMs + Math.round((t - g.phaseMs) / g.periodMs) * g.periodMs;
}

/** The music's source_offset_ms changed as little as possible so a beat hits output time `t`. */
export function snapMusicOffset(m: Music, a: MusicBeats, el: EditList, t: number): number {
  const g = beatGridOut(m, a, el);
  if (!g) return m.source_offset_ms;
  // shifting the offset by +d moves every beat d earlier on the output timeline
  let off = m.source_offset_ms + (nearestBeat(g, t) - t);
  if (off < 0) off += g.periodMs;
  return Math.round(off);
}

/** Zoom punches moved onto the nearest beat (within maxMs, main pass only); others unchanged. */
export function snapZoomPunches(c: Composition, el: EditList, g: BeatGrid, maxMs = 250): Composition["overlays"] {
  const main = el.pieces.filter((p) => p.kind === "main" && p.speed > 0);
  return c.overlays.map((o) => {
    if (o.type !== "zoom_punch") return o;
    const out = mapTime(el, o.start_ms);
    const b = nearestBeat(g, out);
    const p = main.find((x) => b >= x.out_start_ms && b < x.out_end_ms);
    if (!p || Math.abs(b - out) > maxMs) return o;
    const start = Math.round(p.src_start_ms + (b - p.out_start_ms) * p.speed);
    const len = o.end_ms - o.start_ms;
    return { ...o, start_ms: start, end_ms: start + len } as ZoomPunch;
  });
}
