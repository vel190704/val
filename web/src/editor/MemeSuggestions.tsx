// F5: "Suggest memes" — what each moment looks like (with its evidence) and library memes that fit.
import type { Composition, Meme } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs } from "../api";
import { applyMemeSuggestion, isUsed, memeDismissKey, type MemesResponse, type MemeSuggestion, type MomentMemes } from "./memeChoice";
import { useVariantQuery } from "./variantMode";

type Update = (fn: (c: Composition) => Composition) => void;

export function MemeSuggestions({ comp, update, projectId, flush, seek, place }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>; seek: (clipMs: number) => void;
  place: (c: Composition, m: Meme) => { x: number; y: number } | null;
}) {
  const vq = useVariantQuery();
  const [res, setRes] = useState<MemesResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [sfxOn, setSfxOn] = useState(true);
  const [, bump] = useState(0);
  const run = async () => {
    setBusy(true); setErr(null);
    try { await flush(); setRes(await api.post<MemesResponse>(`/projects/${projectId}/memes/recommend${vq}`, {})); }
    catch (e) { setErr(String(e)); } finally { setBusy(false); }
  };
  const apply = async (s: MemeSuggestion) => {
    await flush();
    await api.post(`/projects/${projectId}/versions`, { label: "before meme suggestion" }).catch(() => undefined);
    update((c) => applyMemeSuggestion(c, s, sfxOn, place));
    api.feedback("meme", "accepted", { emotions: [s.category], asset_id: s.asset_id }, projectId);
  };
  const dismiss = (m: MomentMemes, s: MemeSuggestion) => {
    localStorage.setItem(memeDismissKey(projectId, m, s), "1"); bump((n) => n + 1);
    api.feedback("meme", "rejected", { emotions: [s.category], asset_id: s.asset_id }, projectId);
  };
  const shown = (m: MomentMemes) => m.suggestions.filter((s) => !localStorage.getItem(memeDismissKey(projectId, m, s)));

  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Suggestions</b>
        <span className="muted small">memes from your library that fit what happened (nothing changes until you apply)</span>
        <button disabled={busy} onClick={run}>{busy ? "Looking…" : res ? "Look again" : "Suggest memes"}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {res?.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
      {res && !res.moments.length && <p className="muted small">No moments found in this clip. Scan the clip in the Clip step (evidence) first.</p>}
      {res?.moments.map((m) => (
        <div key={m.moment.key} className="hook-card">
          <div className="hook-row">
            <b className="ellipsis">{m.moment.title}</b>
            <span className="muted small">{fmtMs(m.moment.start_ms)}–{fmtMs(m.moment.end_ms)}</span>
            <button className="link small" onClick={() => seek(m.moment.payoff_ms ?? m.moment.start_ms)}>▶</button>
          </div>
          <ul className="small">
            {[...m.context.categories].sort((a, b) => b.confidence - a.confidence).slice(0, 4).map((c) => (
              <li key={c.category}>
                <b>{c.label}</b> <span className="muted">({Math.round(c.confidence * 100)}%, {c.basis})</span> — {c.reason}
              </li>
            ))}
            {!m.context.categories.length && <li className="muted">Nothing on screen or in the audio says what kind of moment this is.</li>}
          </ul>
          {m.context.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
          {shown(m).map((s, i) => (
            <div key={s.asset_id + i} className="hook-row small">
              <span>{i === 0 ? "★" : "or"}</span>
              <b className="ellipsis">{s.name}</b>
              <span className="muted">{fmtMs(s.start_ms)} · {s.enter}/{s.motion} · fit {Math.round(s.fit * 100)}%</span>
              <span className="muted ellipsis" title={s.reasons.join("\n")}>{s.reasons[0]}</span>
              {s.warnings.map((w) => <span key={w} className="warn" title={w}>⚠</span>)}
              <button className="link small" onClick={() => seek(s.start_ms)}>▶</button>
              {isUsed(comp, s) ? <span className="muted">added</span> : <button className="small" onClick={() => apply(s)}>Apply</button>}
              <button className="link small" onClick={() => dismiss(m, s)}>not this</button>
            </div>
          ))}
          {m.skipped.map((n) => <p key={n} className="muted small">{n}</p>)}
          {Object.keys(m.context.not_detectable).length > 0 && (
            <details className="small muted"><summary>can't tell from the footage</summary>
              <ul>{Object.entries(m.context.not_detectable).map(([k, v]) => <li key={k}>{res.categories[k] ?? k}: {v}</li>)}</ul>
            </details>
          )}
        </div>
      ))}
      {res && res.moments.some((m) => m.suggestions.some((s) => s.sfx)) && (
        <label className="small"><input type="checkbox" checked={sfxOn} onChange={(e) => setSfxOn(e.target.checked)} /> add the matching sound effect for silent memes</label>
      )}
    </div>
  );
}
