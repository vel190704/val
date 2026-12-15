// Changing the clip (E2): everything on the clip timeline (0 = clip.in_ms) moves with the clip's
// start so it stays on the same moment of the gameplay, then is clipped to the new length.
// Mirrors backend/studio/rebase.py; pinned by rebase.cases.json (written by the Python tests).
//
// Which fields move (by meaning, not by name):
// - clip time, shifted: caption segments + word times, every overlay, hooks (cold open, freezes,
//   replays, speed ramps, also in each variant; a variant's own memes, music and POV cuts too),
//   narration/sfx audio tracks, music start
//   (when it would start before the clip, the music file is skipped forward instead, so the
//   beat stays on the same moment).
// - source time, unchanged: source + speaker tracks (seek = clip.in_ms + sync offset), the
//   sources' sync offsets, cleanup, music.source_offset_ms / beat_offset_ms (file times).
// - output time: publish.cover_ms is mapped back through the old edit list's main pass and
//   forward through the new one (cleared when that moment is no longer in the Short).
// Integer arithmetic only, so moving the start back and forth never drifts.
import { POV_CUT_MIN_SEGMENT_MS } from "./pov.ts";
import { buildEditList } from "./timeline.ts";
import type { Composition } from "./types.generated";

export type RebaseAction = "dropped" | "trimmed" | "moved";
export interface RebaseNote {
  /** caption | overlay | cold_open | freeze | replay | speed_ramp | audio | music | cover | pov_cut */
  what: string;
  id: string;
  action: RebaseAction;
  /** variant id when the item belongs to a hook variant */
  variant?: string;
}

const MIN = { cold_open: 300, replay: 200, speed_ramp: 100 } as const;

/** [a, b] shifted by d and clipped to [0, len]; null when nothing (or less than `min`) is left. */
function span(a: number, b: number, d: number, len: number, min = 1): { a: number; b: number; cut: boolean } | null {
  const a2 = a + d, b2 = b + d;
  const ca = Math.max(0, a2), cb = Math.min(len, b2);
  if (cb - ca < min) return null;
  return { a: ca, b: cb, cut: ca !== a2 || cb !== b2 };
}

type Hooks = Composition["hooks"];

function rebaseHooks(h: Hooks, d: number, len: number, notes: RebaseNote[], variant?: string): Hooks {
  const note = (what: string, id: string, action: RebaseAction) => notes.push(variant ? { what, id, action, variant } : { what, id, action });
  const out: Hooks = { ...h };
  if (h.cold_open) {
    const s = span(h.cold_open.from_ms, h.cold_open.to_ms, d, len, MIN.cold_open);
    if (!s) note("cold_open", "cold_open", "dropped");
    else if (s.cut) note("cold_open", "cold_open", "trimmed");
    out.cold_open = s ? { ...h.cold_open, from_ms: s.a, to_ms: s.b } : null;
  }
  out.freeze_frames = [];
  for (const f of h.freeze_frames) {
    const t = f.at_ms + d;
    if (t < 0 || t >= len) note("freeze", f.id, "dropped");
    else out.freeze_frames.push({ ...f, at_ms: t });
  }
  out.replays = [];
  for (const r of h.replays) {
    const s = span(r.from_ms, r.to_ms, d, len, MIN.replay);
    if (!s) note("replay", r.id, "dropped");
    else {
      if (s.cut) note("replay", r.id, "trimmed");
      out.replays.push({ ...r, from_ms: s.a, to_ms: s.b });
    }
  }
  out.speed_ramps = [];
  for (const r of h.speed_ramps) {
    const s = span(r.from_ms, r.to_ms, d, len, MIN.speed_ramp);
    if (!s) note("speed_ramp", r.id, "dropped");
    else {
      if (s.cut) note("speed_ramp", r.id, "trimmed");
      out.speed_ramps.push({ ...r, from_ms: s.a, to_ms: s.b });
    }
  }
  return out;
}

type Music = NonNullable<Composition["audio"]["music"]>;

function rebaseOverlays<T extends { id: string; type: string; start_ms: number; end_ms: number }>(items: T[], d: number, len: number, notes: RebaseNote[]): T[] {
  const out: T[] = [];
  for (const o of items) {
    const s = span(o.start_ms, o.end_ms, d, len);
    // a sound effect has no "start partway" (it would play from its start, shifted)
    if (!s || (o.type === "sfx" && o.start_ms + d < 0)) { notes.push({ what: "overlay", id: o.id, action: "dropped" }); continue; }
    if (s.cut) notes.push({ what: "overlay", id: o.id, action: "trimmed" });
    out.push({ ...o, start_ms: s.a, end_ms: s.b });
  }
  return out;
}

