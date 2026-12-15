import { beatGridOut, buildEditList, snapMusicOffset, snapZoomPunches, unmapTime, type Composition, type Music } from "@studio/composition";
import { useState } from "react";
import { api, type LibraryItem } from "../api";
import { useLoad } from "../hooks";
import { Slider } from "./fields";
import { addDropAt, removeDrop, setDrop, setFades, setMusicEnd, setMusicStart } from "./musicTiming";
import { useVariantQuery } from "./variantMode";

type Update = (fn: (c: Composition) => Composition) => void;
const MOODS = ["calm", "medium", "hype"] as const;

interface Analysis { bpm: number; beat_offset_ms: number; energy: number; mood: string; sure: boolean }

export const musicMeta = (it: LibraryItem) =>
  it.bpm == null ? "beat not analysed" : it.bpm === 0 ? "no steady beat" : `≈${Math.round(it.bpm)} BPM · ${it.mood_auto ?? "?"}${it.beats_sure ? "" : " (unsure)"}`;

/** Music: pick from the library (tempo + mood shown), find its beat, line beats up with moments. */
export function MusicSection({ comp, update, projectId, flush, playheadOutMs, addFile }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>;
  playheadOutMs: () => number; addFile: () => void;
}) {
  const vq = useVariantQuery();
  const [picking, setPicking] = useState(false);
  const [mood, setMood] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const lib = useLoad(() => api.library("music"), []);
  const m = comp.audio.music;
  const item = (lib.data ?? []).find((i) => i.id === m?.asset_id);
  const el = buildEditList(comp.hooks, comp.clip.out_ms - comp.clip.in_ms);
  const grid = m ? beatGridOut(m, m, el) : null;
  const setMusic = (patch: Partial<Music>) => update((c) => (c.audio.music && Object.assign(c.audio.music, patch), c));

  const pick = (it: LibraryItem) => {
    setPicking(false);
    setMsg(null);
    update((c) => {
      c.audio.music = {
        asset_id: it.id, path: null, start_ms: 0, source_offset_ms: 0, loop: true, fade_in_ms: 500, fade_out_ms: 1500,
        licence_note: [it.licence, it.attribution].filter(Boolean).join(" · ") || null, bpm: it.bpm || null, beat_offset_ms: it.bpm ? it.beat_offset_ms ?? 0 : null, drops: c.audio.music?.drops ?? [],
        end_ms: c.audio.music?.end_ms ?? null,
      };
      return c;
    });
  };
  const analyse = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await flush();
      const a = await api.post<Analysis>(`/projects/${projectId}/music/analyse${vq}`, {});
      if (!a.bpm) setMsg("No steady beat found in this music.");
      else setMsg(`≈${Math.round(a.bpm)} BPM, energy ${a.mood}${a.sure ? "" : " — unsure: check by ear"}.`);
      setMusic({ bpm: a.bpm || null, beat_offset_ms: a.bpm ? a.beat_offset_ms : null });
      lib.reload();
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const beatOnPlayhead = () => {
    if (!m) return;
    const t = playheadOutMs();
    const off = snapMusicOffset(m, m, el, t);
    setMusic({ source_offset_ms: off });
    setMsg(`A beat now lands at ${(t / 1000).toFixed(2)} s (music starts ${(off / 1000).toFixed(2)} s in).`);
  };
  const snapZooms = () => {
    if (!grid) return;
    let moved = 0;
    update((c) => {
      const before = c.overlays.map((o) => o.start_ms);
      c.overlays = snapZoomPunches(c, el, grid);
      moved = c.overlays.filter((o, i) => o.start_ms !== before[i]).length;
      return c;
    });
    setMsg(moved ? `Moved ${moved} zoom punch${moved > 1 ? "es" : ""} onto the beat.` : "No zoom punch was within 0.25 s of a beat.");
  };
  const zooms = comp.overlays.filter((o) => o.type === "zoom_punch").length;
  /** D-068: a timing edit (one undo step); a choice that can't be valid says why instead */
  const timing = (fn: (c: Composition) => Composition) => {
    try { fn(comp); setMsg(null); update(fn); } catch (e) { setMsg((e as Error).message); }
  };
  const playheadClip = () => unmapTime(el, playheadOutMs());
  const clipMs = comp.clip.out_ms - comp.clip.in_ms;
  const sec = (ms: number) => (ms / 1000).toFixed(2);
  const num = (ms: number, on: (ms: number) => void) => (
    <input type="number" step={0.1} min={0} max={clipMs / 1000} value={sec(ms)} style={{ width: 70 }}
      onChange={(e) => { const v = parseFloat(e.target.value); if (Number.isFinite(v)) on(Math.round(v * 1000)); }} />
  );
  const shown = (lib.data ?? []).filter((i) => !mood || i.mood_auto === mood || i.tags.includes(mood));

  return (
    <>
      <h4>Music</h4>
      {m ? (
        <div className="hook-card">
          <div className="row wrap">
            <b className="ellipsis">{item?.name ?? "music file"}</b>
            <span className="muted small">{m.bpm ? `≈${Math.round(m.bpm)} BPM` : "beat unknown"}</span>
            <label><input type="checkbox" checked={m.loop} onChange={(e) => setMusic({ loop: e.target.checked })} /> loop</label>
            <button className="link small" onClick={() => update((c) => ((c.audio.music = null), c))}>remove</button>
          </div>
          {(m.licence_note || item) && <p className="muted small">licence: {m.licence_note ?? [item?.licence, item?.attribution].filter(Boolean).join(" · ")}</p>}
          <div className="row wrap small">
            <span title="where the music starts in the Short (clip time)">Starts in the Short at {num(m.start_ms, (t) => timing((c) => setMusicStart(c, t)))} s</span>
            <button className="link small" onClick={() => timing((c) => setMusicStart(c, playheadClip()))}>at the playhead</button>
            <span title="where the music stops in the Short (clip time); its fade-out ends there">
              Stops{" "}
              <select value={m.end_ms == null ? "end" : "at"} onChange={(e) => timing((c) => setMusicEnd(c, e.target.value === "end" ? null : Math.min(clipMs, Math.max(m.start_ms + 1000, playheadClip()))))}>
                <option value="end">at the end of the Short</option>
                <option value="at">at…</option>
              </select>
              {m.end_ms != null && <> {num(m.end_ms, (t) => timing((c) => setMusicEnd(c, t)))} s</>}
            </span>
            <button className="link small" onClick={() => timing((c) => setMusicEnd(c, playheadClip()))}>stop at the playhead</button>
          </div>
          <Slider label="Start into the music file" value={m.source_offset_ms / 1000} min={0} max={Math.max(30, Math.ceil(m.source_offset_ms / 1000))} step={0.01}
            onChange={(v) => setMusic({ source_offset_ms: Math.round(v * 1000) })} fmt={(v) => `${v.toFixed(2)} s`} />
          <div className="row wrap">
            <button className="secondary small" disabled={busy} onClick={analyse}>{busy ? "listening…" : m.bpm ? "find the beat again" : "find the beat"}</button>
            <button className="secondary small" disabled={!grid} onClick={beatOnPlayhead}
              title="shifts where the music starts (less than one beat) so a beat hits the moment under the playhead: put the playhead on the kill / punchline first">
              beat on the playhead
            </button>
            <button className="secondary small" disabled={!grid || !zooms} onClick={snapZooms} title="moves zoom punches that are within 0.25 s of a beat onto it">
              snap zoom punches to the beat
            </button>
          </div>
          <Slider label="Fade in" value={m.fade_in_ms / 1000} min={0} max={5} step={0.1}
            onChange={(v) => timing((c) => setFades(c, v * 1000, null))} fmt={(v) => `${v.toFixed(1)} s`} />
          <Slider label={m.end_ms == null ? "Fade out (to the end)" : "Fade out (to where it stops)"} value={m.fade_out_ms / 1000} min={0} max={5} step={0.1}
            onChange={(v) => timing((c) => setFades(c, null, v * 1000))} fmt={(v) => `${v.toFixed(1)} s`} />
          <div className="small">
            <b>Silences</b> <span className="muted">(the music drops out here, clip time)</span>{" "}
            <button className="link small" onClick={() => timing((c) => addDropAt(c, playheadClip()))}>+ 0.5 s at the playhead</button>
            {m.drops.map((d, i) => (
              <div key={`${i}-${d.start_ms}`} className="row">
                {num(d.start_ms, (t) => timing((c) => setDrop(c, i, t, d.end_ms)))} – {num(d.end_ms, (t) => timing((c) => setDrop(c, i, d.start_ms, t)))} s
                <button className="link small danger" onClick={() => timing((c) => removeDrop(c, i))}>remove</button>
              </div>
            ))}
          </div>
          {m.loop && grid && <p className="muted small">After the music loops, its beat can drift from the grid (the loop point is rarely on a beat).</p>}
        </div>
      ) : null}
      {msg && <p className="small">{msg}</p>}
      <div className="row wrap">
        <button className="secondary" onClick={() => setPicking((p) => !p)}>{m ? "Change music…" : "Music from the library…"}</button>
        <button className="link small" onClick={addFile}>or a file from your folder</button>
      </div>
      {picking && (
        <>
          <div className="row small">
            mood:
            {[null, ...MOODS].map((x) => (
              <button key={x ?? "any"} className={`link small${mood === x ? " on" : ""}`} onClick={() => setMood(x)}>{x ?? "any"}</button>
            ))}
            <span className="muted">(energy is estimated from tempo and how hard it hits; your own tags count too)</span>
          </div>
          <ul className="small">
            {shown.map((i) => (
              <li key={i.id}>
                <button className="link" onClick={() => pick(i)}>{i.name}</button> <span className="muted">{musicMeta(i)}{i.tags.length ? ` · ${i.tags.join(", ")}` : ""}</span>
              </li>
            ))}
            {lib.data && !shown.length && <li className="muted">No music{mood ? ` tagged or estimated "${mood}"` : ""} in the library.</li>}
          </ul>
          <p className="muted small">Add music in the <a href="#/library">library</a> (with its licence); its beat is found when it's added.</p>
        </>
      )}
    </>
  );
}
