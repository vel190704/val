import { povName, type Composition } from "@studio/composition";
import { useState } from "react";
import { addCut, deleteCut, moveCut, segmentsOf, setCutSource, type CutEdit } from "./povCuts";

const COLORS = ["#4a7", "#c84", "#68c", "#b6b"];
const sec = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

/** F4b: switch the picture between recordings mid-clip. Every edit is checked against the
 * schema's rules first (an invalid one is refused with the reason) and is one undo step. */
export function PovCutsSection({ comp, update, playheadMs, seek }: {
  comp: Composition; update: (fn: (c: Composition) => Composition) => void; playheadMs: () => number; seek: (clipMs: number) => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const cuts = comp.layout.pov_cuts;
  const segs = segmentsOf(comp);
  const dur = comp.clip.out_ms - comp.clip.in_ms;
  const color = (sid: string) => COLORS[Math.max(0, comp.sources.findIndex((s) => s.id === sid)) % COLORS.length];
  const run = (e: CutEdit) => {
    if (!e.composition) { setProblem(e.problems.join("; ")); return; }
    setProblem(null);
    const next = e.composition;
    update(() => next);
  };
  const addAtPlayhead = () => {
    const t = playheadMs();
    const here = segs.find((s) => s.start_ms <= t && t < s.end_ms)?.source_id ?? comp.clip.source_id;
    const to = comp.sources.find((s) => s.id !== here);
    if (to) run(addCut(comp, t, to.id));
  };
  const dual = comp.layout.type === "dual_pov";
  return (
    <details className="hook-card" open={cuts.length > 0}>
      <summary>
        <b>POV cuts</b> <span className="muted small">{cuts.length ? `${cuts.length} switch${cuts.length > 1 ? "es" : ""}` : "your POV throughout"} · switch the picture between recordings mid-clip</span>
      </summary>
      {dual && cuts.length > 0 && <p className="warn small">The dual layout shows both POVs, so these cuts are ignored. Pick a single-POV layout to use them.</p>}
      <div style={{ display: "flex", height: 14, borderRadius: 4, overflow: "hidden", margin: "6px 0", opacity: dual ? 0.4 : 1 }}>
        {segs.map((s) => (
          <div key={s.start_ms} title={`${sec(s.start_ms)}–${sec(s.end_ms)}: ${povName(comp, s.source_id)}`} onClick={() => seek(s.start_ms)}
            style={{ width: `${((s.end_ms - s.start_ms) / dur) * 100}%`, background: color(s.source_id), cursor: "pointer", borderRight: "1px solid #111" }} />
        ))}
      </div>
      {segs.map((s) => (
        <div key={`seg-${s.start_ms}`} className="small muted">
          <span style={{ color: color(s.source_id) }}>■</span> {sec(s.start_ms)}–{sec(s.end_ms)} · {povName(comp, s.source_id)}
        </div>
      ))}
      {cuts.map((x) => (
        <div key={x.id} className="hook-row small">
          <span>cut at</span>
          <input type="number" min={0} max={dur / 1000} step={0.1} style={{ width: 70 }} defaultValue={(x.at_ms / 1000).toFixed(1)} key={`${x.id}-${x.at_ms}`}
            onBlur={(e) => { const v = Math.round(Number(e.target.value) * 1000); if (v !== x.at_ms) run(moveCut(comp, x.id, v)); }} />
          <span>s to</span>
          <select value={x.source_id} onChange={(e) => run(setCutSource(comp, x.id, e.target.value))}>
            {comp.sources.map((s) => <option key={s.id} value={s.id}>{povName(comp, s.id)}</option>)}
          </select>
          <button className="link small" title="move this cut to the playhead" onClick={() => run(moveCut(comp, x.id, playheadMs()))}>to playhead</button>
          <button className="link small" onClick={() => seek(x.at_ms)}>go</button>
          <button className="link small" title="remove (a switch back that becomes pointless goes too)" onClick={() => run(deleteCut(comp, x.id))}>✕</button>
        </div>
      ))}
      <div className="hook-row small">
        <button className="secondary small" disabled={comp.sources.length < 2} onClick={addAtPlayhead}>Add cut at playhead</button>
        <span className="muted">pieces at least 2.5 s · the Render step checks HUD, coverage and sync per piece</span>
      </div>
      {problem && <p className="error small">Not changed: {problem}</p>}
    </details>
  );
}
