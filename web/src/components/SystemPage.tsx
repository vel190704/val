import { useState } from "react";
import { api, fmtBytes, type Job } from "../api";
import { useLoad } from "../hooks";

interface Disk { path: string; total_bytes: number; free_bytes: number; min_free_bytes: number; low: boolean }
interface Gpu { name: string; memory_used_mb: number; memory_total_mb: number; utilization_pct: number; temperature_c: number | null }
interface Stat { type: string; total: number; counts: Record<string, number>; failure_rate: number | null; median_s: number | null; p95_s: number | null; last_failure: string }
interface Overview {
  resources: {
    cpu: { cores: number; load_1m: number | null };
    ram: { known: boolean; total_bytes?: number; available_bytes?: number; note?: string };
    gpu: { known: boolean; gpus?: Gpu[]; note?: string };
    disk: Record<string, Disk>;
  };
  worker: { alive: boolean; state: string | null; last_seen: string | null; notes: string[] };
  queue: { running: number; queued: number; stale_running: string[]; oldest_queued_s: number };
  jobs: Stat[]; days: number;
  providers: { name: string; ok: boolean; detail: string }[];
  caches: { analysis_runs: number; observations: number; renderer_cache_bytes: number };
  renders: { last: number; counts: Record<string, number>; failure_rate: number | null; invalid: number; qa_warnings: Record<string, number> };
}
interface Storage { by_kind: Record<string, number>; projects: { project_id: string; title: string | null; bytes: number }[]; cleanup: { category: string; what: string }[] }
interface Plan { category: string; what: string; items: { path: string; bytes: number; files: number }[]; bytes: number; skipped: string[]; token: string }

const pct = (x: number | null) => (x == null ? "—" : `${Math.round(x * 100)} %`);

/** J4/J5: what the machine has, what the worker is doing, how jobs have gone, which engines are
 * usable, where storage goes, and cleanup of files the app rebuilds itself. */
