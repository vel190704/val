import { useState } from "react";
import { api, type Job } from "../api";
import { useJob } from "../hooks";

/** Signed sync offset in ms (other recording's time − our time) with nudges + a suggestion. */
export function OffsetControl({ value, onChange, projectId, target, flush }: {
  value: number;
  onChange: (ms: number) => void;
  projectId: string;
  target: { source_id: string } | { track_id: string };
  flush: () => Promise<void>;
}) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [low, setLow] = useState<number | null>(null); // a low-confidence suggestion waiting for a yes
  useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") {
      const r = j.result as { offset_ms: number; confidence: number };
      // below ~1.5 the peak barely beats the runner-up: show it, don't apply it
      if (r.confidence >= 1.5) {
        setMsg(`applied ${r.offset_ms} ms (confidence ${r.confidence})`);
        onChange(r.offset_ms);
      } else {
        setMsg(`unsure: best guess ${r.offset_ms} ms, confidence only ${r.confidence}. Check by ear before using it.`);
        setLow(r.offset_ms);
      }
    } else if (j.status === "failed") setMsg(j.error);
    if (j.status === "succeeded" || j.status === "failed") setJobId(null);
  });
  return (
    <div>
      <div className="hook-row">
        <span className="small">offset</span>
        <input type="number" step={10} value={value} style={{ width: 100 }} onChange={(e) => onChange(parseInt(e.target.value || "0", 10))} />
        <span className="small muted">ms</span>
        {[-100, -10, 10, 100].map((d) => (
          <button key={d} className="secondary small" onClick={() => onChange(value + d)}>{d > 0 ? `+${d}` : d}</button>
        ))}
        <button className="small" disabled={!!jobId} onClick={async () => {
          setMsg(null);
          setLow(null);
          await flush();
          const j = await api.post<Job>(`/projects/${projectId}/sync-suggest`, target);
          setJobId(j.id);
        }}>{jobId ? "listening…" : "Suggest from audio"}</button>
      </div>
      {msg && (
        <p className={`small ${low !== null ? "warn" : "muted"}`}>
          {msg}{" "}
          {low !== null && <button className="link small" onClick={() => { onChange(low); setLow(null); }}>use it anyway</button>}
        </p>
      )}
      <p className="small muted">Positive = that recording is ahead (the same moment happens later in its file).</p>
    </div>
  );
}
