import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

interface Preset { id: string; name: string; parts: string[]; created_at: string }

/** Save this Short's style as a preset / apply a preset (all or some of its parts). */
export function PresetsSection({ projectId, flush, replace }: { projectId: string; flush: () => Promise<void>; replace: (c: Composition) => void }) {
  const parts = useLoad(() => api.get<Record<string, string>>("/presets/parts"), []);
  const list = useLoad(() => api.get<Preset[]>("/presets"), []);
  const [saving, setSaving] = useState(false);
  const [name, setName] = useState("");
  const [pick, setPick] = useState<Set<string>>(new Set(["layout", "captions_style", "memes", "transition", "intro_outro", "branding"]));
  const [open, setOpen] = useState<string | null>(null);
  const [only, setOnly] = useState<Set<string>>(new Set());
  const [msg, setMsg] = useState<string | null>(null);
  const toggle = (s: Set<string>, k: string) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; };
  const label = (k: string) => parts.data?.[k] ?? k;
  const run = async (fn: () => Promise<void>) => {
    setMsg(null);
    try { await flush(); await fn(); list.reload(); } catch (e) { setMsg((e as Error).message); }
  };

  return (
    <>
      <h4>Presets</h4>
      <p className="muted small">A preset is a saved style (layout, captions, memes, transitions…) to reuse on other Shorts. The brand kit is still what new projects start with.</p>
      <ul className="small">
        {list.data?.map((p) => (
          <li key={p.id}>
            <b>{p.name}</b> <span className="muted">{p.parts.length} part{p.parts.length > 1 ? "s" : ""}</span>{" "}
            <button className="link small" onClick={() => { setOpen(open === p.id ? null : p.id); setOnly(new Set(p.parts)); }}>apply…</button>
            <button className="link small danger" onClick={() => run(() => api.del(`/presets/${p.id}`))}>delete</button>
            {open === p.id && (
              <div className="hook-card">
                {p.parts.map((k) => (
                  <label key={k}><input type="checkbox" checked={only.has(k)} onChange={() => setOnly(toggle(only, k))} /> {label(k)}</label>
                ))}
                <button className="small" disabled={!only.size} onClick={() => run(async () => {
                  const r = await api.post<{ composition: Composition; notes: string[] }>(`/projects/${projectId}/presets/${p.id}/apply`, { parts: [...only] });
                  replace(r.composition);
                  setOpen(null);
                  setMsg(`Applied “${p.name}” (the edit before is in Versions; ↶ undo works too).${r.notes.length ? " " + r.notes.join(". ") + "." : ""}`);
                })}>apply {only.size === p.parts.length ? "all" : `${only.size} part${only.size > 1 ? "s" : ""}`}</button>
              </div>
            )}
          </li>
        ))}
        {list.data && !list.data.length && <li className="muted">No presets yet.</li>}
      </ul>
      <button className="secondary small" onClick={() => setSaving((s) => !s)}>{saving ? "cancel" : "Save this Short's style as a preset…"}</button>
      {saving && parts.data && (
        <div className="hook-card">
          <input placeholder="preset name (e.g. Replay dual POV)" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
          {Object.entries(parts.data).map(([k, l]) => (
            <label key={k}><input type="checkbox" checked={pick.has(k)} onChange={() => setPick(toggle(pick, k))} /> {l}</label>
          ))}
          <p className="muted small">Left out automatically: the recordings, which players the POV tags name, caption text, the clip and hooks, and files that belong only to this project (a preset uses library files only).</p>
          <button className="small" disabled={!name.trim() || !pick.size} onClick={() => run(async () => {
            const r = await api.post<Preset & { notes: string[] }>("/presets", { name: name.trim(), project_id: projectId, parts: [...pick] });
            setSaving(false);
            setName("");
            setMsg(`Preset saved.${r.notes.length ? " " + r.notes.join(". ") + "." : ""}`);
          })}>save preset</button>
        </div>
      )}
      {msg && <p className="small">{msg}</p>}
    </>
  );
}
