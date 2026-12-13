import { useState } from "react";
import { api, fmtMs, type Job } from "../api";
import { useJob } from "../hooks";

interface Sig { t_ms: number; kind: string; score: number; evidence: string }
interface Moment { t_ms: number; score: number; start_ms: number; end_ms: number; signals: Sig[] }
const ICON: Record<string, string> = { comms_spike: "📢", killfeed: "💀", laughter: "😂" };

/** Clip step: rank likely moments in the whole recording from cheap signals (no AI). */
export function MomentsFinder({ mediaId, onSeek, onUse }: { mediaId: string; onSeek: (ms: number) => void; onUse: (a: number, b: number) => void }) {
  const [jobId, setJobId] = useState<string | null>(null);
  const [moments, setMoments] = useState<Moment[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") setMoments((j.result?.moments as Moment[]) ?? []);
    else if (j.status === "failed") setErr((j.error ?? "failed").split("\n")[0]!);
    if (j.status === "succeeded" || j.status === "failed") setJobId(null);
  });
  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Find moments</b>
        <span className="muted small">loud comms, killfeed changes, laughter in captions: hints, not facts</span>
        <button className="secondary small" disabled={!!jobId} onClick={async () => {
          setErr(null); setMoments(null);
          try { setJobId((await api.post<Job>(`/media/${mediaId}/highlights`, {})).id); } catch (e) { setErr((e as Error).message); }
        }}>{jobId ? `scanning… ${Math.round((job?.progress ?? 0) * 100)}%` : "Scan recording"}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {moments && moments.length === 0 && <p className="small muted">Nothing stood out. Comms tracks need the voice_chat / my_mic labels.</p>}
      {moments?.map((m, i) => (
        <div className="hook-row" key={i}>
          <button className="link small" onClick={() => onSeek(m.t_ms)}>▶ {fmtMs(m.t_ms)}</button>
          <span title={m.signals.map((s) => s.evidence).join("\n")}>{[...new Set(m.signals.map((s) => ICON[s.kind] ?? "•"))].join(" ")}</span>
          <span className="small muted grow">{m.signals[0]?.evidence}{m.signals.length > 1 ? ` (+${m.signals.length - 1})` : ""}</span>
          <span className="small muted">{m.score.toFixed(1)}</span>
          <button className="secondary small" onClick={() => onUse(m.start_ms, m.end_ms)}>use {fmtMs(m.start_ms)}–{fmtMs(m.end_ms)}</button>
        </div>
      ))}
    </div>
  );
}
