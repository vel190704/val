import type { Composition, Meme, Sfx } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs, type LibraryItem } from "../api";
import { useLoad } from "../hooks";
import { Slider, TimeInput } from "./fields";
import { LibraryPicker } from "./LibraryPicker";

type Update = (fn: (c: Composition) => Composition) => void;
const uid = (p: string) => `${p}${Math.random().toString(36).slice(2, 8)}`;

/** Memes (images / short videos) and sound effects from the library, placed at clip times. */
export function MemesPanel({ comp, update, playheadMs, seek }: { comp: Composition; update: Update; playheadMs: () => number; seek: (clipMs: number) => void }) {
  const [picking, setPicking] = useState<"meme" | "sfx" | null>(null);
  const lib = useLoad(() => api.library(), []);
  const names: Record<string, string> = Object.fromEntries((lib.data ?? []).map((i) => [i.id, i.name]));
  const clip = comp.clip.out_ms - comp.clip.in_ms;
  const memes = comp.overlays.filter((o): o is Meme => o.type === "meme");
  const sfx = comp.overlays.filter((o): o is Sfx => o.type === "sfx");
  const setOv = (id: string, patch: Record<string, unknown>) =>
    update((c) => ((c.overlays = c.overlays.map((o) => (o.id === id ? ({ ...o, ...patch } as typeof o) : o))), c));
  const remove = (id: string) => update((c) => ((c.overlays = c.overlays.filter((o) => o.id !== id)), c));
  const add = (it: LibraryItem) => {
    const a = Math.max(0, Math.min(clip - 200, playheadMs()));
    const len = it.duration_ms ? Math.min(it.duration_ms, 3000) : 1500;
    lib.reload();
    update((c) => {
      if (it.kind === "sfx")
        c.overlays.push({ id: uid("s"), type: "sfx", asset_id: it.id, path: null, start_ms: a, end_ms: Math.min(clip, a + len), gain_db: 0 });
      else
        c.overlays.push({
          id: uid("m"), type: "meme", asset_id: it.id, path: null, start_ms: a, end_ms: Math.min(clip, a + len),
          x: 0.5, y: 0.35, scale: 0.6, rotation_deg: 0, enter: "pop", muted: !it.has_audio,
        });
      return c;
    });
    setPicking(null);
  };
  const times = (o: Meme | Sfx) => (
    <>
      <TimeInput value={o.start_ms} max={clip - 1} onChange={(v) => setOv(o.id, { start_ms: v })} />
      →
      <TimeInput value={o.end_ms} max={clip} onChange={(v) => setOv(o.id, { end_ms: v })} />
      <button className="link small" onClick={() => seek(o.start_ms)}>▶</button>
    </>
  );

  return (
    <div className="panel-body">
      <h4>Memes</h4>
      {memes.map((m) => (
        <div className="hook-card" key={m.id}>
          <div className="hook-row">
            <b className="ellipsis">{names[m.asset_id ?? ""] ?? "meme"}</b>
            {times(m)}
            <span className="muted small">{fmtMs(m.end_ms - m.start_ms)}</span>
            <button className="link small danger" onClick={() => remove(m.id)}>remove</button>
          </div>
          <div className="grid2">
            <Slider label="x" value={m.x} min={0} max={1} step={0.01} onChange={(v) => setOv(m.id, { x: v })} />
            <Slider label="y" value={m.y} min={0} max={1} step={0.01} onChange={(v) => setOv(m.id, { y: v })} />
            <Slider label="size" value={m.scale} min={0.1} max={1.5} step={0.05} onChange={(v) => setOv(m.id, { scale: v })} />
            <Slider label="tilt" value={m.rotation_deg} min={-45} max={45} step={1} onChange={(v) => setOv(m.id, { rotation_deg: v })} fmt={(v) => `${v}°`} />
            <label>Entrance
              <select value={m.enter} onChange={(e) => setOv(m.id, { enter: e.target.value as Meme["enter"] })}>
                {["pop", "fade", "slide_up", "none"].map((x) => <option key={x}>{x}</option>)}
              </select>
            </label>
            <label><input type="checkbox" checked={!m.muted} onChange={(e) => setOv(m.id, { muted: !e.target.checked })} /> play its sound</label>
          </div>
        </div>
      ))}
      <button className="secondary" onClick={() => setPicking(picking === "meme" ? null : "meme")}>+ Meme at playhead</button>
      {picking === "meme" && <LibraryPicker kinds={["meme_image", "meme_video"]} onPick={add} />}

      <h4>Sound effects</h4>
      {sfx.map((s) => (
        <div className="hook-row" key={s.id}>
          <b className="ellipsis">{names[s.asset_id ?? ""] ?? "sfx"}</b>
          {times(s)}
          <select value={s.gain_db} onChange={(e) => setOv(s.id, { gain_db: parseFloat(e.target.value) })}>
            {[...new Set([-18, -12, -9, -6, -3, 0, 3, 6, s.gain_db])].sort((a, b) => a - b).map((v) => <option key={v} value={v}>{v} dB</option>)}
          </select>
          <button className="link small danger" onClick={() => remove(s.id)}>remove</button>
        </div>
      ))}
      <button className="secondary" onClick={() => setPicking(picking === "sfx" ? null : "sfx")}>+ Sound effect at playhead</button>
      {picking === "sfx" && <LibraryPicker kinds={["sfx"]} onPick={add} />}
      <p className="muted small">Add files in the <a href="#/library">library</a> (with their licence). Renders list credits for everything used.</p>
    </div>
  );
}
