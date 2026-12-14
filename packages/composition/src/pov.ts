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

// ---------- F4b: POV cuts ----------

/** Which recording a single-POV layout shows over [startMs, endMs) of clip time. Mirrors
 * timeline.py::pov_cut_segments; pinned by povcuts.cases.json. */
export interface PovPiece { start_ms: number; end_ms: number; source_id: string }

export interface CutsInput {
  layoutType: string; clipSourceId: string; clipDurationMs: number;
  cuts: { at_ms: number; source_id: string }[];
}

export function povCutSegments(x: CutsInput): PovPiece[] {
  const cuts = x.layoutType === "dual_pov" ? [] : x.cuts;
  const out: PovPiece[] = [];
  let t = 0, sid = x.clipSourceId;
  for (const c of cuts) {
    if (c.at_ms > t) out.push({ start_ms: t, end_ms: c.at_ms, source_id: sid });
    t = c.at_ms; sid = c.source_id;
  }
  out.push({ start_ms: t, end_ms: x.clipDurationMs, source_id: sid });
  return out;
}

/** One edit-list piece split where the POV changes, in frames like the render (which joins the
 * base video at frame msToFrame(cut) of clip time). Output frames relative to the piece start;
 * `piece` = the clip-time stretch shown, as a Piece for povSegments. A frozen piece shows the
 * POV at its frame. */
export interface PieceByPov { source_id: string; fromFrame: number; toFrame: number; piece: Piece }

export function splitPieceByPov(p: Piece, segs: PovPiece[], fps: number): PieceByPov[] {
  const f = (ms: number) => Math.round((ms / 1000) * fps);
  const startF = f(p.src_start_ms);
  const outLen = f(p.out_end_ms) - f(p.out_start_ms);
  const at = (frame: number) => segs.find((s) => f(s.start_ms) <= frame && frame < f(s.end_ms)) ?? segs[segs.length - 1]!;
  if (p.speed === 0) return [{ source_id: at(startF).source_id, fromFrame: 0, toFrame: outLen, piece: p }];
  const out: PieceByPov[] = [];
  // output frame k of the piece shows clip frame startF + k * speed (Remotion startFrom +
  // playbackRate on the base video); a cut at clip frame C starts at k = ceil((C - startF) / speed)
  const ks = [0];
  for (const s of segs) {
    const k = Math.ceil((f(s.start_ms) - startF) / p.speed);
    if (k > 0 && k < outLen) ks.push(k);
  }
  ks.push(outLen);
  const uniq = [...new Set(ks)].sort((a, b) => a - b);
  for (let i = 0; i + 1 < uniq.length; i++) {
    const a = uniq[i]!, b = uniq[i + 1]!;
    const clipF = startF + a * p.speed;
    const src = at(Math.floor(clipF + 1e-9)).source_id;
    const fromMs = (clipF / fps) * 1000;
    const prev = out[out.length - 1];
    if (prev && prev.source_id === src) { prev.toFrame = b; continue; }
    out.push({
      source_id: src, fromFrame: a, toFrame: b,
      piece: { ...p, src_start_ms: fromMs, out_start_ms: p.out_start_ms + (a * 1000) / fps, out_end_ms: p.out_start_ms + (b * 1000) / fps },
    });
  }
  return out;
}

export const POV_CUT_MIN_SEGMENT_MS = 2500; // = schema/layout.py POV_CUT_MIN_SEGMENT_MS

/** What is wrong with a list of POV cuts: the schema's own rules (project.py::_check_pov_cuts),
 * so the editor can refuse an edit before the server does. Empty = valid. */
export function povCutProblems(
  cuts: { id: string; at_ms: number; source_id: string }[], clipSourceId: string, sourceIds: string[], clipDurationMs: number,
): string[] {
  const MIN = POV_CUT_MIN_SEGMENT_MS;
  const out: string[] = [];
  if (new Set(cuts.map((x) => x.id)).size !== cuts.length) out.push("duplicate cut ids");
  let prevT = 0, showing = clipSourceId;
  cuts.forEach((x, i) => {
    const t = (x.at_ms / 1000).toFixed(1);
    if (!sourceIds.includes(x.source_id)) out.push(`cut at ${t} s: unknown recording`);
    if (x.at_ms >= clipDurationMs || x.at_ms < 0) out.push(`cut at ${t} s is not inside the clip`);
    if (i && x.at_ms <= cuts[i - 1]!.at_ms) out.push("cuts must be in time order, one per moment");
    if (x.source_id === showing) out.push(`cut at ${t} s: that POV is already showing`);
    if ((i || x.at_ms > 0) && x.at_ms - prevT < MIN) out.push(`cut at ${t} s: pieces must be at least ${MIN / 1000} s (${x.at_ms - prevT} ms after the previous switch)`);
    prevT = x.at_ms; showing = x.source_id;
  });
  if (cuts.length && clipDurationMs - prevT < MIN) out.push(`the last piece must be at least ${MIN / 1000} s (${clipDurationMs - prevT} ms before the clip ends)`);
  return out;
}

/** The POV pieces on the output timeline (after hooks): where each source is on screen. */
export function povOutputSpans(el: { pieces: Piece[] }, segs: PovPiece[], fps: number): { source_id: string; start: number; end: number }[] {
  const out: { source_id: string; start: number; end: number }[] = [];
  for (const p of el.pieces) {
    for (const part of splitPieceByPov(p, segs, fps)) {
      const start = p.out_start_ms + (part.fromFrame * 1000) / fps, end = p.out_start_ms + (part.toFrame * 1000) / fps;
      const prev = out[out.length - 1];
      if (prev && prev.source_id === part.source_id && Math.abs(prev.end - start) < 1) prev.end = end;
      else out.push({ source_id: part.source_id, start, end });
    }
  }
  return out;
}
