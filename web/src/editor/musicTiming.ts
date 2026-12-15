// D-068: music timing edits (pure; musicTiming.test.ts). Four different clocks, named apart:
// - start_ms: where the music starts in the Short (clip time, 0 = the clip's first frame)
// - source_offset_ms: how far into the music FILE playback begins (file time)
// - end_ms: where the music stops in the Short (clip time; null = it plays to the end); the
//   fade-out ends there
// - fade_in_ms / fade_out_ms: lengths, from the start / up to the end
// Drops (F6) are clip-time ranges where the music is silent. Each function returns a new
// composition (one `update()` = one undo step) or throws with the reason.
import type { Composition } from "@studio/composition";

type Music = NonNullable<Composition["audio"]["music"]>;

const clipLen = (c: Composition) => c.clip.out_ms - c.clip.in_ms;

function withMusic(c: Composition, fn: (m: Music) => void): Composition {
  if (!c.audio.music) throw new Error("no music");
  const out = structuredClone(c);
  fn(out.audio.music!);
  return out;
}

export function setMusicStart(c: Composition, startMs: number): Composition {
  return withMusic(c, (m) => {
    const t = Math.max(0, Math.round(startMs));
    if (t >= clipLen(c)) throw new Error(`the clip is only ${(clipLen(c) / 1000).toFixed(2)} s long`);
    if (m.end_ms != null && t >= m.end_ms) throw new Error("the music must start before it stops");
    m.start_ms = t;
  });
}

/** null = play to the end of the Short */
export function setMusicEnd(c: Composition, endMs: number | null): Composition {
  return withMusic(c, (m) => {
    if (endMs == null) { m.end_ms = null; return; }
    const t = Math.min(clipLen(c), Math.round(endMs));
    if (t <= m.start_ms) throw new Error("the music must stop after it starts");
    m.end_ms = t;
  });
}

export function setFades(c: Composition, fadeInMs: number | null, fadeOutMs: number | null): Composition {
  return withMusic(c, (m) => {
    if (fadeInMs != null) m.fade_in_ms = Math.max(0, Math.round(fadeInMs));
    if (fadeOutMs != null) m.fade_out_ms = Math.max(0, Math.round(fadeOutMs));
  });
}

const sortDrops = (m: Music) => m.drops.sort((a, b) => a.start_ms - b.start_ms);

/** A drop of `lenMs` at a clip time (the music is silent there), not over another drop. */
export function addDropAt(c: Composition, atMs: number, lenMs = 500): Composition {
  return withMusic(c, (m) => {
    const a = Math.max(0, Math.round(atMs)), b = Math.min(clipLen(c), a + lenMs);
    if (b - a < 100) throw new Error("too close to the end of the clip for a drop");
    if (m.drops.some((d) => a < d.end_ms && d.start_ms < b)) throw new Error("there is already a drop there");
    m.drops.push({ start_ms: a, end_ms: b });
    sortDrops(m);
  });
}

export function setDrop(c: Composition, i: number, startMs: number, endMs: number): Composition {
  return withMusic(c, (m) => {
    const a = Math.max(0, Math.round(startMs)), b = Math.min(clipLen(c), Math.round(endMs));
    if (b - a < 100) throw new Error("a drop is at least 0.1 s");
    if (m.drops.some((d, j) => j !== i && a < d.end_ms && d.start_ms < b)) throw new Error("drops can't overlap");
    m.drops[i] = { start_ms: a, end_ms: b };
    sortDrops(m);
  });
}

export const removeDrop = (c: Composition, i: number): Composition => withMusic(c, (m) => { m.drops.splice(i, 1); });
