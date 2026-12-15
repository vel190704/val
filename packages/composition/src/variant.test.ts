// node --experimental-strip-types --test src/variant.test.ts
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import type { Composition } from "./types.generated";
import { withVariant, writeVariantEdit } from "./variant.ts";

const cases = JSON.parse(readFileSync(new URL("./variant.cases.json", import.meta.url), "utf8"));
const doc = (): Composition => structuredClone(cases[0].doc);

for (const c of cases) {
  test(`withVariant matches Python: ${c.name}`, () => {
    const before = JSON.stringify(c.doc);
    assert.deepEqual(JSON.parse(JSON.stringify(withVariant(c.doc, c.variant_id))), c.expect);
    assert.equal(JSON.stringify(c.doc), before); // never changes the Short
  });
}

const edit = (c: Composition, id: string, fn: (x: Composition) => void) => {
  const x = structuredClone(withVariant(c, id));
  fn(x);
  return writeVariantEdit(c, id, x);
};
const others = (c: Composition, id: string) => JSON.stringify({ ...c, variants: c.variants.filter((v) => v.id !== id) });

test("editing a variant's memes changes that variant only", () => {
  const c = doc();
  const out = edit(c, "v_hooks", (x) => {
    const m = x.overlays.find((o) => o.id === "m1")!;
    m.start_ms = 1500; (m as { x: number }).x = 0.2;
  });
  assert.equal(others(out, "v_hooks"), others(c, "v_hooks"));
  const v = out.variants.find((x) => x.id === "v_hooks")!;
  assert.deepEqual(v.memes!.map((m) => [m.id, m.start_ms, m.x]), [["m1", 1500, 0.2], ["m2", 5000, 0.5]]);
  assert.equal(v.music_mode, "keep"); // untouched parts stay inherited
  assert.equal(v.layout, null);
  assert.equal(v.ducking, null);
  // add + remove + replace (another library item)
  const out2 = edit(out, "v_hooks", (x) => {
    x.overlays = x.overlays.filter((o) => o.id !== "m2");
    const m = x.overlays.find((o) => o.id === "m1")! as { asset_id: string | null };
    m.asset_id = "other";
    x.overlays.push({ id: "n1", type: "meme", asset_id: "new", path: null, start_ms: 8000, end_ms: 9000, x: 0.5, y: 0.35, scale: 0.6, rotation_deg: 0, enter: "fade", motion: "bob", muted: true });
  });
  assert.deepEqual(out2.variants.find((x) => x.id === "v_hooks")!.memes!.map((m) => [m.id, m.asset_id]), [["m1", "other"], ["n1", "new"]]);
  assert.equal(JSON.stringify(out2.overlays), JSON.stringify(c.overlays)); // the Short's memes as they were
});

test("music, timing, drops and levels go into the variant; 'keep' stays until music changes", () => {
  const c = doc();
  const out = edit(c, "v_levels", (x) => {
    x.audio.music!.source_offset_ms = 2000;
    x.audio.music!.fade_out_ms = 300;
    x.audio.music!.drops.push({ start_ms: 6000, end_ms: 6500 });
  });
  const v = out.variants.find((x) => x.id === "v_levels")!;
  assert.equal(v.music_mode, "set");
  assert.deepEqual([v.music!.asset_id, v.music!.source_offset_ms, v.music!.fade_out_ms, v.music!.licence_note], ["short_track", 2000, 300, "CC0 · someone"]);
  assert.deepEqual(v.music!.drops.length, 2);
  assert.deepEqual(out.audio, c.audio);
  const lv = edit(c, "v_hooks", (x) => { x.audio.ducking.music_gain_normal = 0.2; });
  const vh = lv.variants.find((x) => x.id === "v_hooks")!;
  assert.equal(vh.ducking!.music_gain_normal, 0.2);
  assert.equal(vh.music_mode, "keep");
  const off = edit(c, "v_hooks", (x) => { x.audio.music = null; });
  assert.deepEqual([off.variants[0]!.music_mode, off.variants[0]!.music], ["off", null]);
});

test("hooks, title and POV edits go into the variant", () => {
  const c = doc();
  const out = edit(c, "v_hooks", (x) => {
    x.hooks.freeze_frames.push({ id: "q", at_ms: 3000, hold_ms: 500, label: null, zoom: 1, sfx_asset_id: null } as never);
    x.title_bar.text = null;
    x.layout.pov_cuts = [{ id: "c", at_ms: 0, source_id: "t" }];
  });
  const v = out.variants[0]!;
  assert.equal(v.hooks.freeze_frames.length, 1);
  assert.equal(v.title_text, "");
  assert.equal(withVariant(out, "v_hooks").title_bar.text, null);
  assert.deepEqual(v.layout!.pov_cuts, [{ id: "c", at_ms: 0, source_id: "t" }]);
  assert.deepEqual(out.hooks, c.hooks);
});

test("an edit outside what a variant owns is refused, and no edit is no change", () => {
  const c = doc();
  assert.throws(() => edit(c, "v_full", (x) => { x.captions.enabled = !x.captions.enabled; }), /captions/);
  assert.throws(() => edit(c, "v_full", (x) => { x.overlays = x.overlays.filter((o) => o.id !== "k"); }), /overlays other than memes/);
  assert.throws(() => edit(c, "v_full", (x) => { x.audio.loudness.target_lufs = -10; }), /audio tracks/);
  assert.equal(edit(c, "v_full", () => undefined), c);
  assert.throws(() => withVariant(c, "nope"), /no variant/);
});
