import { useState } from "react";
import { api, LIBRARY_KINDS, type LibraryItem, type LibraryKind } from "../api";
import { LibraryAdd, Thumb } from "../components/LibraryPage";
import { useLoad } from "../hooks";

/** Pick a library item of the given kinds (or add a new one inline). */
export function LibraryPicker({ kinds, onPick, label = "Use" }: { kinds: LibraryKind[]; onPick: (it: LibraryItem) => void; label?: string }) {
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const { data, error, reload } = useLoad(async () => {
    const all = await Promise.all(kinds.map((k) => api.library(k, q || undefined)));
    return all.flat();
  }, [kinds.join(), q]);
  return (
    <div className="lib-picker">
      <div className="row">
        <input placeholder="search" value={q} onChange={(e) => setQ(e.target.value)} />
        <button className="secondary" onClick={() => setAdding((a) => !a)}>{adding ? "close" : "+ add new"}</button>
      </div>
      {adding && <LibraryAdd kind={kinds.length === 1 ? kinds[0] : undefined} onAdded={(it) => { setAdding(false); reload(); onPick(it); }} />}
      {error && <p className="error">{error}</p>}
      {data && data.length === 0 && !adding && (
        <p className="muted small">No {kinds.map((k) => LIBRARY_KINDS.find(([x]) => x === k)?.[1].toLowerCase()).join(" / ")} in the library yet.</p>
      )}
      <ul className="lib-grid">
        {data?.map((it) => (
          <li key={it.id} title={`${it.name} · ${it.licence}`}>
            <Thumb it={it} size={64} />
            <span className="small ellipsis">{it.name}</span>
            <button className="small" onClick={() => onPick(it)}>{label}</button>
          </li>
        ))}
      </ul>
    </div>
  );
}