export function SystemPage() {
  const o = useLoad(() => api.get<Overview>("/system"), []);
  const st = useLoad(() => api.get<Storage>("/system/storage"), []);
  const active = useLoad(() => Promise.all([api.get<Job[]>("/jobs?status=running"), api.get<Job[]>("/jobs?status=queued&limit=100"), api.get<Job[]>("/jobs?status=failed&limit=10")]), []);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try { await fn(); active.reload(); o.reload(); } catch (e) { setErr((e as Error).message); }
  };
  if (o.error) return <p className="error">{o.error}</p>;
  if (!o.data) return <p className="muted">measuring…</p>;
  const { resources: r, worker, queue } = o.data;
  const [running, queued, failed] = active.data ?? [[], [], []];
  return (
    <div className="narrow">
      <div className="row between">
        <h1>System</h1>
        <span><button className="link" onClick={() => { o.reload(); st.reload(); active.reload(); }}>refresh</button> · <a href="/api/system/report" download>save diagnostic report</a></span>
      </div>
      <p className="muted small">Measured now on this machine. The report masks keys, tokens and e-mails, keeps only the names of your recordings, and has no transcripts, chat or titles.</p>
      {err && <p className="error small">{err}</p>}

      <h2>Machine</h2>
      <ul className="list small">
        {Object.entries(r.disk).map(([k, d]) => (
          <li key={k} className={d.low ? "error" : undefined}>Disk ({k}): {fmtBytes(d.free_bytes)} free of {fmtBytes(d.total_bytes)} · jobs refuse below {fmtBytes(d.min_free_bytes)}</li>
        ))}
        <li>RAM: {r.ram.known ? `${fmtBytes(r.ram.available_bytes ?? 0)} available of ${fmtBytes(r.ram.total_bytes ?? 0)}` : r.ram.note}</li>
        <li>GPU: {r.gpu.known ? r.gpu.gpus?.map((g) => `${g.name}: ${g.memory_used_mb} / ${g.memory_total_mb} MB VRAM, ${g.utilization_pct} % busy${g.temperature_c != null ? `, ${g.temperature_c} °C` : ""}`).join("; ") : r.gpu.note}</li>
        <li>CPU: {r.cpu.cores} cores{r.cpu.load_1m != null && `, load ${r.cpu.load_1m}`}</li>
      </ul>

      <h2>Worker and queue</h2>
      <p className="small">
        Worker: {worker.alive ? `running (${worker.state ?? "?"})` : <b className="error">not seen</b>} · {queue.running} running, {queue.queued} queued
        {queue.oldest_queued_s > 0 && ` (oldest waiting ${Math.round(queue.oldest_queued_s / 60)} min)`}
      </p>
      {worker.notes.map((n) => <p key={n} className="error small">{n}</p>)}
      {queue.stale_running.length > 0 && <p className="error small">{queue.stale_running.length} running job(s) haven't reported for 5 minutes: the worker may have died (it recovers them when it restarts).</p>}
      <table className="exports small">
        <thead><tr><th>job</th><th>status</th><th>priority</th><th></th></tr></thead>
        <tbody>
          {[...running, ...queued].map((j) => (
            <tr key={j.id}>
              <td>{j.type} {j.project_id && <a href={`#/p/${j.project_id}`}>project</a>}<br /><span className="muted">{j.stage ?? ""} {j.status === "running" && `${Math.round(j.progress * 100)} %`}</span></td>
              <td>{j.status}{j.cancel_requested && " (stopping…)"}</td>
              <td>{j.priority ?? 0}
                {j.status === "queued" && <> <button className="link" title="run sooner" onClick={() => act(() => api.post(`/jobs/${j.id}/priority`, { priority: Math.min(20, (j.priority ?? 0) + 5) }))}>▲</button>
                  <button className="link" title="run later" onClick={() => act(() => api.post(`/jobs/${j.id}/priority`, { priority: Math.max(-20, (j.priority ?? 0) - 5) }))}>▼</button></>}
              </td>
              <td><button className="link danger" onClick={() => act(() => api.post(`/jobs/${j.id}/cancel`))}>cancel</button></td>
            </tr>
          ))}
          {running.length + queued.length === 0 && <tr><td colSpan={4} className="muted">Nothing running or waiting.</td></tr>}
        </tbody>
      </table>
      {failed.length > 0 && (
        <details className="small">
          <summary>Recent failures ({failed.length})</summary>
          <ul className="list">
            {failed.map((j) => <li key={j.id}>{j.type} · {(j.error ?? "").split("\n")[0]?.slice(0, 160)} <button className="link" onClick={() => act(() => api.retryJob(j.id))}>retry</button></li>)}
          </ul>
        </details>
      )}

      <h2>Jobs, last {o.data.days} days</h2>
      <table className="exports small">
        <thead><tr><th>type</th><th>runs</th><th>failed</th><th>median</th><th>p95</th><th>last failure</th></tr></thead>
        <tbody>
          {o.data.jobs.map((x) => (
            <tr key={x.type}><td>{x.type}</td><td>{x.total}</td><td>{pct(x.failure_rate)}</td>
              <td>{x.median_s != null ? `${x.median_s} s` : "—"}</td><td>{x.p95_s != null ? `${x.p95_s} s` : "—"}</td>
              <td className="muted">{x.last_failure}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="small">Renders (last {o.data.renders.last}): failure rate {pct(o.data.renders.failure_rate)}
        {Object.keys(o.data.renders.qa_warnings).length > 0 && ` · QA warnings: ${Object.entries(o.data.renders.qa_warnings).map(([k, v]) => `${k} ×${v}`).join(", ")}`}
        {o.data.renders.invalid > 0 && ` · ${o.data.renders.invalid} finished but didn't validate`}</p>

      <h2>Engines</h2>
      <ul className="list small">
        {o.data.providers.map((p) => <li key={p.name}>{p.ok ? "✓" : "✗"} <b>{p.name}</b> <span className="muted">— {p.detail}</span></li>)}
      </ul>
      <p className="muted small">Cached analysis: {o.data.caches.analysis_runs} HUD runs, {o.data.caches.observations} observations (reused while the recording is unchanged).</p>

      <h2>Storage</h2>
      {st.data && (
        <>
          <ul className="list small">
            {Object.entries(st.data.by_kind).sort((a, b) => b[1] - a[1]).map(([k, b]) => <li key={k}>{k}: {fmtBytes(b)}</li>)}
          </ul>
          <details className="small"><summary>Largest projects</summary>
            <ul className="list">{st.data.projects.slice(0, 10).map((p) => <li key={p.project_id}>{p.title ? <a href={`#/p/${p.project_id}`}>{p.title}</a> : <span className="muted">{p.project_id} (no project)</span>} · {fmtBytes(p.bytes)}</li>)}</ul>
          </details>
          <p className="muted small">Cleanup only offers files the app rebuilds when it needs them. Renders, exports, proxies, copied recordings, the library and your originals are never touched here.</p>
          <div className="row small">
            {st.data.cleanup.map((c) => (
              <button key={c.category} className="secondary" title={c.what}
                onClick={() => act(async () => setPlan(await api.get<Plan>(`/system/cleanup/${c.category}`)))}>check {c.category}</button>
            ))}
          </div>
          {plan && (
            <div className="panel small">
              <b>{plan.what}</b>: {plan.items.length} item(s), {fmtBytes(plan.bytes)}
              <ul className="mono">{plan.items.slice(0, 20).map((i) => <li key={i.path}>{i.path} · {fmtBytes(i.bytes)}</li>)}</ul>
              {plan.skipped.map((x) => <p key={x} className="muted">skipped: {x}</p>)}
              {plan.items.length > 0 && <button className="danger" onClick={() => act(async () => {
                const res = await api.post<{ freed_bytes: number }>(`/system/cleanup/${plan.category}`, { token: plan.token });
                setMsg(`freed ${fmtBytes(res.freed_bytes)}`); setPlan(null); st.reload();
              })}>Delete these</button>}
              <button className="link" onClick={() => setPlan(null)}>close</button>
            </div>
          )}
          {msg && <p className="muted small">{msg}</p>}
        </>
      )}
    </div>
  );
}
