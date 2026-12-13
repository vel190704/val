import { useEffect, useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";
import type { Render } from "../editor/RenderPanel";

interface Batch { batch_id: string; counts: Record<string, number>; renders: Render[] }

/** Render several Shorts (and all their hook variants) in one go; the worker does one at a time. */
export function BatchPage() {
  const projects = useLoad(() => api.projects(), []);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [batch, setBatch] = useState<Batch | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const titles = new Map(projects.data?.map((p) => [p.id, p.title]));
  const pending = batch ? (batch.counts.queued ?? 0) + (batch.counts.running ?? 0) : 0;

  useEffect(() => {
    if (!batch || !pending) return;
    const t = setInterval(async () => setBatch(await api.get<Batch>(`/batches/${batch.batch_id}`)), 3000);
    return () => clearInterval(t);
  }, [batch, pending]);

  return (
    <div className="panel">
      <h1>Batch render</h1>
      <p className="muted small">Pick Shorts to render as edited plus every hook variant. Renders run one after another; leave the app open or come back later.</p>
      {projects.data?.map((p) => (
        <label key={p.id} className="row small">
          <input type="checkbox" checked={picked.has(p.id)} onChange={(e) => setPicked((s) => {
            const n = new Set(s);
            if (e.target.checked) n.add(p.id); else n.delete(p.id);
            return n;
          })} /> {p.title}
        </label>
      ))}
      <button disabled={!picked.size} onClick={async () => {
        setErr(null);
        try {
          const b = await api.post<{ batch_id: string }>("/renders/batch", { all_variants_of: [...picked] });
          setBatch(await api.get<Batch>(`/batches/${b.batch_id}`));
        } catch (e) { setErr((e as Error).message); }
      }}>Render {picked.size || ""} Short{picked.size === 1 ? "" : "s"} + variants</button>
      {err && <p className="error">{err}</p>}
      {batch && (
        <>
          <p className="small">{Object.entries(batch.counts).map(([k, v]) => `${v} ${k}`).join(" · ")}</p>
          <table className="small">
            <tbody>
              {batch.renders.map((r) => (
                <tr key={r.id}>
                  <td>{titles.get(r.project_id) ?? ""}</td>
                  <td>{r.variant_name ?? "As edited"}</td>
                  <td className={r.status === "succeeded" ? "ok" : r.status === "failed" ? "error" : ""}>{r.status}</td>
                  <td>{r.output_url && <a href={r.output_url} download>download</a>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </div>
  );
}
