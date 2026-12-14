// F7: proposals — per strong moment, the whole edit (story, POV, memes, audio, transition, title)
// with evidence, confidence and what's uncertain; tick what to keep, apply as one undo step.
import { crosshairs, type Composition, type SrcInfo } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs } from "../api";
import { useLoad } from "../hooks";
import { memePlacer } from "./MemesPanel";
import { applyProposal, blockedBy, type Proposal, type ProposalsResponse } from "./proposalChoice";

type Update = (fn: (c: Composition) => Composition) => void;
const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)}%`);

export function ProposalsPanel({ comp, update, projectId, flush, seek, hud }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>;
  seek: (clipMs: number) => void; hud: { mainSrc: SrcInfo | null; secondSrc: SrcInfo | null };
}) {
  const [res, setRes] = useState<ProposalsResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [picked, setPicked] = useState<Record<string, Set<string>>>({});
  const lib = useLoad(() => api.library(), []);
  const run = async () => {
    setBusy(true); setMsg(null);
    try {
      await flush();
      const r = await api.post<ProposalsResponse>(`/projects/${projectId}/proposals`, {});
      setRes(r);
      setPicked(Object.fromEntries(r.proposals.map((p) => [p.moment_key, new Set(p.items.filter((i) => i.default_on !== false && (i.kind !== "music" || !comp.audio.music)).map((i) => i.id))])));
    } catch (e) { setMsg(String(e)); } finally { setBusy(false); }
  };
  const toggle = (k: string, id: string) =>
    setPicked((s) => { const n = new Set(s[k]); if (n.has(id)) n.delete(id); else n.add(id); return { ...s, [k]: n }; });
  const apply = async (p: Proposal) => {
    const sel = picked[p.moment_key] ?? new Set<string>();
    const music = p.items.find((i) => i.kind === "music" && sel.has(i.id));
    if (music && comp.audio.music && !window.confirm(`Replace your music with ${music.title.replace("Music: ", "")}?`)) return;
    try {
      await flush();
      await api.post(`/projects/${projectId}/versions`, { label: "before proposal" }).catch(() => undefined);
      const { place } = memePlacer(comp, hud, lib.data ?? []);
      const box = crosshairs(comp, { mainSrc: hud.mainSrc, secondSrc: hud.secondSrc })[0];
      const aim = box ? { x: +((box.x + box.w / 2) / 1080).toFixed(3), y: +((box.y + box.h / 2) / 1920).toFixed(3) } : null;
      const r = applyProposal(comp, p, sel, place, aim);
      update(() => r.comp);
      setMsg(`Applied ${sel.size} item(s)${r.notes.length ? `: ${r.notes.join("; ")}` : ""}. Undo reverts all of it.`);
    } catch (e) { setMsg(String(e)); }
  };

  return (
    <div className="panel-body">
      <h4>Proposals</h4>
      <p className="muted small">Built on this computer from what was detected (HUD, comms, transcript); nothing is sent anywhere. Each part says why; tick what to keep.</p>
      <button disabled={busy} onClick={run}>{busy ? "Building…" : res ? "Rebuild" : "Propose edits"}</button>
      {msg && <p className="small">{msg}</p>}
      {res?.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
      {res?.proposals.map((p) => {
        const sel = picked[p.moment_key] ?? new Set<string>();
        return (
          <div key={p.moment_key} className="hook-card">
            <div className="hook-row">
              <b className="ellipsis">{p.title}</b>
              <span className="muted small">{fmtMs(p.in_ms)}–{fmtMs(p.out_ms)} · {p.mood ?? "no clear mood"} · event {pct(p.event_confidence)} · entertainment {pct(p.entertainment)}</span>
            </div>
            {p.summary.map((x, i) => <p key={i} className="small" title={x.evidence_ids.join(", ")}>{x.text}</p>)}
            <details className="small"><summary>evidence ({p.evidence.length})</summary>
              <ul>{p.evidence.map((e) => <li key={e.id}>{fmtMs(e.main_ms)} · {e.type}/{e.kind} · {pct(e.confidence)}{e.raw?.length ? ` · “${e.raw[0]}”` : ""}</li>)}</ul>
            </details>
            {p.items.map((it) => {
              const why = blockedBy(p, comp, sel, it);
              return (
                <div key={it.id} className="hook-row small" title={[...it.reasons, ...(it.evidence_ids.length ? [`evidence: ${it.evidence_ids.join(", ")}`] : [])].join("\n")}>
                  <input type="checkbox" checked={sel.has(it.id)} onChange={() => toggle(p.moment_key, it.id)} />
                  <b className="ellipsis">{it.title}</b>
                  <span className="muted ellipsis">{it.reasons[0]}</span>
                  {it.warnings.map((w) => <span key={w} className="muted ellipsis" title={w}>⚠ {w}</span>)}
                  {sel.has(it.id) && why && <span className="warn">{why}</span>}
                  {typeof (it.data.suggestion as { start_ms?: number } | undefined)?.start_ms === "number" && !it.needs_clip && (
                    <button className="link small" onClick={() => seek((it.data.suggestion as { start_ms: number }).start_ms)}>▶</button>
                  )}
                </div>
              );
            })}
            <p className="small muted">Captions: {p.captions.note}</p>
            {p.uncertainty.length > 0 && (
              <details className="small muted"><summary>uncertain / missing ({p.uncertainty.length})</summary>
                <ul>{p.uncertainty.map((u) => <li key={u}>{u}</li>)}</ul>
              </details>
            )}
            <button disabled={!sel.size || [...sel].some((id) => { const it = p.items.find((i) => i.id === id); return !it || !!blockedBy(p, comp, sel, it); })} onClick={() => apply(p)}>
              Apply {sel.size} item{sel.size === 1 ? "" : "s"}
            </button>
          </div>
        );
      })}
    </div>
  );
}
