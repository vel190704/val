// F6: music / drop / SFX / level suggestions as the Audio step applies them (pure; audioChoice.test.ts).
import type { Composition } from "@studio/composition";

export interface AudioSuggestion {
  kind: "music" | "align" | "drop" | "sfx" | "level" | "beat_note";
  title: string; reasons: string[]; evidence_ids: string[]; data: Record<string, unknown>;
  licence: string | null; requires_confirm: boolean; needs_music: boolean; moment_key: string | null; warnings: string[];
}
export interface AudioResponse {
  suggestions: AudioSuggestion[];
  summary: {
    mood: string | null; mood_scores: Record<string, number>; mood_reasons: string[]; speech: boolean; speech_reason: string;
    music: { asset_id: string | null; name: string; licence: string; bpm: number | null; analysed: boolean } | null;
  };
  moments: { key: string; title: string; categories: { label: string; confidence: number; basis: string; reason: string }[] }[];
  notes: string[];
}

export const canApply = (c: Composition, s: AudioSuggestion) =>
  s.kind !== "beat_note" && (!s.needs_music || !!c.audio.music) && !isApplied(c, s);

/** Already in the Short? */
export function isApplied(c: Composition, s: AudioSuggestion): boolean {
  const d = s.data, m = c.audio.music;
  switch (s.kind) {
    case "music": return m?.asset_id === d.asset_id;
    case "align": return m?.source_offset_ms === d.source_offset_ms;
    case "drop": return !!m?.drops?.some((x) => x.start_ms === d.start_ms && x.end_ms === d.end_ms);
    case "sfx": return c.overlays.some((o) => o.type === "sfx" && o.asset_id === d.asset_id && Math.abs(o.start_ms - (d.start_ms as number)) < 300);
    case "level": return Object.entries(d).every(([k, v]) => JSON.stringify((c.audio.ducking as unknown as Record<string, unknown>)[k]) === JSON.stringify(v));
    default: return false;
  }
}

/** The suggestion applied (a new object; one update = one undo step). Music the creator chose is
 * replaced only when `confirmed` (the UI asks first). */
export function applyAudio(c: Composition, s: AudioSuggestion, confirmed = false): Composition {
  if (!canApply(c, s)) return c;
  if (s.requires_confirm && !confirmed) throw new Error("replacing your music needs your confirmation");
  const out = structuredClone(c);
  const d = s.data;
  const clip = out.clip.out_ms - out.clip.in_ms;
  const m = out.audio.music;
  switch (s.kind) {
    case "music":
      out.audio.music = {
        asset_id: d.asset_id as string, path: null, start_ms: 0, source_offset_ms: (d.source_offset_ms as number) ?? 0, loop: true,
        fade_in_ms: 500, fade_out_ms: 1500, licence_note: s.licence, bpm: (d.bpm as number | null) ?? null,
        beat_offset_ms: d.bpm ? ((d.beat_offset_ms as number | null) ?? 0) : null, drops: m?.drops ?? [], end_ms: m?.end_ms ?? null,
      };
      break;
    case "align":
      if (m) m.source_offset_ms = d.source_offset_ms as number;
      break;
    case "drop":
      if (m) m.drops = [...(m.drops ?? []), { start_ms: d.start_ms as number, end_ms: Math.min(clip, d.end_ms as number) }].sort((a, b) => a.start_ms - b.start_ms);
      break;
    case "sfx": {
      const ids = new Set(out.overlays.map((o) => o.id));
      let i = 1; while (ids.has(`ai_sfx_${i}`)) i++;
      out.overlays.push({ id: `ai_sfx_${i}`, type: "sfx", asset_id: d.asset_id as string, path: null, start_ms: d.start_ms as number, end_ms: Math.min(clip, d.end_ms as number), gain_db: (d.gain_db as number) ?? 0 });
      break;
    }
    case "level":
      Object.assign(out.audio.ducking, d);
      break;
  }
  return out;
}

export const removeDrop = (c: Composition, i: number): Composition => {
  const out = structuredClone(c);
  if (out.audio.music) out.audio.music.drops = out.audio.music.drops.filter((_, j) => j !== i);
  return out;
};