function rebaseMusic(m: Music, d: number, len: number, notes: RebaseNote[]): Music {
  const st = m.start_ms + d;
  // before the clip: skip that much of the file instead, so the music stays on the same moment
  const out: Music = st >= 0 ? { ...m, start_ms: st } : { ...m, start_ms: 0, source_offset_ms: m.source_offset_ms - st };
  if (m.end_ms != null) {
    // D-068: the end stays on its moment of the gameplay; one at or before the (new) start would
    // silence the music: it goes (the music plays to the end), with a note
    let end: number | null = m.end_ms + d;
    if (end <= out.start_ms) { notes.push({ what: "music", id: "end", action: "dropped" }); end = null; }
    out.end_ms = end;
  }
  // F6 drops are clip time (like overlays): shifted, trimmed to the clip, gone under 100 ms
  const drops: { start_ms: number; end_ms: number }[] = [];
  (m.drops ?? []).forEach((dr, i) => {
    const a = dr.start_ms + d, b = dr.end_ms + d, ca = Math.max(0, a), cb = Math.min(len, b);
    if (cb - ca < 100) { notes.push({ what: "music", id: `drop${i}`, action: "dropped" }); return; }
    if (ca !== a || cb !== b) notes.push({ what: "music", id: `drop${i}`, action: "trimmed" });
    drops.push({ start_ms: ca, end_ms: cb });
  });
  out.drops = drops;
  return out;
}

/** Clip time of an output moment if it is in the main pass (else null). */
function mainClipTime(c: Composition, outMs: number): number | null {
  const el = buildEditList(c.hooks, c.clip.out_ms - c.clip.in_ms);
  const p = el.pieces.find((x) => x.kind === "main" && outMs >= x.out_start_ms && outMs < x.out_end_ms);
  return p ? p.src_start_ms + Math.floor((outMs - p.out_start_ms) * p.speed) : null;
}

/** Output time of a clip moment in the main pass (else null). */
function mainOutTime(c: Composition, clipMs: number): number | null {
  const el = buildEditList(c.hooks, c.clip.out_ms - c.clip.in_ms);
  const p = el.pieces.find((x) => x.kind === "main" && clipMs >= x.src_start_ms && clipMs < x.src_end_ms);
  if (!p) return null;
  return p.speed === 0 ? p.out_start_ms : p.out_start_ms + Math.floor((clipMs - p.src_start_ms) / p.speed);
}

/** `c` with the clip set to [inMs, outMs] and every clip-timeline item rebased. */
export function rebaseClip(c: Composition, inMs: number, outMs: number): { composition: Composition; notes: RebaseNote[] } {
  const d = c.clip.in_ms - inMs; // new clip time = old clip time + d
  const len = outMs - inMs;
  const notes: RebaseNote[] = [];
  const n: Composition = structuredClone(c);
  n.clip = { ...c.clip, in_ms: inMs, out_ms: outMs };

  n.captions.segments = [];
  for (const seg of c.captions.segments) {
    const s = span(seg.start_ms, seg.end_ms, d, len);
    if (!s) { notes.push({ what: "caption", id: seg.id, action: "dropped" }); continue; }
    // a word stays when its middle is inside the new clip (2x to stay in integers)
    const words = seg.words
      .filter((w) => w.s + w.e + 2 * d >= 0 && w.s + w.e + 2 * d < 2 * len)
      .map((w) => ({ ...w, s: Math.max(0, w.s + d), e: Math.min(len, w.e + d) }));
    if (seg.words.length && !words.length) { notes.push({ what: "caption", id: seg.id, action: "dropped" }); continue; }
    const lost = words.length < seg.words.length;
    if (s.cut || lost) notes.push({ what: "caption", id: seg.id, action: "trimmed" });
    n.captions.segments.push({ ...seg, start_ms: s.a, end_ms: s.b, words, text: lost ? words.map((w) => w.w).join(" ") : seg.text });
  }

  n.overlays = rebaseOverlays(c.overlays, d, len, notes);

  n.hooks = rebaseHooks(c.hooks, d, len, notes);
  n.variants = c.variants.map((v) => ({ ...v, hooks: rebaseHooks(v.hooks, d, len, notes, v.id) }));

  n.audio.tracks = c.audio.tracks.map((t) => {
    if (t.kind === "source" || t.kind === "speaker") return t; // source time
    const st = t.start_ms + d;
    if (st < 0) notes.push({ what: "audio", id: t.id, action: "moved" }); // starts at the clip start now
    else if (st >= len) notes.push({ what: "audio", id: t.id, action: "dropped" }); // kept, but after the end: silent
    return { ...t, start_ms: Math.max(0, st) };
  });

  if (c.audio.music) n.audio.music = rebaseMusic(c.audio.music, d, len, notes);

  if (c.layout.pov_cuts?.length) n.layout = { ...c.layout, pov_cuts: rebasePovCuts(c.layout.pov_cuts, c.clip.source_id, d, len, notes) };

  // F7: a variant's own POV cuts, memes and music move like the Short's
  c.variants.forEach((v, i) => {
    const vn: RebaseNote[] = [];
    const nv = n.variants[i]!;
    if (v.layout?.pov_cuts?.length) nv.layout = { ...v.layout, pov_cuts: rebasePovCuts(v.layout.pov_cuts, c.clip.source_id, d, len, vn) };
    if (v.memes?.length) nv.memes = rebaseOverlays(v.memes, d, len, vn);
    if (v.music) nv.music = rebaseMusic(v.music, d, len, vn);
    for (const x of vn) notes.push({ ...x, variant: v.id });
  });

  if (c.publish.cover_ms != null) {
    const ct = mainClipTime(c, c.publish.cover_ms);
    const nt = ct == null ? null : ct + d;
    const out = nt == null || nt < 0 || nt >= len ? null : mainOutTime(n, nt);
    if (out == null) notes.push({ what: "cover", id: "cover", action: "dropped" });
    n.publish = { ...c.publish, cover_ms: out };
  }
  return { composition: n, notes };
}

