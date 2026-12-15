// A variant applied to the Short (= backend Composition.with_variant; variant.cases.json pins both),
// and the way back: an edit made on that applied composition written into the variant only.
//
// A variant owns: hooks, title text, layout (POV), music (keep / set / off), memes (all meme
// overlays, in place of the Short's), ducking (music levels). Everything else is the Short's.
import type { Composition, HookVariant } from "./types.generated";

type Overlay = Composition["overlays"][number];

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const isMeme = (o: Overlay) => o.type === "meme";

/** The Short as rendered for one variant (null = as edited). Never changes `c`. */
export function withVariant(c: Composition, variantId: string | null): Composition {
  if (variantId == null) return c;
  const v = c.variants.find((x) => x.id === variantId);
  if (!v) throw new Error(`no variant ${JSON.stringify(variantId)}`);
  const out: Composition = { ...c, hooks: v.hooks, variants: [] };
  if (v.title_text != null) out.title_bar = { ...c.title_bar, text: v.title_text || null };
  if (v.layout) out.layout = v.layout;
  if (v.music_mode !== "keep" || v.ducking) {
    out.audio = { ...c.audio };
    if (v.music_mode !== "keep") out.audio.music = v.music ?? null;
    if (v.ducking) out.audio.ducking = v.ducking;
  }
  if (v.memes) {
    // the Short's memes are replaced where the first one was; other overlays stay as they are
    const at = c.overlays.findIndex(isMeme);
    const rest = c.overlays.filter((o) => !isMeme(o));
    const k = at < 0 ? rest.length : c.overlays.slice(0, at).filter((o) => !isMeme(o)).length;
    out.overlays = [...rest.slice(0, k), ...v.memes, ...rest.slice(k)];
  }
  return out;
}

/** What an edit of the applied variant changed, written into that variant; the Short and the other
 * variants stay exactly as they are. Throws when the edit touched something the variant doesn't own
 * (captions, roster, chat cards, …): those are the Short's, edit them outside variant mode. */
export function writeVariantEdit(c: Composition, variantId: string, edited: Composition): Composition {
  const v = c.variants.find((x) => x.id === variantId);
  if (!v) throw new Error(`no variant ${JSON.stringify(variantId)}`);
  const applied = withVariant(c, variantId);
  const nv: HookVariant = structuredClone(v);
  const outside: string[] = [];

  if (!same(edited.hooks, applied.hooks)) nv.hooks = structuredClone(edited.hooks);
  const { text: et, ...etb } = edited.title_bar;
  const { text: at, ...atb } = applied.title_bar;
  if (!same(etb, atb)) outside.push("title style");
  if (et !== at) nv.title_text = et ?? "";
  if (!same(edited.layout, applied.layout)) nv.layout = structuredClone(edited.layout);
  const { music: em, ducking: ed, ...eaud } = edited.audio;
  const { music: am, ducking: ad, ...aaud } = applied.audio;
  if (!same(eaud, aaud)) outside.push("audio tracks / loudness");
  if (!same(em, am)) {
    nv.music_mode = em ? "set" : "off";
    nv.music = em ? structuredClone(em) : null;
  }
  if (!same(ed, ad)) nv.ducking = structuredClone(ed);
  const memes = (o: Overlay[]) => o.filter(isMeme);
  const others = (o: Overlay[]) => o.filter((x) => !isMeme(x));
  if (!same(others(edited.overlays), others(applied.overlays))) outside.push("overlays other than memes");
  if (!same(memes(edited.overlays), memes(applied.overlays))) nv.memes = structuredClone(memes(edited.overlays));
  if (edited.variants.length) outside.push("variants");
  const own = new Set(["hooks", "title_bar", "layout", "audio", "overlays", "variants"]);
  for (const k of Object.keys(applied) as (keyof Composition)[]) {
    if (!own.has(k) && !same(edited[k], applied[k])) outside.push(k.replace(/_/g, " "));
  }
  if (outside.length) {
    throw new Error(`editing variant “${v.name}” can only change its hooks, title, POV, music, levels and memes `
      + `(this changed: ${outside.join(", ")}); go back to the Short to edit that`);
  }
  if (same(nv, v)) return c;
  return { ...c, variants: c.variants.map((x) => (x.id === variantId ? nv : x)) };
}
