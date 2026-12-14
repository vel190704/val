// Another recording lined up with the clip (E3): a teammate POV or a voice file, where
// file time = main time + offset. The render (pipeline.sync_source + layout_ffmpeg) reads the
// window [lo, hi], puts `lead_ms` of black before it and holds the last frame after it; the
// preview splits each edit-list piece the same way (povSegments). povWindow mirrors
// timeline.py::pov_window and is pinned by pov.cases.json.
import type { Piece } from "./timeline.ts";

export interface PovWindow { lo: number; hi: number; lead_ms: number }

export function povWindow(inMs: number, outMs: number, offsetMs: number, durationMs: number): PovWindow {
  const a = inMs + offsetMs, b = outMs + offsetMs;
  const lo = Math.max(0, a), hi = Math.min(b, durationMs);
  return { lo, hi, lead_ms: lo - a };
}

/** A stretch of one piece (output ms from the piece's start): nothing (black), the recording
 * playing from `fileMs`, or its last frame held. */
export interface PovSegment { kind: "black" | "video" | "last"; fromMs: number; toMs: number; fileMs: number }

/** How the other recording shows during piece `p` (clip times `p.src_*`, at `p.speed`).
 * `durationMs` null = unknown length (never held). */
export function povSegments(p: Piece, inMs: number, offsetMs: number, durationMs: number | null): PovSegment[] {
  const base = inMs + offsetMs; // file time at clip time 0
  const start = -base; // clip time where the recording starts
  const end = durationMs == null ? Infinity : durationMs - base; // clip time where it ends
  const outLen = p.out_end_ms - p.out_start_ms;
  const kindAt = (t: number): PovSegment["kind"] => (t < start ? "black" : t >= end ? "last" : "video");
  const fileAt = (k: PovSegment["kind"], t: number) => (k === "video" ? base + t : k === "last" ? Math.max(0, (durationMs ?? 0) - 1) : 0);
  if (p.speed === 0) {
    const k = kindAt(p.src_start_ms);
    return [{ kind: k, fromMs: 0, toMs: outLen, fileMs: fileAt(k, p.src_start_ms) }];
  }
  const cuts = [p.src_start_ms, ...[start, end].filter((x) => x > p.src_start_ms && x < p.src_end_ms).sort((a, b) => a - b), p.src_end_ms];
  const out: PovSegment[] = [];
  for (let i = 0; i + 1 < cuts.length; i++) {
    const a = cuts[i]!, b = cuts[i + 1]!;
    if (b <= a) continue;
    const k = kindAt(a);
    const fromMs = Math.round((a - p.src_start_ms) / p.speed);
    const toMs = i + 2 === cuts.length ? outLen : Math.round((b - p.src_start_ms) / p.speed);
    if (toMs > fromMs) out.push({ kind: k, fromMs, toMs, fileMs: fileAt(k, a) });
  }
  return out;
}
