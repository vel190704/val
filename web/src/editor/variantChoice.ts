// M6 / F7: what a variant changes, in words, and a new variant from the edit above (pure;
// variantChoice.test.ts). Rendering a variant = backend `Composition.with_variant`.
import type { Composition, HookVariant } from "@studio/composition";

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

export const describeHooks = (h: HookVariant["hooks"]) =>
  [h.cold_open && "cold open", h.freeze_frames.length && plural(h.freeze_frames.length, "freeze"),
   h.replays.length && plural(h.replays.length, "replay"), h.speed_ramps.length && plural(h.speed_ramps.length, "ramp"),
   h.loop_ending.enabled && "loop"].filter(Boolean).join(" · ") || "no hooks";

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Its POV / music / memes where they differ from the Short's ([] = nothing beyond the hooks). */
export function describeExtras(v: HookVariant, c: Composition): string[] {
  const out: string[] = [];
  const label = (id: string | null | undefined) => {
    const s = c.sources.find((x) => x.id === id);
    return s ? (s.id === c.clip.source_id ? "your POV" : s.role === "teammate_pov" ? `teammate POV (${s.id})` : s.id) : "another POV";
  };
  const L = v.layout;
  if (L && !same(L, c.layout)) {
    if (L.type === "dual_pov") out.push(`POV: both (${L.dual.arrangement === "pip" ? "picture-in-picture" : "stacked"}, with ${label(L.dual.second_source_id)})`);
    else if (L.pov_cuts.length === 1 && L.pov_cuts[0]!.at_ms === 0) out.push(`POV: ${label(L.pov_cuts[0]!.source_id)} throughout`);
    else if (L.pov_cuts.length) out.push(`POV: ${L.pov_cuts.length} switch${L.pov_cuts.length === 1 ? "" : "es"}`);
    else if (c.layout.type === "dual_pov" || c.layout.pov_cuts.length) out.push("POV: yours only");
    else out.push("POV: other framing");
  }
  if (v.music_mode === "off" && c.audio.music) out.push("no music");
  else if (v.music_mode === "set" && v.music && !same(v.music, c.audio.music))
    out.push(v.music.asset_id && v.music.asset_id === c.audio.music?.asset_id ? "music: same track, own timing" : "own music");
  const mine = c.overlays.filter((o) => o.type === "meme");
  if (v.memes && !same(v.memes, mine)) out.push(v.memes.length ? `memes: ${v.memes.length} (instead of ${mine.length})` : "no memes");
  return out;
}

/** The hooks above (and nothing else) as a new variant. */
export function variantFromHooks(c: Composition, id: string): HookVariant {
  return {
    id, name: `Variant ${c.variants.length + 1}`, hooks: structuredClone(c.hooks), title_text: null,
    layout: null, music_mode: "keep", music: null, memes: null,
  };
}
