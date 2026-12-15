// Mirrors backend/studio/timeline.py (edit list: clip time -> output time).
// Both are checked against timeline.cases.json (`pnpm --filter @studio/composition test`).
import type { Composition, Hooks } from "./types.generated";

export type PieceKind = "teaser" | "main" | "freeze" | "replay";

export interface Piece {
  kind: PieceKind;
  src_start_ms: number;
  src_end_ms: number;
  /** 0 = frozen frame at src_start_ms */
  speed: number;
  out_start_ms: number;
  out_end_ms: number;
  label: string | null;
  /** G2: a replay shown from another POV */
  source_id: string | null;
}

export interface EditList {
  pieces: Piece[];
  duration_ms: number;
  flash_at_ms: number | null;
}

// Python's round() is banker's rounding; match it so durations agree to the ms.
export function pyRound(x: number): number {
  const f = Math.floor(x);
  const d = x - f;
  if (Math.abs(d - 0.5) < 1e-9) return f % 2 === 0 ? f : f + 1;
  return Math.round(x);
}

export function buildEditList(hooks: Hooks, clipMs: number): EditList {
  const pieces: Piece[] = [];
  let out = 0;
  let flash: number | null = null;
  const add = (kind: PieceKind, a: number, b: number, speed: number, label: string | null, hold?: number, sourceId: string | null = null) => {
    const len = speed === 0 ? (hold ?? 0) : pyRound((b - a) / speed);
    if (!len || len <= 0) return;
    pieces.push({ kind, src_start_ms: a, src_end_ms: b, speed, out_start_ms: out, out_end_ms: out + len, label, source_id: sourceId });
    out += len;
  };

  if (hooks.cold_open) {
    const co = hooks.cold_open;
    add("teaser", co.from_ms, Math.min(co.to_ms, clipMs), co.speed, co.label);
    flash = hooks.flash_ms ? out : null;
  }

  const cuts = new Set<number>([0, clipMs]);
  for (const r of hooks.speed_ramps) {
    cuts.add(Math.min(r.from_ms, clipMs));
    cuts.add(Math.min(r.to_ms, clipMs));
  }
  for (const f of hooks.freeze_frames) cuts.add(f.at_ms);
  for (const r of hooks.replays) cuts.add(r.to_ms);

  const emitInserts = (t: number) => {
    for (const f of hooks.freeze_frames) if (f.at_ms === t) add("freeze", t, t, 0, f.label, f.hold_ms);
    for (const r of hooks.replays) if (r.to_ms === t) add("replay", r.from_ms, r.to_ms, r.speed, r.label, undefined, r.source_id ?? null);
  };
  const speedAt = (t: number) => hooks.speed_ramps.find((r) => r.from_ms <= t && t < r.to_ms)?.speed ?? 1;

  const pts = [...cuts].sort((x, y) => x - y);
  for (let i = 0; i + 1 < pts.length; i++) {
    const a = pts[i]!;
    emitInserts(a);
    add("main", a, pts[i + 1]!, speedAt(a), null);
  }
  emitInserts(clipMs);
  return { pieces, duration_ms: out, flash_at_ms: flash };
}

/** Clip time -> output time through the main pass (starts land after inserts, ends before). */
export function mapTime(el: EditList, t: number, side: "start" | "end" = "start"): number {
  const main = el.pieces.filter((p) => p.kind === "main");
  if (!main.length) return 0;
  for (const p of main) {
    const inside = side === "start" ? p.src_start_ms <= t && t < p.src_end_ms : p.src_start_ms < t && t <= p.src_end_ms;
    if (inside) return p.out_start_ms + pyRound((t - p.src_start_ms) / p.speed);
  }
  return t <= main[0]!.src_start_ms ? main[0]!.out_start_ms : main[main.length - 1]!.out_end_ms;
}

/** G2: names the base video of a replay from another POV (mirrors timeline.py::replay_key). */
export const replayKey = (p: Pick<Piece, "source_id" | "src_start_ms" | "src_end_ms">) => `${p.source_id}@${p.src_start_ms}-${p.src_end_ms}`;
/** G2: a replay piece shown from another recording than the clip's */
export const isAltReplay = (p: Piece, clipSourceId: string) => p.kind === "replay" && !!p.source_id && p.source_id !== clipSourceId;

/** D-068: output [start, end] of the music; end null = to the end of the Short. Both are clip
 * times mapped like an overlay's (mirrors timeline.py::music_span; the preview gets the same
 * through the payload's startMs / endMs). */
export function musicSpan(c: Pick<Composition, "audio">, el: EditList): [number, number | null] {
  const m = c.audio.music;
  if (!m) return [0, null];
  const a = mapTime(el, m.start_ms);
  return [a, m.end_ms == null ? null : Math.max(a + 1, mapTime(el, m.end_ms, "end"))];
}

/** F6: output ranges where the music is silent (mirrors timeline.py::music_drop_ranges). */
export function musicDropRanges(c: Composition, el: EditList): [number, number][] {
  return (c.audio.music?.drops ?? [])
    .map((d): [number, number] => [mapTime(el, d.start_ms, "start"), mapTime(el, d.end_ms, "end")])
    .filter(([a, b]) => b > a);
}

export const isIdentity = (el: EditList) => el.pieces.length === 1 && el.pieces[0]!.speed === 1;

/** Captions and overlays moved from clip time to output time (mirrors mapped_composition). */
export function mapComposition(c: Composition, el: EditList): Composition {
  if (isIdentity(el)) return c;
  const span = <T extends object>(o: T, s: keyof T, e: keyof T): T => {
    const a = mapTime(el, o[s] as number, "start");
    const b = mapTime(el, o[e] as number, "end");
    return { ...o, [s]: a, [e]: Math.max(b, a + 1) };
  };
  return {
    ...c,
    captions: {
      ...c.captions,
      segments: c.captions.segments.map((seg) => ({
        ...span(seg, "start_ms", "end_ms"),
        words: seg.words.map((w) => span(w, "s", "e")),
      })),
    },
    overlays: c.overlays.map((o) => span(o, "start_ms", "end_ms")),
  };
}

/** Output time -> clip time (for "at playhead" in the editor). Inside a teaser/replay this is
 * the clip moment being shown; inside a freeze it is the frozen moment. */
export function unmapTime(el: EditList, outMs: number): number {
  const p = el.pieces.find((x) => outMs >= x.out_start_ms && outMs < x.out_end_ms) ?? el.pieces[el.pieces.length - 1];
  if (!p) return outMs;
  if (p.speed === 0) return p.src_start_ms;
  return Math.min(p.src_end_ms, p.src_start_ms + Math.round((outMs - p.out_start_ms) * p.speed));
}

/** Output times where the edit switches between teaser / main / freeze / replay (mirrors
 * timeline.py::switch_times). Speed ramps are not switches. */
export function switchTimes(el: EditList): number[] {
  const out: number[] = [];
  for (let i = 1; i < el.pieces.length; i++) {
    if (el.pieces[i]!.kind !== el.pieces[i - 1]!.kind) out.push(el.pieces[i]!.out_start_ms);
  }
  return out;
}
