import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

interface Idea { text: string; basis: string; reasons: string[]; evidence_ids: string[]; duplicates?: { where: string; title: string }[] }
interface Sugg {
  titles: Idea[]; description: string; hashtags: string[]; tags: string[]; agents: string[];
  checks: { level: "error" | "warning"; text: string }[]; duplicates: { where: string; title: string; similarity: number }[];
}
type Update = (fn: (c: Composition) => Composition) => void;

const BASIS: Record<string, string> = { banner: "seen on screen", quote: "said", title_bar: "your title", agent: "roster", neutral: "neutral", ai: "Claude" };

/** H3: title ideas (each says what it rests on), description, hashtags + agent tags, licence and
 * duplicate-title checks. "Ask Claude" sends the same facts as text, on click only. */
export function PackagingSuggestions({ projectId, comp, update }: { projectId: string; comp: Composition; update: Update }) {
  const sg = useLoad(() => api.get<Sugg>(`/projects/${projectId}/publish/suggestions`),
    [projectId, comp.publish.title, comp.publish.description, comp.title_bar.text, comp.roster.players.length, comp.captions.segments.length]);
  const [ai, setAi] = useState<Idea[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = (patch: Partial<Composition["publish"]>) => update((c) => ((c.publish = { ...c.publish, ...patch }), c));
  const s = sg.data;
  if (!s) return null;
  const ideas = [...s.titles, ...(ai ?? [])];
  return (
    <div className="small">
      <p><b>Title ideas</b> <span className="muted">only what was seen or said; click to use</span></p>
      <div className="row wrap">
        {ideas.map((t) => (
          <button key={t.basis + t.text} className={`secondary small ${comp.publish.title === t.text ? "on" : ""}`}
            title={[...t.reasons, ...(t.duplicates ?? []).map((d) => `reads like “${d.title}” (${d.where})`)].join("\n")}
            onClick={() => set({ title: t.text })}>
            {t.text} <span className="muted">· {BASIS[t.basis] ?? t.basis}{t.duplicates?.length ? " · ⚠ similar" : ""}</span>
          </button>
        ))}
        <button className="link small" disabled={busy} title="sends the observed facts, captioned lines, agents and your title text to the Claude API (no video, no frames)" onClick={async () => {
          setBusy(true); setErr(null);
          try { setAi((await api.post<{ titles: Idea[] }>(`/projects/${projectId}/publish/ai-titles`)).titles); }
          catch (e) { setErr((e as Error).message); }
          setBusy(false);
        }}>{busy ? "asking…" : "ask Claude for more"}</button>
      </div>
      <div className="row wrap">
        <span className="muted">Hashtags: {s.hashtags.join(" ")}</span>
        <button className="link small" onClick={() => set({ description: s.description })}>use the suggested description</button>
        <button className="link small" onClick={() => set({ tags: s.tags })}>use the suggested tags{s.agents.length ? ` (with ${s.agents.join(", ")})` : ""}</button>
      </div>
      {s.checks.length > 0 && (
        <ul className="checks">
          {s.checks.map((c) => <li key={c.text} className={c.level === "error" ? "error" : "warn"}>{c.level === "error" ? "✗" : "⚠"} {c.text}</li>)}
        </ul>
      )}
      {err && <p className="error">{err}</p>}
    </div>
  );
}
