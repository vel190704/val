import { useState } from "react";
import { api, fmtBytes } from "../api";
import { useLoad } from "../hooks";

/** Browse STUDIO_SOURCE_ROOTS and pick a file whose extension is in `exts`. */
export function FilePicker({ exts, onPick }: { exts: string[]; onPick: (path: string) => void }) {
  const [path, setPath] = useState<string | undefined>();
  const { data, error } = useLoad(() => api.fs(path), [path]);
  const ok = (n: string) => exts.some((e) => n.toLowerCase().endsWith(e));
  return (
    <div className="fs">
      <div className="fs-path">
        {data?.path && (
          <button className="link" onClick={() => setPath(data.parent ?? undefined)}>
            ↑ up
          </button>
        )}
        <code>{data?.path ?? "folders"}</code>
      </div>
      {error && <p className="error">{error}</p>}
      <ul>
        {data?.entries
          .filter((e) => e.is_dir || ok(e.name))
          .map((e) => (
            <li key={e.path}>
              <button className="link" onClick={() => (e.is_dir ? setPath(e.path) : onPick(e.path))}>
                {e.is_dir ? "📁" : "🎵"} {e.name}{" "}
                {!e.is_dir && <span className="muted">{fmtBytes(e.size_bytes)}</span>}
              </button>
            </li>
          ))}
      </ul>
    </div>
  );
}
