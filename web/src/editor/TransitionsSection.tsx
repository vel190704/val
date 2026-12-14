import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api, type LibraryItem } from "../api";
import { useLoad } from "../hooks";
import { Slider } from "./fields";
import { LibraryPicker } from "./LibraryPicker";

type Update = (fn: (c: Composition) => Composition) => void;
/** G3: cinematic presets: a style + length that go together */
const PRESETS: [string, Composition["transition"]["style"], number][] = [
  ["Clean", "cut", 260], ["Punchy", "zoom", 220], ["Comic", "flash", 160], ["Cinematic", "dip", 420], ["Hype", "whip", 260],
];
const STYLES = [["cut", "cut (none)"], ["flash", "white flash"], ["dip", "dip to black"], ["zoom", "zoom blur"], ["whip", "whip pan"]] as const;

/** Transitions at every switch (teaser → clip, into / out of replays and freezes) + intro / outro. */
export function TransitionsSection({ comp, update }: { comp: Composition; update: Update }) {
  const tr = comp.transition;
  const [picking, setPicking] = useState(false);
  const lib = useLoad(() => api.library("sfx"), []);
  const sfxName = (lib.data ?? []).find((i: LibraryItem) => i.id === tr.sfx_asset_id)?.name;
  const set = (patch: Partial<Composition["transition"]>) => update((c) => ((c.transition = { ...c.transition, ...patch }), c));
  const it = comp.intro, o = comp.outro;
  const setIntro = (patch: Partial<Composition["intro"]>) => update((c) => ((c.intro = { ...c.intro, ...patch }), c));
  const setOutro = (patch: Partial<Composition["outro"]>) => update((c) => ((c.outro = { ...c.outro, ...patch }), c));
  return (
    <>
      <h4>Transitions</h4>
      <p className="muted small">At every switch: teaser → clip, into and out of replays and freeze frames.</p>
      <div className="row wrap small">
        presets:
        {PRESETS.map(([name, style, ms]) => (
          <button key={name} className={`link small${tr.style === style && tr.duration_ms === ms ? " active" : ""}`} onClick={() => set({ style, duration_ms: ms })}>{name}</button>
        ))}
      </div>
      <div className="row wrap">
        <select value={tr.style} onChange={(e) => set({ style: e.target.value as typeof tr.style })}>
          {STYLES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        {tr.style !== "cut" && (
          <Slider label="Length" value={tr.duration_ms} min={80} max={800} step={20} onChange={(v) => set({ duration_ms: v })} fmt={(v) => `${v} ms`} />
        )}
      </div>
      <div className="row wrap small">
        sound: {tr.sfx_asset_id ? <b>{sfxName ?? "sfx"}</b> : <span className="muted">none</span>}
        <button className="link small" onClick={() => setPicking((p) => !p)}>{tr.sfx_asset_id ? "change" : "add a whoosh…"}</button>
        {tr.sfx_asset_id && <button className="link small" onClick={() => set({ sfx_asset_id: null })}>remove</button>}
        {tr.sfx_asset_id && (
          <select value={tr.sfx_gain_db} onChange={(e) => set({ sfx_gain_db: parseFloat(e.target.value) })}>
            {[...new Set([-18, -12, -9, -6, -3, 0, 3, tr.sfx_gain_db])].sort((a, b) => a - b).map((v) => <option key={v} value={v}>{v} dB</option>)}
          </select>
        )}
      </div>
      {picking && <LibraryPicker kinds={["sfx"]} onPick={(i) => { set({ sfx_asset_id: i.id }); setPicking(false); lib.reload(); }} />}

      <h4>Intro &amp; outro</h4>
      <p className="muted small">Drawn over the first / last seconds of the gameplay: nothing is added before the action (Shorts lose viewers in the first second).</p>
      <div className="row wrap">
        <label>Intro{" "}
          <select value={it.style} onChange={(e) => setIntro({ style: e.target.value as typeof it.style })}>
            <option value="none">none</option>
            <option value="player_cards">player cards (roster slides in)</option>
            <option value="title_slam">title slam</option>
          </select>
        </label>
        {it.style === "title_slam" && (
          <input placeholder={comp.title_bar.text ?? "text (default: the title)"} value={it.text ?? ""} maxLength={40} onChange={(e) => setIntro({ text: e.target.value || null })} />
        )}
        {it.style !== "none" && (
          <Slider label="Length" value={it.duration_ms} min={800} max={4000} step={100} onChange={(v) => setIntro({ duration_ms: v })} fmt={(v) => `${(v / 1000).toFixed(1)} s`} />
        )}
      </div>
      {it.style === "player_cards" && !comp.roster.players.length && <p className="warn small">Add players in Roster & voices first (names follow the privacy setting).</p>}
      {it.style === "title_slam" && !(it.text || comp.title_bar.text) && <p className="warn small">Type the text (or set a title in Style).</p>}
      <div className="row wrap">
        <label>Outro{" "}
          <select value={o.style} onChange={(e) => setOutro({ style: e.target.value as typeof o.style })}>
            <option value="none">none</option>
            <option value="follow_card">follow card (logo, @handle, a line)</option>
          </select>
        </label>
        {o.style === "follow_card" && <input value={o.text} maxLength={40} onChange={(e) => setOutro({ text: e.target.value })} />}
        {o.style !== "none" && (
          <Slider label="Length" value={o.duration_ms} min={800} max={4000} step={100} onChange={(v) => setOutro({ duration_ms: v })} fmt={(v) => `${(v / 1000).toFixed(1)} s`} />
        )}
      </div>
      {o.style === "follow_card" && !comp.branding.handle && <p className="muted small">Set your @handle in Style (or the brand kit) to show it on the card.</p>}
      {o.style === "follow_card" && comp.hooks.loop_ending.enabled && <p className="muted small">With the loop ending on, the card fades into the first frame as the Short restarts.</p>}
    </>
  );
}
