import { useState } from "react";
import { api, type Job } from "../api";
import { useJob } from "../hooks";

type Method = "audio" | "replay_clock";
interface SyncResult {
  offset_ms: number;
  confidence: number;
  method?: Method;
  evidence?: string;
  notes?: string[];
}

/** Signed sync offset in ms (other recording's time − our time) with nudges + a suggestion.
 * `replayClock`: also offer the exact sync from VALORANT's replay clock (teammate POVs). */
export function OffsetControl({ value, onChange, projectId, target, flush, replayClock }: {
  value: number;
  onChange: (ms: number) => void;
  projectId: string;
  target: { source_id: string } | { track_id: string };
  flush: () => Promise<void>;
  replayClock?: boolean;
}) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [running, setRunning] = useState<Method | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [low, setLow] = useState<number | null>(null); // a low-confidence suggestion waiting for a yes
  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") {
      const r = j.result as unknown as SyncResult;
      const how = r.method === "replay_clock" ? (r.evidence ?? "replay clock") : `confidence ${r.confidence}`;
      setNotes(r.notes ?? []);
      // audio: below ~1.5 the peak barely beats the runner-up; clock: ticks/readings disagree
      if (r.confidence >= 1.5) {
        setMsg(`applied ${r.offset_ms} ms (${how})`);
        onChange(r.offset_ms);
      } else {
        setMsg(r.method === "replay_clock"
          ? `unsure: best guess ${r.offset_ms} ms (${how}). Check it in the preview before using it.`
          : `unsure: best guess ${r.offset_ms} ms, confidence only ${r.confidence}. Check by ear before using it.`);
        setLow(r.offset_ms);
      }
    } else if (j.status === "failed") setMsg(j.error);
    if (j.status !== "queued" && j.status !== "running") { setJobId(null); setRunning(null); }
  });
  const suggest = async (method: Method) => {
    setMsg(null);
    setNotes([]);
    setLow(null);
    await flush();
    const j = await api.post<Job>(`/projects/${projectId}/sync-suggest`, { ...target, method });
    setRunning(method);
    setJobId(j.id);
  };
  return (
    <div>
      <div className="hook-row">
        <span className="small">offset</span>
        <input type="number" step={10} value={value} style={{ width: 100 }} onChange={(e) => onChange(parseInt(e.target.value || "0", 10))} />
        <span className="small muted">ms</span>
        {[-100, -10, 10, 100].map((d) => (
          <button key={d} className="secondary small" onClick={() => onChange(value + d)}>{d > 0 ? `+${d}` : d}</button>
        ))}
        <button className="small" disabled={!!jobId} onClick={() => suggest("audio")}>
          {running === "audio" ? "listening…" : "Suggest from audio"}
        </button>
        {replayClock && (
          <button className="small" disabled={!!jobId} onClick={() => suggest("replay_clock")}
            title="For VALORANT replay recordings: reads the match clock (00:14:29 / 00:29:07) in both, exact to one frame">
            {running === "replay_clock" ? `reading clocks… ${Math.round((job?.progress ?? 0) * 100)}%` : "Sync by replay clock"}
          </button>
        )}
      </div>
      {msg && (
        <p className={`small ${low !== null ? "warn" : "muted"}`}>
          {msg}{" "}
          {low !== null && <button className="link small" onClick={() => { onChange(low); setLow(null); }}>use it anyway</button>}
        </p>
      )}
      {notes.length > 0 && <ul className="small muted">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      <p className="small muted">Positive = that recording is ahead (the same moment happens later in its file).</p>
    </div>
  );
}
