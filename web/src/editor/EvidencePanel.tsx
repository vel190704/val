import { useEffect, useState } from "react";
import { api, fmtMs, type Job } from "../api";
import { useJob } from "../hooks";
import { describe, EDITABLE, str, type Observation } from "./evidence";

interface Run { stats?: { frames: number; seconds: number; ocr_reads: Record<string, number> } | null; created_at: string }

const ICON: Record<string, string> = {
  round_end: "🏁", spike: "💣", player_action: "🔧", killfeed_entry: "💀", location: "📍",
  health_drop: "🩸", scene_cut: "✂", phase: "🛒", callout_banner: "⭐",
};
const MINOR = new Set(["location", "scene_cut"]);
/** Clip step: what the HUD showed (round banners, spike, defusing, killfeed rows, health), read
 * locally with OCR. Each line is evidence with a confidence; confirm, reject or correct it. */
export function EvidencePanel({ mediaId, onSeek, onUse }: { mediaId: string; onSeek: (ms: number) => void; onUse: (a: number, b: number) => void }) {
  const [obs, setObs] = useState<Observation[] | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [minor, setMinor] = useState(false);
  const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);

  const load = async () => {
    const r = await api.get<{ run: Run | null; observations: Observation[] }>(`/media/${mediaId}/observations`);
    setRun(r.run);
    setObs(r.run ? r.observations : null);
  };
  useEffect(() => { load().catch((e) => setErr((e as Error).message)); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [mediaId]);
  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") load().catch((e) => setErr((e as Error).message));
    else if (j.status === "failed") setErr((j.error ?? "failed").split("\n")[0]!);
    if (j.status === "succeeded" || j.status === "failed") setJobId(null);
  });
  const verdict = async (o: Observation, v: Observation["verdict"], corrected?: Record<string, unknown>) => {
    try {
      const n = await api.patch<Observation>(`/observations/${o.id}`, { verdict: v, corrected });
      setObs((xs) => xs?.map((x) => (x.id === n.id ? n : x)) ?? null);
    } catch (e) { setErr((e as Error).message); }
  };
  const shown = obs?.filter((o) => minor || !MINOR.has(o.kind)) ?? [];

  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Gameplay evidence</b>
        <span className="muted small grow">what the HUD showed (local OCR): round banners, spike, defusing, killfeed rows, health. Evidence, not conclusions.</span>
        <button className="secondary small" disabled={!!jobId} onClick={async () => {
          setErr(null);
          try { setJobId((await api.post<Job>(`/media/${mediaId}/analyse`, { force: !!run })).id); } catch (e) { setErr((e as Error).message); }
        }}>{jobId ? `reading… ${Math.round((job?.progress ?? 0) * 100)}%` : run ? "Read again" : "Read the HUD"}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {run?.stats && (
        <p className="small muted">
          {obs?.length ?? 0} observations · {run.stats.frames} frames, {Object.values(run.stats.ocr_reads).reduce((a, b) => a + b, 0)} OCR reads in {run.stats.seconds.toFixed(0)} s ·{" "}
          <label><input type="checkbox" checked={minor} onChange={(e) => setMinor(e.target.checked)} /> show locations + scene cuts</label>
        </p>
      )}
      {obs && obs.length === 0 && <p className="small muted">Nothing readable. Custom HUD layouts or very small recordings may not read.</p>}
      {shown.map((o) => (
        <div className={`hook-row${o.verdict === "rejected" ? " muted" : ""}`} key={o.id} title={`read as: ${(o.evidence.texts ?? []).join(" | ")}${o.evidence.frames ? ` (${o.evidence.frames} frames)` : ""}`}>
          <button className="link small" onClick={() => onSeek(o.t_ms)}>▶ {fmtMs(o.t_ms)}{o.end_ms > o.t_ms ? `–${fmtMs(o.end_ms)}` : ""}</button>
          <span>{ICON[o.kind] ?? "•"}</span>
          {editing?.id === o.id ? (
            <input className="grow" value={editing.text} autoFocus onChange={(e) => setEditing({ id: o.id, text: e.target.value })}
              onKeyDown={(e) => {
                if (e.key === "Escape") setEditing(null);
                if (e.key !== "Enter") return;
                const f = EDITABLE[o.kind]!;
                const val = f === "names_text" ? editing.text.split(/\s*[·,]\s*/).filter(Boolean) : editing.text.trim();
                verdict(o, "corrected", { [f]: val });
                setEditing(null);
              }} />
          ) : (
            <span className={`small grow${o.verdict === "rejected" ? " strike" : ""}`}>
              {describe(o)}
              {o.basis === "interpreted" && <span className="muted"> (inferred)</span>}
              {o.verdict !== "none" && <span className="muted"> · {o.verdict}</span>}
            </span>
          )}
          <span className="small muted" title="confidence">{Math.round(o.confidence * 100)}%</span>
          <button className="link small" title="confirm" onClick={() => verdict(o, o.verdict === "confirmed" ? "none" : "confirmed")}>✓</button>
          <button className="link small" title="wrong: reject" onClick={() => verdict(o, o.verdict === "rejected" ? "none" : "rejected")}>✗</button>
          {EDITABLE[o.kind] && (
            <button className="link small" title="correct the text" onClick={() => setEditing({ id: o.id, text: describeValue(o) })}>✎</button>
          )}
          {!MINOR.has(o.kind) && (
            <button className="secondary small" title="clip from 8 s before to 2 s after" onClick={() => onUse(Math.max(0, o.t_ms - 8000), o.end_ms + 2000)}>use</button>
          )}
        </div>
      ))}
    </div>
  );
}

function describeValue(o: Observation): string {
  const f = EDITABLE[o.kind]!;
  return str({ ...o.value, ...(o.corrected ?? {}) }[f]);
}
