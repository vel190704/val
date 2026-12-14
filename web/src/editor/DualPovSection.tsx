import type { Composition, CropParams } from "@studio/composition";
import { useState } from "react";
import { api, type Job } from "../api";
import { useJob, useLoad } from "../hooks";
import { Slider } from "./fields";
import { FilePicker } from "./FilePicker";
import { OffsetControl } from "./OffsetControl";

type Update = (fn: (c: Composition) => Composition) => void;
const VIDEO_EXTS = [".mkv", ".mp4", ".mov", ".webm"];

function CropSliders({ label, crop, set }: { label: string; crop: CropParams; set: (p: Partial<CropParams>) => void }) {
  return (
    <details className="hook-card">
      <summary className="hook-row"><b>{label}</b><span className="muted small">framing</span></summary>
      <Slider label="Centre X" value={crop.center_x} min={0} max={1} step={0.01} onChange={(v) => set({ center_x: v })} />
      <Slider label="Centre Y" value={crop.center_y} min={0} max={1} step={0.01} onChange={(v) => set({ center_y: v })} />
      <Slider label="Zoom" value={crop.zoom} min={1} max={4} step={0.05} onChange={(v) => set({ zoom: v })} fmt={(v) => `${v.toFixed(2)}×`} />
    </details>
  );
}

