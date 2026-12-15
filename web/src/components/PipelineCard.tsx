import { useEffect, useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

export interface PStep {
  name: string; label: string; mode: string; status: string; summary: string[]; error: string; optional: boolean;
}
export interface PRun { id: string; project_id: string; status: string; trigger: string; created_at: string; steps: PStep[] }

const ICON: Record<string, string> = {
  pending: "·", starting: "…", running: "…", waiting: "⏸", done: "✓", skipped: "–", failed: "✗", handoff: "→",
};

export function StepList({ run, onAction }: { run: PRun; onAction?: (step: string, action: string) => void }) {
  return (
    <ol className="small">
      {run.steps.map((s) => (
        <li key={s.name} className={s.status === "failed" ? "error" : undefined}>
          <b>{ICON[s.status] ?? s.status}</b> {s.label} <span className="muted">({s.mode}{s.optional ? ", optional" : ""}) · {s.status}</span>
          {s.summary.length > 0 && <span className="muted"> — {s.summary.join("; ")}</span>}
          {s.error && <div className="error">{s.error}</div>}
          {onAction && s.status === "waiting" && <>{" "}
            <button className="link" onClick={() => onAction(s.name, "approve")}>run it</button>
            <button className="link" onClick={() => onAction(s.name, "skip")}>skip</button></>}
          {onAction && s.status === "failed" && <>{" "}
            <button className="link" onClick={() => onAction(s.name, "retry")}>retry</button>
            {!s.optional && <button className="link" onClick={() => onAction(s.name, "skip")}>skip</button>}</>}
        </li>
      ))}
    </ol>
  );
}

/** J3: this project's pipeline run: what ran, what waits for you, and the controls. */
export function PipelineCard({ projectId }: { projectId: string }) {
  const d = useLoad(() => api.get<PRun | null>(`/projects/${projectId}/pipeline`), [projectId]);
  const [err, setErr] = useState<string | null>(null);
  const active = d.data && (d.data.status === "running" || d.data.status === "waiting");
  useEffect(() => {
    if (d.data?.status !== "running") return;
    const t = setInterval(d.reload, 2000);
    return () => clearInterval(t);
  }, [d.data?.status]);
  const act = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try { await fn(); d.reload(); } catch (e) { setErr((e as Error).message); }
  };
  const run = d.data;
  return (
    <details className="small" open={!!active}>
      <summary>Pipeline: {run ? `${run.status}${run.status === "waiting" ? " for you" : ""}` : "not run"}</summary>
      {err && <p className="error">{err}</p>}
      {run && <StepList run={run} onAction={(step, action) => act(() => api.post(`/pipeline/runs/${run.id}/steps/${step}/${action}`))} />}
      <div className="row">
        {!active && <button onClick={() => act(() => api.post(`/projects/${projectId}/pipeline`))}>{run ? "Run again" : "Run the pipeline"}</button>}
        {active && <button className="link danger" onClick={() => act(() => api.post(`/pipeline/runs/${run!.id}/cancel`))}>cancel run</button>}
        <a href="#/pipeline">step settings</a>
      </div>
      <p className="muted">It never replaces an edit you made and never uploads: publishing stays in the Render step.</p>
    </details>
  );
}
