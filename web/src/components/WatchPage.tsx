import { useState } from "react";
import { api, fmtBytes, type FsListing } from "../api";
import { useLoad } from "../hooks";

interface Folder { path: string; added_at: string; recursive: boolean }
interface Cfg { enabled: boolean; folders: Folder[]; settle_s: number; interval_s: number; min_bytes: number }
interface WFile {
  id: string; folder: string; path: string; name: string; size_bytes: number; mtime: string | null;
  status: string; project_id: string | null; asset_id: string | null; duplicate_of: string | null; note: string; first_seen_at: string;
}

const STATUS: Record<string, string> = {
  settling: "still being written", ready: "ready (watching is off)", imported: "imported", duplicate: "duplicate",
  existing: "was already there", ignored: "ignored", error: "error", gone: "disappeared",
};

/** J1: watch recording folders. Off until you turn it on; files are read in place, never moved.
 * A recording becomes a draft project once it has stopped changing. */
export function WatchPage() {
  const cfg = useLoad(() => api.get<Cfg>("/watch"), []);
  const files = useLoad(() => api.get<WFile[]>("/watch/files"), []);
  const [browse, setBrowse] = useState<string | undefined>(undefined);
  const [picking, setPicking] = useState(false);
  const fs = useLoad(() => (picking ? api.fs(browse) : Promise.resolve(null as FsListing | null)), [picking, browse]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  if (cfg.error) return <p className="error">{cfg.error}</p>;
  if (!cfg.data) return <p className="muted">loading…</p>;
  const c = cfg.data;

  const save = async (next: Partial<Cfg>) => {
    setErr(null);
    try { await api.put("/watch", { ...c, ...next }); cfg.reload(); }
    catch (e) { setErr((e as Error).message); }
  };
  const act = async (fn: () => Promise<unknown>) => {
    setErr(null); setMsg(null);
    try { await fn(); files.reload(); } catch (e) { setErr((e as Error).message); }
  };

  return (
    <div className="narrow">
      <h1>Watch folders</h1>
      <p className="muted small">
        New recordings in these folders become draft projects with their file referenced in place (never copied, moved or renamed).
        A file is imported only after it has stopped changing for {c.settle_s} s, so a recording still being written is left alone.
        Files already in a folder when you add it are listed, not imported. Which drafts are the same match is suggested on the Matches page, never assumed.
      </p>
      {err && <p className="error small">{err}</p>}
      <label className="row">
        <input type="checkbox" checked={c.enabled} onChange={(e) => save({ enabled: e.target.checked })} />
        <b>Watch these folders</b> <span className="muted small">(the worker scans every {c.interval_s} s while it's idle)</span>
      </label>
      <ul className="list">
        {c.folders.map((f) => (
          <li key={f.path}>
            <span className="mono">{f.path}</span>
            <span className="muted small"> · since {new Date(f.added_at).toLocaleString()}</span>
            <label className="small"> <input type="checkbox" checked={f.recursive}
              onChange={(e) => save({ folders: c.folders.map((x) => x.path === f.path ? { ...x, recursive: e.target.checked } : x) })} /> sub-folders</label>{" "}
            <button className="link small danger" onClick={() => save({ folders: c.folders.filter((x) => x.path !== f.path) })}>remove</button>
          </li>
        ))}
        {c.folders.length === 0 && <li className="muted">No folders yet.</li>}
      </ul>
      {!picking ? <button onClick={() => setPicking(true)}>Add a folder…</button> : (
        <div className="panel">
          <div className="row small">
            <span className="mono">{fs.data?.path ?? "allowed folders"}</span>
            {fs.data?.path && <button className="link" onClick={() => setBrowse(fs.data?.parent ?? undefined)}>up</button>}
            {fs.data?.path && <button onClick={async () => { await save({ folders: [...c.folders, { path: fs.data!.path!, added_at: "", recursive: false }] }); setPicking(false); }}>Watch this folder</button>}
            <button className="link" onClick={() => setPicking(false)}>cancel</button>
          </div>
          {fs.error && <p className="error small">{fs.error}</p>}
          <ul className="list small">
            {fs.data?.entries.filter((e) => e.is_dir).map((e) => (
              <li key={e.path}><button className="link" onClick={() => setBrowse(e.path)}>📁 {e.name}</button></li>
            ))}
          </ul>
        </div>
      )}
      <details className="small">
        <summary>Timing</summary>
        <label>settle (s) <input type="number" defaultValue={c.settle_s} onBlur={(e) => save({ settle_s: Number(e.target.value) })} /></label>{" "}
        <label>scan every (s) <input type="number" defaultValue={c.interval_s} onBlur={(e) => save({ interval_s: Number(e.target.value) })} /></label>{" "}
        <label>ignore files under (MB) <input type="number" defaultValue={Math.round(c.min_bytes / 1048576)} onBlur={(e) => save({ min_bytes: Number(e.target.value) * 1048576 })} /></label>
      </details>

      <h2>Files seen <button className="link small" disabled={!c.folders.length}
        onClick={() => act(async () => { const r = await api.post<{ seen: number; imported: unknown[] }>("/watch/scan"); setMsg(`seen ${r.seen}, imported ${r.imported.length}`); })}>scan now</button></h2>
      {msg && <p className="muted small">{msg}</p>}
      <table className="exports small">
        <thead><tr><th>file</th><th>size</th><th>status</th><th></th></tr></thead>
        <tbody>
          {files.data?.map((f) => (
            <tr key={f.id}>
              <td title={f.path}>{f.name}{f.mtime && <><br /><span className="muted">{new Date(f.mtime).toLocaleString()}</span></>}</td>
              <td>{fmtBytes(f.size_bytes)}</td>
              <td>{STATUS[f.status] ?? f.status}{f.note && <><br /><span className="muted">{f.note}</span></>}</td>
              <td>
                {f.project_id && <a href={`#/p/${f.project_id}`}>open project</a>}{" "}
                {["existing", "ready", "ignored", "error", "gone"].includes(f.status) &&
                  <button className="link" onClick={() => act(() => api.post(`/watch/files/${f.id}/import`))}>import</button>}
                {f.status === "duplicate" &&
                  <button className="link" onClick={() => confirm("Import this file again as a separate draft?") && act(() => api.post(`/watch/files/${f.id}/import?force=true`))}>import anyway</button>}{" "}
                {["existing", "ready", "settling", "duplicate", "error"].includes(f.status) &&
                  <button className="link" onClick={() => act(() => api.post(`/watch/files/${f.id}/ignore`))}>ignore</button>}
              </td>
            </tr>
          ))}
          {files.data?.length === 0 && <tr><td colSpan={4} className="muted">Nothing seen yet.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
