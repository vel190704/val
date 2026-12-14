import { fmtMs } from "@studio/composition";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";
import type { Render } from "./RenderPanel";

interface Preset { id: string; name: string; description: string; width: number; height: number; fps: number | null; quality: string }
interface Check { name: string; ok: boolean; warning?: boolean; expected?: string | null; actual?: string | null }
interface Export {
  id: string; render_id: string; preset: string; preset_name: string; status: string; path: string | null;
  file_exists: boolean; size_bytes: number | null; cover_ms: number | null; file_url: string | null; cover_url: string | null;
  settings: { width: number; fps: number | null; quality: string }; created_at: string;
  report: { ok?: boolean; checks?: Check[]; audio?: string; peak_fix_db?: number | null; fps?: number } | null;
}
interface Row { what: string; a: string; b: string; note: string }

const mb = (n: number | null) => (n == null ? "" : `${(n / 1e6).toFixed(1)} MB`);

/** H1: exports of the shown render (presets, cover frame), the project's export history, and a
 * side-by-side comparison of two renders. Exports never change the render itself. */
export function ExportsSection({ projectId, render, renders, coverMs }: { projectId: string; render: Render | undefined; renders: Render[]; coverMs: number | null }) {
  const presets = useLoad(() => api.get<Preset[]>("/export/presets"), []);
  const hist = useLoad(() => api.get<Export[]>(`/projects/${projectId}/exports`), [projectId]);
  const [preset, setPreset] = useState("youtube");
  const [withCover, setWithCover] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const busy = hist.data?.some((e) => e.status === "queued" || e.status === "running");
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => hist.reload(), 2000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);
  const ok = render?.status === "succeeded";
  const done = renders.filter((r) => r.status === "succeeded");
  const [cmp, setCmp] = useState<[string, string]>(["", ""]);
  const [rows, setRows] = useState<Row[] | null>(null);
  const label = (r: Render) => `${r.variant_name ?? "As edited"} · ${new Date(r.created_at).toLocaleString()}`;

  return (
    <div className="hook-card">
      <p><b>Export</b> <span className="muted small">copies or re-encodes a finished render into the export folder, organised by project, with a cover and a sidecar (settings, checks, credits)</span></p>
      {ok ? (
        <div className="row wrap small">
          <select value={preset} onChange={(e) => setPreset(e.target.value)}>
            {presets.data?.map((p) => <option key={p.id} value={p.id} title={p.description}>{p.name}</option>)}
          </select>
          <span className="muted">{presets.data?.find((p) => p.id === preset)?.description}</span>
          <label title="the frame saved as a JPEG next to the export (set it under Cover frame ideas)">
            <input type="checkbox" checked={withCover && coverMs != null} disabled={coverMs == null} onChange={(e) => setWithCover(e.target.checked)} />
            {coverMs != null ? ` cover at ${fmtMs(coverMs)}` : " cover (pick one above first)"}
          </label>
          <button onClick={async () => {
            setErr(null);
            try {
              await api.post(`/renders/${render!.id}/exports`, { preset, cover_ms: withCover && coverMs != null ? coverMs : null });
              hist.reload();
            } catch (e) { setErr((e as Error).message); }
          }}>Export “{render!.variant_name ?? "As edited"}”</button>
        </div>
      ) : <p className="small muted">Render first: only a finished render can be exported.</p>}
      {err && <p className="error small">{err}</p>}

      {hist.data && hist.data.length > 0 && (
        <table className="small exports">
          <thead><tr><th>when</th><th>preset</th><th>status</th><th>file</th><th></th></tr></thead>
          <tbody>
            {hist.data.map((e) => {
              const bad = (e.report?.checks ?? []).filter((c) => !c.ok && !c.warning);
              const r = renders.find((x) => x.id === e.render_id);
              return (
                <tr key={e.id}>
                  <td>{new Date(e.created_at).toLocaleString()}<br /><span className="muted">{r ? r.variant_name ?? "As edited" : "older render"}</span></td>
                  <td title={`${e.settings.width} wide · ${e.settings.fps ?? "same"} fps · ${e.settings.quality}`}>{e.preset_name}</td>
                  <td className={e.status === "succeeded" ? "ok" : e.status === "failed" ? "error" : ""}>
                    {e.status}{e.report?.audio && <span className="muted"> · audio {e.report.audio}</span>}
                    {e.report?.peak_fix_db ? <span className="muted"> (−{e.report.peak_fix_db} dB for the peak)</span> : null}
                    {bad.length > 0 && <div className="error">{bad.map((c) => `${c.name}: ${c.actual ?? ""} (expected ${c.expected ?? ""})`).join("; ")}</div>}
                  </td>
                  <td className="mono">
                    {e.file_url ? <a href={e.file_url} download>{e.path?.split(/[\\/]/).pop()}</a> : e.path ? <span className="muted">file gone</span> : ""}
                    {" "}{mb(e.size_bytes)}
                    {e.cover_url && <> · <a href={e.cover_url} target="_blank" rel="noreferrer">cover</a></>}
                    {e.path && <div className="muted" title={e.path}>{e.path.replace(/[\\/][^\\/]*$/, "")}</div>}
                  </td>
                  <td>
                    {e.status !== "queued" && e.status !== "running" && (
                      <>
                        <button className="link small" title="remove from the history; the file stays" onClick={async () => { await api.del(`/exports/${e.id}`); hist.reload(); }}>forget</button>
                        {e.file_exists && <button className="link small danger" onClick={async () => {
                          if (!confirm(`Delete ${e.path} (and its cover and sidecar)?`)) return;
                          await api.del(`/exports/${e.id}?delete_file=true`); hist.reload();
                        }}>delete file</button>}
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {done.length > 1 && (
        <details className="small">
          <summary><b>Compare two renders</b> <span className="muted">length, size, bitrate, loudness, warnings, same edit or not</span></summary>
          <div className="row wrap">
            {[0, 1].map((i) => (
              <select key={i} value={cmp[i]} onChange={(e) => { const n: [string, string] = [...cmp]; n[i] = e.target.value; setCmp(n); setRows(null); }}>
                <option value="">{i ? "B…" : "A…"}</option>
                {done.map((r) => <option key={r.id} value={r.id}>{label(r)}</option>)}
              </select>
            ))}
            <button className="secondary small" disabled={!cmp[0] || !cmp[1] || cmp[0] === cmp[1]} onClick={async () => {
              setErr(null);
              try {
                setRows((await api.get<{ rows: Row[] }>(`/projects/${projectId}/renders/compare?a=${cmp[0]}&b=${cmp[1]}`)).rows);
              } catch (e) { setErr((e as Error).message); }
            }}>compare</button>
          </div>
          {rows && (
            <>
              <div className="row">
                {cmp.map((id) => { const r = done.find((x) => x.id === id); return r?.output_url ? <video key={id} className="render-video half" src={r.output_url} controls /> : null; })}
              </div>
              <table className="exports">
                <thead><tr><th></th><th>A</th><th>B</th><th></th></tr></thead>
                <tbody>{rows.map((r) => <tr key={r.what}><td>{r.what}</td><td>{r.a}</td><td>{r.b}</td><td className="muted">{r.note}</td></tr>)}</tbody>
              </table>
            </>
          )}
        </details>
      )}
    </div>
  );
}
