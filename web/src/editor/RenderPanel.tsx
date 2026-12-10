import { useState } from "react";
import { api, type Job } from "../api";
import { useJob, useLoad } from "../hooks";
import { JobBar } from "../components/JobBar";

interface Check { name: string; ok: boolean; expected: string | null; actual: string | null }
interface Render {
  id: string; status: string; output_url: string | null; created_at: string;
  report: { ok?: boolean; error?: string; encoder?: string; timings_s?: Record<string, number>;
    credits?: { id: string; name: string; licence: string; attribution: string | null; source_url: string | null }[];
    validation?: { checks: Check[] } } | null;
}

export function RenderPanel({ projectId, flush }: { projectId: string; flush: () => Promise<void> }) {
  const renders = useLoad(() => api.get<Render[]>(`/projects/${projectId}/renders`), [projectId]);
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = useJob(jobId, () => renders.reload());
  const start = async () => {
    setErr(null);
    await flush();
    try {
      const r = await api.post<Render & { job: Job }>(`/projects/${projectId}/renders`);
      setJobId(r.job.id);
      renders.reload();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  const latest = renders.data?.[0];
  return (
    <div className="panel-body">
      <button onClick={start} disabled={job?.status === "running" || job?.status === "queued"}>
        Render 1080×1920 MP4
      </button>
      <JobBar job={job} onRetry={(j) => setJobId(j.id)} />
      {err && <p className="error">{err}</p>}
      {latest && (
        <div className="render">
          <p>
            Latest render: <b className={latest.status === "succeeded" ? "ok" : "error"}>{latest.status}</b>{" "}
            {latest.output_url && <a href={latest.output_url} download>download</a>}
          </p>
          {latest.output_url && <video className="render-video" src={latest.output_url} controls />}
          {latest.report?.error && <pre className="error small">{latest.report.error}</pre>}
          {latest.report?.validation && (
            <ul className="checks small">
              {latest.report.validation.checks.map((c) => (
                <li key={c.name} className={c.ok ? "ok" : "error"}>
                  {c.ok ? "✓" : "✗"} {c.name} {c.actual ? `· ${c.actual}` : ""}
                </li>
              ))}
            </ul>
          )}
          {latest.report?.credits && latest.report.credits.length > 0 && (
            <div className="small">
              <b>Credits</b> (paste into the video description):
              <pre className="credits">{latest.report.credits.map((c) => `${c.attribution || c.name} (${c.licence})${c.source_url ? ` ${c.source_url}` : ""}`).join("\n")}</pre>
            </div>
          )}
          {latest.report?.timings_s && (
            <p className="muted small">
              {latest.report.encoder && `encoder ${latest.report.encoder} · `}
              {Object.entries(latest.report.timings_s).map(([k, v]) => `${k} ${v}s`).join(" · ")}
            </p>
          )}
        </div>
      )}
      {renders.data && renders.data.length > 1 && (
        <details>
          <summary className="small">Earlier renders ({renders.data.length - 1})</summary>
          <ul className="small">
            {renders.data.slice(1).map((r) => (
              <li key={r.id}>
                {new Date(r.created_at).toLocaleString()} · {r.status}{" "}
                {r.output_url && <a href={r.output_url} download>download</a>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
