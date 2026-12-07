import { api, type Job } from "../api";

export function JobBar({ job, onRetry }: { job: Job | null; onRetry?: (j: Job) => void }) {
  if (!job) return null;
  const pct = Math.round(job.progress * 100);
  return (
    <div className={`jobbar ${job.status}`}>
      <div className="jobbar-head">
        <span>
          {job.type} · <b>{job.status}</b>
          {job.stage && job.status === "running" ? ` · ${job.stage}` : ""}
        </span>
        <span>{job.status === "running" || job.status === "queued" ? `${pct}%` : ""}</span>
      </div>
      {(job.status === "running" || job.status === "queued") && (
        <div className="progress">
          <div style={{ width: `${pct}%` }} />
        </div>
      )}
      {job.status === "failed" && (
        <>
          <pre className="error small">{job.error}</pre>
          <button
            className="secondary"
            onClick={async () => onRetry?.(await api.retryJob(job.id))}
          >
            Retry
          </button>
        </>
      )}
    </div>
  );
}