type Cut = Composition["layout"]["pov_cuts"][number];

/** POV cuts move with the clip (they mark moments of the gameplay). A cut before the new start
 * becomes a cut at 0 (its POV is what shows there); cuts at or after the new end go; a piece
 * left shorter than 2.5 s is given to the piece before it (the first piece to the one after);
 * neighbours on the same POV become one piece (the later cut goes). = rebase.py::_pov_cuts */
function rebasePovCuts(cuts: Cut[], main: string, d: number, len: number, notes: RebaseNote[]): Cut[] {
  type Seg = { a: number; b: number; sid: string; cid: string | null };
  const raw: { a: number; b: number | null; sid: string; cid: string | null }[] = [];
  let t = 0, sid = main, cid: string | null = null;
  for (const x of cuts) {
    raw.push({ a: t + d, b: x.at_ms + d, sid, cid });
    t = x.at_ms; sid = x.source_id; cid = x.id;
  }
  raw.push({ a: t + d, b: null, sid, cid });
  const kept: Seg[] = [];
  for (const r of raw) {
    const a = Math.max(0, r.a), b = r.b == null ? len : Math.min(len, r.b);
    if (b > a) kept.push({ a, b, sid: r.sid, cid: r.cid });
  }
  const merge = (i: number, into: number) => {
    kept[into]!.a = Math.min(kept[into]!.a, kept[i]!.a);
    kept[into]!.b = Math.max(kept[into]!.b, kept[i]!.b);
    kept.splice(i, 1);
  };
  for (;;) {
    const same = kept.findIndex((k, i) => i > 0 && k.sid === kept[i - 1]!.sid);
    if (same !== -1) { merge(same, same - 1); continue; }
    const short = kept.findIndex((k) => k.b - k.a < POV_CUT_MIN_SEGMENT_MS);
    if (short === -1 || kept.length === 1) break;
    merge(short, short ? short - 1 : 1);
  }
  const out: Cut[] = kept.flatMap((k, i) => (k.cid != null && !(i === 0 && k.sid === main) ? [{ id: k.cid, at_ms: k.a, source_id: k.sid }] : []));
  const at = new Map(out.map((x) => [x.id, x.at_ms]));
  for (const x of cuts) {
    if (!at.has(x.id)) notes.push({ what: "pov_cut", id: x.id, action: "dropped" });
    else if (at.get(x.id) !== x.at_ms + d) notes.push({ what: "pov_cut", id: x.id, action: "moved" });
  }
  return out;
}

/** A note as a short sentence for the editor. */
export function describeNote(x: RebaseNote): string {
  const where = x.variant ? ` (variant)` : "";
  const what: Record<string, string> = {
    caption: "caption line", overlay: "overlay", cold_open: "cold open", freeze: "freeze frame",
    replay: "replay", speed_ramp: "speed ramp", audio: "audio clip", music: "music", cover: "cover frame",
    pov_cut: "POV cut",
  };
  const verb = x.what === "pov_cut" && x.action === "moved" ? "moved to the clip start (it was before it)"
    : x.what === "pov_cut" && x.action === "dropped" ? "removed (outside the new clip, or its piece became too short)"
    : x.what === "audio" && x.action === "moved" ? "now starts at the clip start (it began before it)"
    : x.what === "audio" && x.action === "dropped" ? "is after the new clip end"
    : x.action === "dropped" ? "removed (outside the new clip)" : "shortened to fit the new clip";
  return `${what[x.what] ?? x.what} ${x.what === "cover" || x.what === "cold_open" ? "" : x.id + " "}${verb}${where}`;
}
