import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";
import { StepList, type PRun } from "./PipelineCard";

interface StepCfg { name: string; label: string; allowed: string[]; default: string; optional: boolean }
interface Cfg { on_watch: boolean; modes: Record<string, string>; steps: StepCfg[] }

const MODE: Record<string, string> = { auto: "automatic", review: "wait for me", off: "off" };

/** J3: which pipeline steps run on their own, which wait for you, which are off. */
export function PipelinePage() {
  const cfg = useLoad(() => api.get<Cfg>("/pipeline"), []);
  const runs = useLoad(() => api.get<PRun[]>("/pipeline/runs?limit=20"), []);
  const [err, setErr] = useState<string | null>(null);
  if (cfg.error) return <p className="error">{cfg.error}</p>;
  if (!cfg.data) return <p className="muted">loading…</p>;
  const c = cfg.data;
  const save = async (next: Partial<Cfg>) => {
    setErr(null);
    try { await api.put("/pipeline", { on_watch: c.on_watch, modes: c.modes, ...next }); cfg.reload(); }
    catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="narrow">
      <h1>Production pipeline</h1>
      <p className="muted small">
        Runs the existing steps over a project in order, one job at a time, below anything you start by hand.
        "Wait for me" pauses the run until you run or skip that step from the project page.
        It only creates an edit when the project has none, moves the clip only on its own untouched draft, and never uploads.
      </p>
      {err && <p className="error small">{err}</p>}
      <label className="row">
        <input type="checkbox" checked={c.on_watch} onChange={(e) => save({ on_watch: e.target.checked })} />
        Start a run for each recording imported from a watched folder
      </label>
      <table className="exports small">
        <thead><tr><th>step</th><th>mode</th></tr></thead>
        <tbody>
          {c.steps.map((s) => (
            <tr key={s.name}>
              <td>{s.label}{s.optional && <span className="muted"> (optional: a failure doesn't stop the run)</span>}</td>
              <td>
                {s.allowed.length === 1 ? <span className="muted">{s.name === "publish" ? "always yours (Render step)" : MODE[s.allowed[0] ?? ""]}</span> : (
                  <select value={c.modes[s.name]} onChange={(e) => save({ modes: { ...c.modes, [s.name]: e.target.value } })}>
                    {s.allowed.map((m) => <option key={m} value={m}>{MODE[m]}</option>)}
                  </select>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h2>Recent runs</h2>
      {runs.data?.length === 0 && <p className="muted">None yet. Start one from a project page.</p>}
      {runs.data?.map((r) => (
        <details key={r.id} className="small">
          <summary><a href={`#/p/${r.project_id}`}>project</a> · {r.status} · {r.trigger} · {new Date(r.created_at).toLocaleString()}</summary>
          <StepList run={r} />
        </details>
      ))}
    </div>
  );
}