/** Layout → "Two POVs": pick the teammate recording, sync it, arrange both on the canvas. */
export function DualPovSection({ comp, update, projectId, flush }: { comp: Composition; update: Update; projectId: string; flush: () => Promise<void> }) {
  const media = useLoad(() => api.media(projectId), [projectId]);
  const [picking, setPicking] = useState(false);
  const [pending, setPending] = useState<{ jobId: string; mediaId: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const D = comp.layout.dual;
  const mainIds = new Set(comp.sources.filter((s) => s.role === "my_pov").map((s) => s.media_id));
  const others = (media.data ?? []).filter((m) => m.kind === "video" && m.status === "ready" && !mainIds.has(m.id));
  const second = comp.sources.find((s) => s.id === D.second_source_id);

  const chooseMedia = (mediaId: string) =>
    update((c) => {
      let src = c.sources.find((s) => s.media_id === mediaId && s.role === "teammate_pov");
      if (!src) {
        src = { id: `pov_${mediaId.slice(0, 8)}`, media_id: mediaId, path: null, role: "teammate_pov", sync_offset_ms: 0, audio_tracks: [],
          cleanup: { trim: { left: 0, top: 0, right: 0, bottom: 0 }, cut_band: null } };
        c.sources.push(src);
      }
      c.layout.dual.second_source_id = src.id;
      return c;
    });

  useJob(pending?.jobId, (j: Job) => {
    media.reload();
    if (j.status === "succeeded" && pending) chooseMedia(pending.mediaId);
    else if (j.status === "failed") setErr(j.error);
    setPending(null);
  });

  const set = (fn: (d: Composition["layout"]["dual"]) => void) => update((c) => (fn(c.layout.dual), c));

  return (
    <>
      <h4>Teammate POV</h4>
      <div className="row wrap">
        <select value={second?.media_id ?? ""} onChange={(e) => e.target.value && chooseMedia(e.target.value)}>
          <option value="">{others.length ? "choose a recording…" : "no other recording yet"}</option>
          {others.map((m) => <option key={m.id} value={m.id}>{m.original_filename}</option>)}
        </select>
        <button className="secondary small" onClick={() => setPicking((p) => !p)}>+ add recording</button>
      </div>
      {picking && (
        <FilePicker exts={VIDEO_EXTS} onPick={async (path) => {
          setErr(null);
          try {
            const m = await api.addLocalKind(projectId, path, "video");
            setPending({ jobId: m.job.id, mediaId: m.id });
            setPicking(false);
          } catch (e) {
            setErr(String((e as Error).message));
          }
        }} />
      )}
      {pending && <p className="small muted">ingesting the teammate recording (proxy + probe)…</p>}
      {err && <p className="error">{err}</p>}
      {second && (
        <OffsetControl value={second.sync_offset_ms} projectId={projectId} flush={flush} target={{ source_id: second.id }} replayClock
          onChange={(v) => update((c) => ((c.sources.find((s) => s.id === second.id)!.sync_offset_ms = v), c))} />
      )}
      {!second && <p className="small muted">Until a teammate recording is chosen, the render shows only your POV.</p>}

      <h4>Arrangement</h4>
      <div className="row">
        {(["top_bottom", "pip"] as const).map((a) => (
          <label key={a} className="radio">
            <input type="radio" checked={D.arrangement === a} onChange={() => set((d) => (d.arrangement = a))} />
            {a === "top_bottom" ? "Stacked (top / bottom)" : "Picture-in-picture"}
          </label>
        ))}
      </div>
      <label className="small"><input type="checkbox" checked={D.swap} onChange={(e) => set((d) => (d.swap = e.target.checked))} />
        {D.arrangement === "top_bottom" ? " teammate on top" : " teammate full screen, me in the inset"}</label>
      {D.arrangement === "top_bottom" ? (
        <>
          <Slider label="Top share" value={D.split} min={0.25} max={0.75} step={0.01} onChange={(v) => set((d) => (d.split = v))} fmt={(v) => `${Math.round(v * 100)}%`} />
          <Slider label="Separator" value={D.separator_px} min={0} max={24} step={1} onChange={(v) => set((d) => (d.separator_px = v))} fmt={(v) => (v ? `${v}px` : "none")} />
          {D.separator_px > 0 && <label className="row small">separator colour <input type="color" value={D.separator_color.slice(0, 7)} onChange={(e) => set((d) => (d.separator_color = e.target.value.toUpperCase()))} /></label>}
        </>
      ) : (
        <>
          <Slider label="Inset x" value={D.pip.x} min={0} max={1} step={0.01} onChange={(v) => set((d) => (d.pip.x = v))} />
          <Slider label="Inset y" value={D.pip.y} min={0} max={1} step={0.01} onChange={(v) => set((d) => (d.pip.y = v))} />
          <Slider label="Inset width" value={D.pip.w} min={0.15} max={0.9} step={0.01} onChange={(v) => set((d) => (d.pip.w = v))} />
          <Slider label="Border" value={D.pip.border_px} min={0} max={20} step={1} onChange={(v) => set((d) => (d.pip.border_px = v))} fmt={(v) => `${v}px`} />
          <label className="row small">border colour <input type="color" value={D.pip.border_color.slice(0, 7)} onChange={(e) => set((d) => (d.pip.border_color = e.target.value.toUpperCase()))} /></label>
          <Slider label="Rounded corners" value={D.pip.radius_px} min={0} max={120} step={2} onChange={(v) => set((d) => (d.pip.radius_px = v))} fmt={(v) => (v ? `${v}px` : "square")} />
        </>
      )}
      <PovLabelControls comp={comp} set={set} />
      <CropSliders label="My POV" crop={D.main_crop} set={(p) => set((d) => (d.main_crop = { ...d.main_crop, ...p }))} />
      <CropSliders label="Teammate POV" crop={D.second_crop} set={(p) => set((d) => (d.second_crop = { ...d.second_crop, ...p }))} />
    </>
  );
}

/** A name tag on each POV: a roster player (agent portrait + name) and/or a short text. */
function PovLabelControls({ comp, set }: { comp: Composition; set: (fn: (d: Composition["layout"]["dual"]) => void) => void }) {
  const L = comp.layout.dual.labels;
  const players = comp.roster.players;
  const row = (who: "main" | "second", title: string) => {
    const pid = who === "main" ? L.main_player_id : L.second_player_id;
    const text = (who === "main" ? L.main_text : L.second_text) ?? "";
    return (
      <div className="row wrap small" key={who}>
        <b style={{ minWidth: 90 }}>{title}</b>
        <select value={pid ?? ""} onChange={(e) => set((d) => { d.labels[who === "main" ? "main_player_id" : "second_player_id"] = e.target.value || null; })}>
          <option value="">{players.length ? "player…" : "no roster yet"}</option>
          {players.map((p) => <option key={p.player_id} value={p.player_id}>{p.username} ({p.agent_id})</option>)}
        </select>
        <input placeholder="or text, e.g. Me" maxLength={40} value={text} style={{ width: 140 }}
          onChange={(e) => set((d) => { d.labels[who === "main" ? "main_text" : "second_text"] = e.target.value || null; })} />
      </div>
    );
  };
  return (
    <details className="hook-card" open={L.enabled}>
      <summary className="hook-row">
        <label><input type="checkbox" checked={L.enabled} onChange={(e) => set((d) => { d.labels.enabled = e.target.checked; })} /> <b>POV name tags</b></label>
        <span className="muted small">agent portrait + name on each POV</span>
      </summary>
      {row("main", "My POV")}
      {row("second", "Teammate")}
      <p className="small muted">Names follow <i>Hide players who aren't friends</i>. Text replaces the name. Add players in <b>Roster &amp; voices</b>.</p>
    </details>
  );
}
