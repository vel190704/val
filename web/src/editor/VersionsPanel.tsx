import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs } from "../api";
import { useLoad } from "../hooks";

interface Version { id: string; label: string; auto: boolean; created_at: string;
  summary: { clip_ms: number; layout: string | null; captions: number; overlays: number; hooks: number } }

const when = (iso: string) => {
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : d.toLocaleString([], { dateStyle: "short", timeStyle: "short" });
};

/** Version history: automatic snapshots + named ones; restoring keeps the current edit first. */
export function VersionsPanel({ projectId, flush, replace, onClose }: {
  projectId: string; flush: () => Promise<void>; replace: (c: Composition) => void; onClose: () => void;
}) {
  const list = useLoad(() => api.get<Version[]>(`/projects/${projectId}/versions`), [projectId]);
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const run = async (fn: () => Promise<void>) => {
    setErr(null);
    try {
      await flush();
      await fn();
      list.reload();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="panel versions">
      <div className="row"><b className="grow">Versions</b><button className="link small" onClick={onClose}>close</button></div>
      <div className="row">
        <input placeholder="name this version (e.g. before memes)" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        <button className="secondary small" disabled={!name.trim()} onClick={() => run(async () => {
          await api.post(`/projects/${projectId}/versions`, { label: name.trim() });
          setName("");
        })}>save version</button>
      </div>
      {err && <p className="error small">{err}</p>}
      <ul className="small version-list">
        {list.data?.map((v) => (
          <li key={v.id} className={v.auto ? "muted" : ""}>
            <span className="grow">
              <b>{when(v.created_at)}</b> {v.auto ? "autosave" : v.label}
              <span className="muted"> · {fmtMs(v.summary.clip_ms)} · {v.summary.layout} · {v.summary.captions} captions · {v.summary.overlays} overlays · {v.summary.hooks} hooks</span>
            </span>
            <button className="link small" onClick={() => run(async () => {
              replace(await api.post<Composition>(`/versions/${v.id}/restore`, {}));
            })}>restore</button>
            {!v.auto && <button className="link small danger" onClick={() => run(() => api.del(`/versions/${v.id}`))}>delete</button>}
          </li>
        ))}
        {list.data && !list.data.length && <li className="muted">No versions yet: they're kept every few minutes while you edit, and before AI edits, presets and restores.</li>}
      </ul>
      <p className="muted small">Restoring keeps the current edit as a version first, and ↶ undo still works.</p>
    </div>
  );
}
