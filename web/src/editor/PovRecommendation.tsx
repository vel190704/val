import { rebaseClip, type Composition } from "@studio/composition";
import { useEffect, useState } from "react";
import { api, fmtMs } from "../api";
import type { Moment, MomentsResponse } from "./moments";
import { applyPovChoice, applySuggestedCuts, CATEGORY_WORDS, cutsApplied, describeChoice, dismissKey, isApplied, type PovRecommendation, type PovReport } from "./povChoice";

const SYNC_WORDS: Record<PovReport["sync"], string> = {
  main: "main recording", sure: "synced", unsure: "sync not sure", manual: "offset set by hand (unverified)", never: "never synced",
};
const pct = (v: number | null) => (v === null ? "–" : `${Math.round(v * 100)}%`);

/** Layout step (F4a): which POV tells this window best, from coverage, sync and HUD evidence.
 * No vision: it can't judge what the picture shows. Apply is one undo step, after a saved
 * version ("before POV recommendation"). */
export function PovRecommendationCard({ projectId, comp, update, flush }: {
  projectId: string; comp: Composition; update: (fn: (c: Composition) => Composition) => void; flush: () => Promise<void>;
}) {
  const [moments, setMoments] = useState<Moment[]>([]);
  const [win, setWin] = useState<string>("clip");
  const [rec, setRec] = useState<PovRecommendation | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const [, rerender] = useState(0);

  useEffect(() => {
    api.get<MomentsResponse>(`/projects/${projectId}/moments`).then((r) => setMoments(r.moments.filter((m) => m.status !== "rejected"))).catch(() => undefined);
  }, [projectId]);

  const ask = async () => {
    setErr(null);
    setBusy(true);
    setNotes([]);
    try {
      const m = moments.find((x) => x.id === win);
      const range = m ? { in_ms: m.override?.in_ms ?? m.clip.in_ms, out_ms: m.override?.out_ms ?? m.clip.out_ms } : {};
      setRec(await api.post<PovRecommendation>(`/projects/${projectId}/pov/recommend`, range));
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const apply = async (layoutOnly: boolean) => {
    if (!rec) return;
    setBusy(true);
    try {
      await flush();
      await api.post(`/projects/${projectId}/versions`, { label: "before POV recommendation" });
      const r = applyPovChoice(comp, rec, layoutOnly, rebaseClip);
      update(() => r.composition);
      setNotes([...r.notes, "Undo with ↶, or restore “before POV recommendation” in versions."]);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const applyCuts = async () => {
    if (!rec) return;
    setBusy(true);
    try {
      await flush();
      await api.post(`/projects/${projectId}/versions`, { label: "before POV recommendation" });
      const r = applySuggestedCuts(comp, rec, rebaseClip);
      update(() => r.composition);
      setNotes([...r.notes, "Undo with ↶, or restore “before POV recommendation” in versions."]);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const dismissed = rec ? localStorage.getItem(dismissKey(projectId, rec)) === "1" : false;
  const sameWindow = rec && rec.window.in_ms === comp.clip.in_ms && rec.window.out_ms === comp.clip.out_ms;

  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>POV recommendation</b>
        <span className="muted small grow">which recording tells it best, from coverage, sync and what the HUD showed (no vision)</span>
        <select value={win} onChange={(e) => { setWin(e.target.value); setRec(null); }}>
          <option value="clip">the current clip</option>
          {moments.map((m) => <option key={m.id} value={m.id}>{fmtMs(m.clip.in_ms)} {m.override?.title || m.title}</option>)}
        </select>
        <button className="secondary small" disabled={busy} onClick={ask}>{busy ? "…" : rec ? "Again" : "Recommend"}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {rec && (
        <>
          <p className={dismissed ? "small muted strike" : "small"}>
            <b>{describeChoice(rec, comp)}</b> · {rec.reasons.join(" · ")}
            {isApplied(comp, rec) && sameWindow && <span className="muted"> · already in place</span>}
          </p>
          {rec.conflicts.map((c) => <p key={c} className="warn small">⚠ conflicting evidence: {c}</p>)}
          <div className="hook-row small">
            <button className="small" disabled={busy || (isApplied(comp, rec) && !!sameWindow)} onClick={() => apply(false)}
              title={sameWindow ? "set the layout" : "set the clip to this window and the layout (one undo step)"}>Apply{sameWindow ? "" : " (clip + layout)"}</button>
            {!sameWindow && <button className="secondary small" disabled={busy || isApplied(comp, rec)} onClick={() => apply(true)}>Apply layout only</button>}
            <button className="link small" onClick={() => { localStorage.setItem(dismissKey(projectId, rec), dismissed ? "0" : "1"); rerender((n) => n + 1); }}>
              {dismissed ? "undismiss" : "dismiss"}</button>
            <button className="link small" onClick={() => setOpen(!open)}>{open ? "hide details" : "details"}</button>
          </div>
          {(rec.cuts?.length ?? 0) > 0 && (
            <div className="small" style={{ margin: "4px 0" }}>
              <b>Suggested POV cuts</b> <span className="muted">(single-POV layout; times on the {sameWindow ? "clip" : "recommended window"})</span>
              {rec.cuts!.map((x) => (
                <div key={`${x.at_ms}-${x.source_id}`} title={x.evidence_ids.length ? `evidence: ${x.evidence_ids.join(", ")}` : undefined}>
                  {(x.at_ms / 1000).toFixed(1)} s → {x.label}{x.gain ? ` · ${x.reason}` : ""}
                </div>
              ))}
              <button className="small" disabled={busy || cutsApplied(comp, rec)} onClick={applyCuts}
                title="saves a version first; one undo step">{cutsApplied(comp, rec) ? "cuts in place" : sameWindow ? "Apply cuts" : "Apply cuts (clip + cuts)"}</button>
            </div>
          )}
          {(rec.cuts?.length ?? 0) === 0 && rec.cut_notes?.[0] && <p className="small muted">POV cuts: {rec.cut_notes[0]}</p>}
          {notes.map((n) => <p key={n} className="small muted">{n}</p>)}
          <p className="small muted">
            window {fmtMs(rec.window.in_ms)}–{fmtMs(rec.window.out_ms)}
            {rec.window.payoff_ms !== null ? ` · key moment ${fmtMs(rec.window.payoff_ms)} (${rec.window.payoff})` : ""}
          </p>
          {rec.povs.map((p) => (
            <div key={p.source_id} className="small">
              <div className="hook-row">
                <b>{p.label}</b>
                <span className="grow muted">
                  covers {pct(p.coverage.fraction)}{p.coverage.key !== null ? `, key ${pct(p.coverage.key)}` : ""} · {SYNC_WORDS[p.sync]}{p.analysed ? "" : " · HUD not read"}
                </span>
                <span title="usefulness for this window (not event confidence, not entertainment)">useful {p.usefulness.score}</span>
              </div>
              <CoverageBar p={p} rec={rec} />
              {p.coverage.gaps.map((g) => <div key={g} className="warn">{p.label} {g}</div>)}
              {open && (
                <div style={{ marginLeft: 16 }}>
                  {p.usefulness.factors.map((f) => <div key={f.factor}>+{f.points} of {f.max} · {f.note}</div>)}
                  {p.usefulness.unknown.map((u) => <div key={u} className="muted">{u}</div>)}
                  <div className="muted">sync: {p.sync_note}</div>
                  {(Object.keys(CATEGORY_WORDS) as (keyof PovReport["evidence"])[]).map((k) => p.evidence[k].length > 0 && (
                    <div key={k} className="muted">{CATEGORY_WORDS[k]}: {p.evidence[k].map((r) => `${fmtMs(r.main_ms)} ${r.text} (${Math.round(r.confidence * 100)}%)`).join("; ")}</div>
                  ))}
                </div>
              )}
            </div>
          ))}
          {open && rec.blocked.map((b) => <p key={b} className="small muted">not recommended: {b}</p>)}
          {open && rec.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
          {open && (rec.cut_notes ?? []).slice((rec.cuts?.length ?? 0) === 0 ? 1 : 0).map((n) => <p key={n} className="small muted">POV cuts: {n}</p>)}
        </>
      )}
    </div>
  );
}

/** The window as a bar: covered part filled, key moment marked. */
function CoverageBar({ p, rec }: { p: PovReport; rec: PovRecommendation }) {
  const { in_ms: a, out_ms: b } = rec.window;
  const x = (t: number) => `${((t - a) / (b - a)) * 100}%`;
  const cov = p.coverage.covered;
  return (
    <div style={{ position: "relative", height: 8, background: "var(--panel-2, #333)", borderRadius: 4, margin: "2px 0 4px" }}>
      {cov && <div style={{ position: "absolute", left: x(cov[0]), width: `calc(${x(cov[1])} - ${x(cov[0])})`, top: 0, bottom: 0, background: "#4a9", borderRadius: 4 }} />}
      {rec.window.payoff_ms !== null && <div title="key moment" style={{ position: "absolute", left: x(rec.window.key[0]), width: `calc(${x(rec.window.key[1])} - ${x(rec.window.key[0])})`, top: -2, bottom: -2, border: "1px solid #fc3" }} />}
    </div>
  );
}
