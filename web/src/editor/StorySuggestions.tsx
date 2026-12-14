// G1: "Suggest a story" — for the strongest moments: clip, sections, hooks, and why each was chosen.
import { describeNote, type Composition } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs } from "../api";
import { applyStory, hooksNeedClip, PART_LABEL, partsOf, type StoryPart, type StoryPlan, type StoryResponse } from "./storyChoice";

type Update = (fn: (c: Composition) => Composition) => void;

export function StorySuggestions({ comp, update, projectId, flush }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>;
}) {
  const [res, setRes] = useState<StoryResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [picked, setPicked] = useState<Record<string, Set<StoryPart>>>({});
  const run = async () => {
    setBusy(true); setMsg(null);
    try {
      await flush();
      const r = await api.post<StoryResponse>(`/projects/${projectId}/story/suggest`, {});
      setRes(r);
      setPicked(Object.fromEntries(r.plans.map((p) => [p.moment_key, new Set(partsOf(p, comp))])));
    } catch (e) { setMsg(String(e)); } finally { setBusy(false); }
  };
  const toggle = (k: string, part: StoryPart) =>
    setPicked((s) => { const n = new Set(s[k]); if (n.has(part)) n.delete(part); else n.add(part); return { ...s, [k]: n }; });
  const apply = async (p: StoryPlan) => {
    const parts = picked[p.moment_key] ?? new Set<StoryPart>();
    await flush();
    await api.post(`/projects/${projectId}/versions`, { label: "before story suggestion" }).catch(() => undefined);
    const r = applyStory(comp, p, parts);
    update(() => r.comp);
    const emph = p.decisions.find((d) => ["cold_open", "freeze", "replay", "slow_motion"].includes(d.what) && d.decision !== "none")?.what ?? "none";
    api.feedback("story", "accepted", { emphasis: emph, parts: [...parts] }, projectId);
    setMsg(r.notes.length ? `Applied. Moved with the clip: ${r.notes.map(describeNote).join("; ")}` : "Applied (undo reverts it in one step).");
  };

  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Story</b>
        <span className="muted small">hook → context → payoff → reaction, built from the evidence; pick what to keep</span>
        <button disabled={busy} onClick={run}>{busy ? "Thinking…" : res ? "Again" : "Suggest a story"}</button>
      </div>
      {msg && <p className="small">{msg}</p>}
      {res?.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
      {res?.plans.map((p) => {
        const parts = partsOf(p, comp);
        const sel = picked[p.moment_key] ?? new Set<StoryPart>();
        const blocked = hooksNeedClip(p, comp, sel);
        return (
          <div key={p.moment_key} className="hook-card">
            <div className="hook-row">
              <b className="ellipsis">{p.title}</b>
              <span className="muted small">{fmtMs(p.in_ms)}–{fmtMs(p.out_ms)} · {p.mood ?? "no clear mood"} · ≈{fmtMs(p.duration_ms)} (best {p.target_s[0]}–{p.target_s[1]} s)</span>
            </div>
            <div className="small">
              {p.sections.map((s, i) => (
                <span key={i} className={s.basis === "evidence" ? "" : "muted"} title={`${s.reason}${s.evidence_ids.length ? `\nevidence: ${s.evidence_ids.join(", ")}` : ""}`}>
                  {i ? " → " : ""}{s.section} {fmtMs(s.start_ms)}
                </span>
              ))}
            </div>
            <ul className="small">
              {p.decisions.map((d, i) => (
                <li key={i} title={d.evidence_ids.join(", ")}>
                  <b>{d.what.replace("_", " ")}</b>: {d.decision} <span className="muted">— {d.reason}{d.basis === "heuristic" ? " (rule of thumb)" : ""}</span>
                </li>
              ))}
            </ul>
            {p.missing.map((m) => <p key={m} className="muted small">not in the footage: {m}</p>)}
            {parts.length ? (
              <div className="hook-row small">
                {parts.map((x) => (
                  <label key={x}><input type="checkbox" checked={sel.has(x)} onChange={() => toggle(p.moment_key, x)} /> {PART_LABEL[x]}</label>
                ))}
                <button className="small" disabled={!sel.size || blocked} title={blocked ? "the hooks are timed for the suggested clip" : ""} onClick={() => apply(p)}>Apply</button>
              </div>
            ) : <p className="muted small">Nothing to change: the Short already matches this plan.</p>}
            {blocked && <p className="muted small">The hooks are timed for the suggested clip: tick “clip” too.</p>}
            {res.has_hooks && sel.size > 0 && <p className="muted small">Ticked kinds replace your hooks of that kind (a version is saved first).</p>}
          </div>
        );
      })}
    </div>
  );
}
