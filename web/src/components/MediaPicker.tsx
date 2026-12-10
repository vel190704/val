import { useState } from "react";
import { api, fmtBytes, uploadFile, type Job, type Media } from "../api";
import { useLoad } from "../hooks";

type Added = Media & { job: Job };

const VIDEO_EXTS = [".mkv", ".mp4", ".mov", ".webm", ".avi", ".m4v", ".ts", ".flv"];
const isVideo = (n: string) => VIDEO_EXTS.some((e) => n.toLowerCase().endsWith(e));

/** Pick a clip: browse local folders (reference mode, default) or upload (copy mode). */
export function MediaPicker({
  projectId,
  onAdded,
}: {
  projectId: string;
  onAdded: (m: Added) => void;
}) {
  const [path, setPath] = useState<string | undefined>(undefined);
  const { data, error } = useLoad(() => api.fs(path), [path]);
  const [copy, setCopy] = useState(false);
  const [upload, setUpload] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const add = async (p: string) => {
    setErr(null);
    try {
      onAdded(await api.addLocal(projectId, p, copy));
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const onFile = async (f: File | undefined) => {
    if (!f) return;
    setErr(null);
    setUpload(0);
    try {
      onAdded(await uploadFile(projectId, f, setUpload));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setUpload(null);
    }
  };

  return (
    <div className="picker">
      <h3>Add a recording</h3>
      <p className="muted small">
        Pick a file from your clips folder. It is read in place (not copied), so it can live on
        the Windows partition. Allowed folders: <code>STUDIO_SOURCE_ROOTS</code>.
      </p>
      <div className="fs">
        <div className="fs-path">
          {data?.parent !== undefined && data?.path && (
            <button className="link" onClick={() => setPath(data.parent ?? undefined)}>
              ↑ up
            </button>
          )}
          <code>{data?.path ?? "folders"}</code>
        </div>
        {error && <p className="error">{error}</p>}
        <ul>
          {data?.entries.filter((e) => e.is_dir || isVideo(e.name)).map((e) => (
            <li key={e.path}>
              {e.is_dir ? (
                <button className="link" onClick={() => setPath(e.path)}>
                  📁 {e.name}
                </button>
              ) : (
                <button className="link" onClick={() => add(e.path)} title="Add this clip">
                  🎞 {e.name} <span className="muted">{fmtBytes(e.size_bytes)}</span>
                </button>
              )}
            </li>
          ))}
          {data?.entries.length === 0 && <li className="muted">no video files here</li>}
        </ul>
      </div>
      <label className="small">
        <input type="checkbox" checked={copy} onChange={(e) => setCopy(e.target.checked)} /> copy
        into storage instead of referencing
      </label>
      <div className="upload">
        <span className="muted small">or upload a file:</span>{" "}
        <input
          type="file"
          accept="video/*,.mkv"
          disabled={upload !== null}
          onChange={(e) => onFile(e.target.files?.[0])}
        />
        {upload !== null && <span> uploading {Math.round(upload * 100)}%</span>}
      </div>
      {err && <p className="error">{err}</p>}
    </div>
  );
}
