import { useEffect, useState } from "react";
import { api, fmtMs } from "../api";
import { TimeInput } from "./fields";
import { edgeWords, effective, eventWords, refLine, type Moment, type MomentsResponse } from "./moments";

/** Clip step (F3): moments that could make a Short, best first. Two numbers on purpose: how
 * sure we are of what happened (event) and how promising it looks (entertainment, with every
 * point explained). Suggestions only: "use" is the one button that changes the clip. */
export function CandidatesPanel({ projectId, duration, onSeek, onUse }: {
  projectId: string; duration: number; onSeek: (ms: number) => void; onUse: (a: number, b: number) => void;
}) {
  const [data, setData] = useState<MomentsResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [edit, setEdit] = useState<{ id: string; title: string; in_ms: number; out_ms: number } | null>(null);

  useEffect(() => {
    api.get<MomentsResponse>(`/projects/${projectId}/moments`).then(setData).catch((e) => setErr((e as Error).message));
  }, [projectId]);
  const build = async () => {
    setErr(null);
    setBusy(true);
    try { setData(await api.post<MomentsResponse>(`/projects/${projectId}/moments/build`, {})); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const review = async (m: Moment, body: Record<string, unknown>) => {
    try {
      const n = await api.patch<Moment>(`/moments/${m.id}`, body);
      setData((d) => d && { ...d, moments: d.moments.map((x) => (x.id === n.id ? n : x)) });
    } catch (e) { setErr((e as Error).message); }
  };

  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Moment candidates</b>
        <span className="muted small grow">what could make a Short, from the HUD, comms and captions (local). Suggestions: nothing changes until you press use.</span>
        <button className="secondary small" disabled={busy} onClick={build}>{busy ? "building…" : data?.moments.length ? "Rebuild" : "Find candidates"}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {data?.stale && <p className="warn small">New evidence since the last build (HUD reading, comms scan, captions, hooks or a verdict). Rebuild; your verdicts carry over.</p>}
      {data?.notes.map((n) => <p className="small muted" key={n}>{n}</p>)}
      {data?.moments.map((m) => {
        const e = effective(m);
        const ent = m.entertainment;
        return (
          <div key={m.id} className={m.status === "rejected" ? "muted" : ""}>
            <div className="hook-row">
              <button className="link small" onClick={() => onSeek(e.in_ms)}>▶ {fmtMs(e.in_ms)}–{fmtMs(e.out_ms)}</button>
              <span className={`small grow${m.status === "rejected" ? " strike" : ""}`}>
                <b>{e.title}</b>
                {m.status !== "candidate" && <span className="muted"> · {m.status}</span>}
                {e.edited && <span className="muted"> · edited</span>}
                {m.why[0] && <span className="muted"> · {m.why.slice(0, 2).map((w) => w.text).join(" · ")}</span>}
              </span>
              <span className="small" title={`entertainment, from ${ent.coverage}${ent.missing.length ? `; missing: ${ent.missing.join("; ")}` : ""}`}>
                fun {ent.score}{ent.missing.length ? "*" : ""}
              </span>
              <span className="small muted" title="how sure we are of what happened">event {eventWords(m)}</span>
              <button className="link small" title="why and evidence" onClick={() => setOpen(open === m.id ? null : m.id)}>{open === m.id ? "▾" : "▸"}</button>
              <button className="link small" title="good one: confirm" onClick={() => review(m, { status: m.status === "confirmed" ? "candidate" : "confirmed" })}>✓</button>
              <button className="link small" title="not for a Short: reject" onClick={() => review(m, { status: m.status === "rejected" ? "candidate" : "rejected" })}>✗</button>
              <button className="link small" title="edit title and range" onClick={() => setEdit(edit?.id === m.id ? null : { id: m.id, title: e.title, in_ms: e.in_ms, out_ms: e.out_ms })}>✎</button>
              <button className="secondary small" title="set the clip to this range (undo with Ctrl+Z)" onClick={() => onUse(e.in_ms, e.out_ms)}>use</button>
            </div>
            {edit?.id === m.id && (
              <div className="hook-row small">
                <input className="grow" value={edit.title} onChange={(ev) => setEdit({ ...edit, title: ev.target.value })} />
                IN <TimeInput value={edit.in_ms} max={duration} onChange={(v) => setEdit({ ...edit, in_ms: v })} />
                OUT <TimeInput value={edit.out_ms} max={duration} onChange={(v) => setEdit({ ...edit, out_ms: v })} />
                <button className="small" onClick={() => { review(m, { override: { title: edit.title, in_ms: edit.in_ms, out_ms: edit.out_ms } }); setEdit(null); }}>save</button>
                {m.override && <button className="link small" onClick={() => { review(m, { override: {} }); setEdit(null); }}>back to suggested</button>}
              </div>
            )}
            {open === m.id && (
              <div className="small" style={{ marginLeft: 24 }}>
                <div><b>Entertainment {ent.score}</b> <span className="muted">({ent.coverage})</span></div>
                {ent.breakdown.length === 0 && <div className="muted">no entertainment signal found</div>}
                {ent.breakdown.map((b) => <div key={b.factor}>+{b.points} of {b.max} · {b.label}: {b.note}</div>)}
                {ent.missing.map((x) => <div key={x} className="muted">not available: {x} (counts neither way)</div>)}
                {m.uncertain.map((x) => <div key={x} className="warn">uncertain: {x}</div>)}
                <div className="muted">clip: {edgeWords(m)}</div>
                <details>
                  <summary className="muted">evidence ({m.evidence.length})</summary>
                  {m.evidence.map((r) => (
                    <div key={`${r.type}:${r.id}`} className="muted">
                      <button className="link small" onClick={() => onSeek(r.main_ms)}>▶</button> {refLine(r, fmtMs)}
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
