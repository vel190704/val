import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api, type Job } from "../api";
import { useJob } from "../hooks";

interface Proposal { summary: string; patch: unknown[]; uncertain: string[]; changes: string[]; attempts: number; base_hash: string }

const IDEAS = [
  ["tighten captions", "Tighten the captions: shorter lines, emphasise the punchline words."],
  ["freeze + replay", "Add a freeze frame and a slowed replay at the payoff moment."],
  ["meme / SFX", "Add a meme or sound effect from my library where it fits the joke."],
  ["make it loop", "Make it loop: cold open with the funniest line, loop-friendly ending."],
] as const;

/** Edit-by-chat: the model proposes a patch to project.json; the creator reviews it and accepts all
 * of it or the ticked changes (the server re-addresses them by item id). */
export function AssistantPanel({ projectId, flush, replace }: { comp: Composition; projectId: string; flush: () => Promise<void>; replace: (c: Composition) => void }) {
  const [brief, setBrief] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [prop, setProp] = useState<Proposal | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [keep, setKeep] = useState<boolean[]>([]); // one tick per change, all on by default
  useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") {
      const p = j.result as unknown as Proposal;
      setProp(p);
      setKeep(p.changes.map(() => true));
    }
    else if (j.status === "failed") setErr((j.error ?? "failed").split("\n")[0]!);
    if (j.status === "succeeded" || j.status === "failed") setJobId(null);
  });

  return (
    <div className="panel-body">
      <p className="muted small">
        Describe the edit you want. The assistant (Claude) reads this project, its captions and the moment hints, and proposes changes.
        Nothing changes until you accept. It is told not to invent kills or quotes, and lists anything it guessed.
        This sends the project text (not the video) to the Claude API.
      </p>
      <textarea rows={4} style={{ width: "100%" }} value={brief} placeholder="e.g. Freeze right when Jett says 'bro what', then replay it slowed down"
        onChange={(e) => setBrief(e.target.value)} />
      <div className="row wrap">
        <span className="small muted">ideas:</span>
        {IDEAS.map(([label, text]) => <button key={label} className="secondary small" onClick={() => setBrief(text)}>{label}</button>)}
      </div>
      <button disabled={!!jobId || brief.trim().length < 3} onClick={async () => {
        setErr(null); setProp(null); setDone(null);
        try {
          await flush();
          setJobId((await api.post<Job>(`/projects/${projectId}/assist`, { brief })).id);
        } catch (e) { setErr((e as Error).message); }
      }}>{jobId ? "thinking…" : "Propose edits"}</button>
      {err && <p className="error small">{err}</p>}
      {done && <p className="small">{done}</p>}
      {prop && (
        <div className="hook-card">
          <p><b>{prop.summary || "Proposed changes"}</b></p>
          {prop.uncertain.length > 0 && (
            <ul className="warn small">{prop.uncertain.map((u) => <li key={u}>⚠ {u}</li>)}</ul>
          )}
          <ul className="small mono changes">
            {prop.changes.map((c, i) => (
              <li key={i}>
                <label><input type="checkbox" checked={keep[i] ?? true} onChange={(e) => setKeep((k) => k.map((v, j) => (j === i ? e.target.checked : v)))} /> {c}</label>
              </li>
            ))}
          </ul>
          {prop.changes.length === 0 && <p className="small muted">No changes proposed.</p>}
          <div className="row">
            {(() => {
              const n = keep.filter(Boolean).length;
              const all = n === prop.changes.length;
              return (
                <button disabled={n === 0} onClick={async () => {
                  setErr(null);
                  try {
                    await flush();
                    const c = await api.post<Composition>(`/projects/${projectId}/composition/patch`, {
                      patch: prop.patch, base_hash: prop.base_hash,
                      keep: all ? null : keep.flatMap((v, i) => (v ? [i] : [])),
                    });
                    replace(c);
                    setProp(null);
                    setDone(`Applied ${n} change${n > 1 ? "s" : ""}${all ? "" : ` of ${prop.changes.length}`}. Check the preview; ↶ undo takes it back.`);
                  } catch (e) { setErr((e as Error).message); }
                }}>{all ? "Accept all" : `Accept ${n} selected`}</button>
              );
            })()}
            <button className="secondary" onClick={() => setProp(null)}>Reject</button>
          </div>
        </div>
      )}
    </div>
  );
}
