import { useEffect, useState } from "react";
import { api, fmtMs, type Job } from "../api";
import { BASIS_WORDS, effective, evidenceLine, ordered, povs, type Incident, type IncidentsResponse } from "./incidents";

/** Clip step (F2): what happened, built from the HUD evidence of every POV on one clock.
 * Candidates only: each says what was seen and how sure; the creator confirms, rejects or
 * corrects it, and "use" sets the clip. Nothing is sent anywhere (local OCR). */
export function IncidentsPanel({ projectId, mediaIds, onSeek, onUse }: {
  projectId: string; mediaIds: string[]; onSeek: (ms: number) => void; onUse: (a: number, b: number) => void;
}) {
  const [data, setData] = useState<IncidentsResponse | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; title: string; summary: string } | null>(null);

  const load = async () => setData(await api.get<IncidentsResponse>(`/projects/${projectId}/incidents`));
  useEffect(() => { load().catch((e) => setErr((e as Error).message)); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [projectId]);

  const build = async () => setData(await api.post<IncidentsResponse>(`/projects/${projectId}/incidents/build`, {}));
  const run = (label: string, fn: () => Promise<void>) => async () => {
    setErr(null);
    setBusy(label);
    try { await fn(); } catch (e) { setErr((e as Error).message); } finally { setBusy(null); }
  };
  /** Read the HUD of every POV not read yet (cached runs come back at once), then build. */
  const readAll = run("reading the HUD…", async () => {
    const unread = data?.sources.filter((s) => !s.analysed).map((s) => s.media_id) ?? mediaIds;
    const jobs = await Promise.all(unread.map((m) => api.post<Job>(`/media/${m}/analyse`, {})));
    for (;;) {
      const js = await Promise.all(jobs.map((j) => api.get<Job>(`/jobs/${j.id}`)));
      const failed = js.find((j) => j.status === "failed");
      if (failed) throw new Error((failed.error ?? "failed").split("\n")[0]);
      if (js.every((j) => j.status === "succeeded")) break;
      await new Promise((r) => setTimeout(r, 1000));
    }
    await build();
  });
  const review = async (i: Incident, body: Record<string, unknown>) => {
    try {
      const n = await api.patch<Incident>(`/incidents/${i.id}`, body);
      setData((d) => d && { ...d, incidents: d.incidents.map((x) => (x.id === n.id ? n : x)) });
    } catch (e) { setErr((e as Error).message); }
  };

  const unread = data?.sources.filter((s) => !s.analysed) ?? [];
  const list = ordered(data?.incidents ?? []);
  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Incidents</b>
        <span className="muted small grow">what happened, from the HUD of every POV lined up by the sync offset. Candidates to check, not conclusions.</span>
        {unread.length > 0 && (
          <button className="secondary small" disabled={!!busy} onClick={readAll}>
            Read the HUD of {unread.length === 1 ? unread[0]!.label : `${unread.length} POVs`}
          </button>
        )}
        <button className="secondary small" disabled={!!busy} onClick={run("building…", build)}>
          {busy ?? (list.length ? "Rebuild" : "Find incidents")}
        </button>
      </div>
      {err && <p className="error small">{err}</p>}
      {data?.stale && <p className="warn small">The evidence changed (new reading, verdict or sync offset). Rebuild to update; your verdicts carry over.</p>}
      {data?.notes.map((n) => <p className="small muted" key={n}>{n}</p>)}
      {data && list.length === 0 && data.sources.some((s) => s.analysed) && (
        <p className="small muted">No incidents yet. Find incidents groups what the HUD showed into moments.</p>
      )}
      {list.map((i) => {
        const e = effective(i);
        const serious = i.contradictions.filter((c) => !c.minor);
        return (
          <div key={i.id} className={i.status === "rejected" ? "muted" : ""}>
            <div className="hook-row">
              <button className="link small" onClick={() => onSeek(i.start_ms)}>▶ {fmtMs(i.start_ms)}</button>
              {editing?.id === i.id ? (
                <input className="grow" value={editing.title} autoFocus onChange={(ev) => setEditing({ ...editing, title: ev.target.value })} />
              ) : (
                <span className={`small grow${i.status === "rejected" ? " strike" : ""}`}>
                  <b>{e.title}</b>
                  {povs(i).map((p) => <span key={p} className="muted"> · {p}</span>)}
                  {i.status !== "candidate" && <span className="muted"> · {i.status}</span>}
                  {e.corrected && <span className="muted"> · edited</span>}
                </span>
              )}
              <span className="small muted" title={BASIS_WORDS[i.basis]}>{Math.round(i.confidence * 100)}% {i.basis === "observed" ? "" : `(${BASIS_WORDS[i.basis]})`}</span>
              <button className="link small" title="evidence" onClick={() => setOpen(open === i.id ? null : i.id)}>{open === i.id ? "▾" : "▸"}</button>
              <button className="link small" title="right: confirm" onClick={() => review(i, { status: i.status === "confirmed" ? "candidate" : "confirmed" })}>✓</button>
              <button className="link small" title="wrong: reject" onClick={() => review(i, { status: i.status === "rejected" ? "candidate" : "rejected" })}>✗</button>
              <button className="link small" title="correct the title and summary" onClick={() =>
                setEditing(editing?.id === i.id ? null : { id: i.id, title: e.title, summary: e.summary.map((s) => s.text).join("\n") })}>✎</button>
              <button className="secondary small" title={i.override?.clip ? "your corrected clip" : i.clip.reason}
                onClick={() => onUse(e.clip.in_ms, e.clip.out_ms)}>use {fmtMs(e.clip.in_ms)}–{fmtMs(e.clip.out_ms)}</button>
            </div>
            {serious.map((c) => <p key={c.message} className="warn small">⚠ {c.message}</p>)}
            {editing?.id === i.id && (
              <div className="hook-row">
                <textarea className="grow" rows={4} value={editing.summary} onChange={(ev) => setEditing({ ...editing, summary: ev.target.value })} />
                <button className="small" onClick={() => {
                  review(i, { override: { title: editing.title, summary: editing.summary.split("\n").filter(Boolean).map((text) => ({ text })), clip: i.override?.clip } });
                  setEditing(null);
                }}>save</button>
              </div>
            )}
            {open === i.id && (
              <div className="small" style={{ marginLeft: 24 }}>
                {e.summary.map((s, n) => <div key={n}>{s.text}</div>)}
                {i.contradictions.filter((c) => c.minor).map((c) => <div key={c.message} className="muted">note: {c.message}</div>)}
                <div className="muted">clip: {i.clip.reason}</div>
                <details>
                  <summary className="muted">evidence ({i.evidence.length})</summary>
                  {i.evidence.map((x) => (
                    <div key={x.id} className="muted">
                      <button className="link small" onClick={() => onSeek(x.main_ms)}>▶</button> {evidenceLine(x, fmtMs)}
                    </div>
                  ))}
                </details>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
