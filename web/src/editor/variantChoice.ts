// M6 / F7: what a variant changes, in words; a new variant from the edit above; a variant's own POV
// and music set directly (pure; variantChoice.test.ts). Rendering a variant = backend `with_variant`.
import type { Composition, HookVariant, Music } from "@studio/composition";
import { povCutProblems } from "@studio/composition/pov"; // no React: node tests load it

const plural = (n: number, w: string) => `${n} ${w}${n === 1 ? "" : "s"}`;

export const describeHooks = (h: HookVariant["hooks"]) =>
  [h.cold_open && "cold open", h.freeze_frames.length && plural(h.freeze_frames.length, "freeze"),
   h.replays.length && plural(h.replays.length, "replay"), h.speed_ramps.length && plural(h.speed_ramps.length, "ramp"),
   h.loop_ending.enabled && "loop"].filter(Boolean).join(" · ") || "no hooks";

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Its POV / music / memes where they differ from the Short's ([] = nothing beyond the hooks). */
export function describeExtras(v: HookVariant, c: Composition, name?: (sid: string) => string): string[] {
  const out: string[] = [];
  const label = (id: string | null | undefined) => {
    const s = c.sources.find((x) => x.id === id);
    if (s && name) return name(s.id);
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
  if (v.ducking && !same(v.ducking, c.audio.ducking)) out.push(`music level ${Math.round(v.ducking.music_gain_normal * 100)} %${v.ducking.enabled ? "" : ", no ducking"}`);
  if (v.memes && !same(v.memes, mine)) out.push(v.memes.length ? `memes: ${v.memes.length} (instead of ${mine.length})` : "no memes");
  return out;
}

/** The hooks above (and nothing else) as a new variant. */
export function variantFromHooks(c: Composition, id: string): HookVariant {
  return {
    id, name: `Variant ${c.variants.length + 1}`, hooks: structuredClone(c.hooks), title_text: null,
    layout: null, music_mode: "keep", music: null, memes: null, ducking: null,
  };
}

// ---------- a variant's own POV ----------
// Values: "short" = the Short's layout · "above" = a copy of the layout above (whatever the Layout
// step has: cuts, dual, crops) · "mine" = your POV only · "only:<source>" = that POV throughout ·
// "dual:<top_bottom|pip>:<source>" = both POVs · "custom" = the variant's own switches (shown, not set).

export interface Option { value: string; label: string; disabled?: string }

type Layout = NonNullable<HookVariant["layout"]>;

export function povValue(v: HookVariant, c: Composition): string {
  const L = v.layout;
  if (!L) return "short";
  if (L.type === "dual_pov") return `dual:${L.dual.arrangement}:${L.dual.second_source_id}`;
  if (!L.pov_cuts.length) return "mine";
  if (L.pov_cuts.length === 1 && L.pov_cuts[0]!.at_ms === 0) return `only:${L.pov_cuts[0]!.source_id}`;
  return same(L, c.layout) ? "above" : "custom";
}

export function povOptions(v: HookVariant, c: Composition, name: (sid: string) => string): Option[] {
  const dur = c.clip.out_ms - c.clip.in_ms;
  const ids = c.sources.map((s) => s.id);
  const others = c.sources.filter((s) => s.id !== c.clip.source_id);
  const out: Option[] = [
    { value: "short", label: "same as the Short" },
    { value: "above", label: "copy the layout above" },
    { value: "mine", label: `${name(c.clip.source_id)} only` },
  ];
  for (const s of others) {
    const bad = povCutProblems([{ id: "cut_1", at_ms: 0, source_id: s.id }], c.clip.source_id, ids, dur)[0];
    out.push({ value: `only:${s.id}`, label: `${name(s.id)} throughout`, disabled: bad });
  }
  for (const s of others) {
    out.push({ value: `dual:top_bottom:${s.id}`, label: `both POVs, stacked (with ${name(s.id)})` });
    out.push({ value: `dual:pip:${s.id}`, label: `both POVs, picture-in-picture (with ${name(s.id)})` });
  }
  const cur = povValue(v, c);
  if (cur === "custom") out.push({ value: "custom", label: `its own ${plural(v.layout!.pov_cuts.length, "switch").replace("switchs", "switches")}` });
  return out;
}

/** The variant with that POV. Crops, labels and HUD panels come from the variant's layout (or the
 * Short's), so only the POV part changes. Throws when the choice can't be valid. */
export function setVariantPov(v: HookVariant, c: Composition, value: string): HookVariant {
  if (value === "custom") return v;
  if (value === "short") return { ...v, layout: null };
  if (value === "above") return { ...v, layout: structuredClone(c.layout) };
  const L: Layout = structuredClone(v.layout ?? c.layout);
  const single = L.type === "dual_pov" ? (c.layout.type === "dual_pov" ? "center_crop" : c.layout.type) : L.type;
  const [kind, a, b] = value.split(":");
  if (kind === "mine") { L.type = single; L.pov_cuts = []; }
  else if (kind === "only") {
    const p = povCutProblems([{ id: "cut_1", at_ms: 0, source_id: a! }], c.clip.source_id, c.sources.map((s) => s.id), c.clip.out_ms - c.clip.in_ms);
    if (p.length) throw new Error(p[0]);
    L.type = single; L.pov_cuts = [{ id: "cut_1", at_ms: 0, source_id: a! }];
  } else if (kind === "dual") {
    if (!c.sources.some((s) => s.id === b && s.id !== c.clip.source_id)) throw new Error("that POV isn't in this Short");
    L.type = "dual_pov";
    L.dual = { ...L.dual, second_source_id: b!, arrangement: a as Layout["dual"]["arrangement"], swap: false };
  } else throw new Error(`unknown POV choice ${value}`);
  return { ...v, layout: L };
}

// ---------- a variant's own music ----------
// Values: "keep" = the Short's music · "above" = a copy of the music above (track, timing, drops) ·
// "off" = no music · "set:<library id>" = that track.

export interface MusicItem { id: string; name: string; licence: string; attribution?: string | null; bpm?: number | null; beat_offset_ms?: number | null }

export function musicValue(v: HookVariant, c: Composition): string {
  if (v.music_mode === "keep") return "keep";
  if (v.music_mode === "off" || !v.music) return "off";
  if (same(v.music, c.audio.music)) return "above";
  return v.music.asset_id ? `set:${v.music.asset_id}` : "file";
}

export function musicOptions(v: HookVariant, c: Composition, lib: MusicItem[]): Option[] {
  const out: Option[] = [
    { value: "keep", label: "same as the Short" },
    { value: "above", label: "copy the music above", disabled: c.audio.music ? undefined : "the Short has no music" },
    { value: "off", label: "no music" },
    ...lib.map((it) => ({ value: `set:${it.id}`, label: `${it.name}${it.bpm ? ` · ≈${Math.round(it.bpm)} BPM` : ""} (${it.licence})` })),
  ];
  const cur = musicValue(v, c);
  if (!out.some((o) => o.value === cur)) out.push({ value: cur, label: "its own track (not in the library list)" });
  return out;
}

/** The variant with that music. A library track starts at the file's beginning (or, when it is the
 * Short's own track, with the Short's timing); its licence goes with it. */
export function setVariantMusic(v: HookVariant, c: Composition, value: string, lib: MusicItem[]): HookVariant {
  if (value === "keep") return { ...v, music_mode: "keep", music: null };
  if (value === "off") return { ...v, music_mode: "off", music: null };
  if (value === "above") {
    if (!c.audio.music) throw new Error("the Short has no music to copy");
    return { ...v, music_mode: "set", music: structuredClone(c.audio.music) };
  }
  if (!value.startsWith("set:")) return v;
  const id = value.slice(4);
  if (c.audio.music?.asset_id === id) return { ...v, music_mode: "set", music: structuredClone(c.audio.music) };
  const it = lib.find((x) => x.id === id);
  if (!it) throw new Error("that track isn't in the library");
  const m: Music = {
    asset_id: it.id, path: null, start_ms: 0, source_offset_ms: 0, loop: true, fade_in_ms: 500, fade_out_ms: 1500,
    licence_note: [it.licence, it.attribution].filter(Boolean).join(" · ") || null,
    bpm: it.bpm || null, beat_offset_ms: it.bpm ? it.beat_offset_ms ?? 0 : null, drops: [], end_ms: null,
  };
  return { ...v, music_mode: "set", music: m };
}
