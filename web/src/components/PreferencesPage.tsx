import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

interface Option { value: string; weight: number; accepted: number; rejected: number; shipped: number }
interface Pref { dimension: string; label: string; value: string | null; share: number; events: number; status: string; why: string; options: Option[] }
interface Event { id: string; project_id: string | null; kind: string; action: string; data: Record<string, unknown>; created_at: string }
interface Prefs { preferences: Pref[]; overrides: Record<string, { pin?: string; ignore?: boolean }>; events: number; recent: Event[] }

const STATUS: Record<string, string> = {
  learned: "learned", pinned: "set by you", ignored: "ignored", not_enough: "not enough yet", mixed: "no clear favourite",
};

/** I1/I3: what the app has learned from your choices (all local), why, and your controls:
 * pin a value, ignore a dimension, forget everything. Suggestions only get a small nudge from
 * learned or pinned values, never a rewrite. */
export function PreferencesPage() {
  const d = useLoad(() => api.get<Prefs>("/preferences"), []);
  const [err, setErr] = useState<string | null>(null);
  if (d.error) return <p className="error">{d.error}</p>;
  if (!d.data) return <p className="muted">loading…</p>;
  const { preferences, overrides, recent } = d.data;
  const setOv = async (dim: string, ov: { pin?: string; ignore?: boolean } | null) => {
    setErr(null);
    try {
      const next = { ...overrides };
      if (ov) next[dim] = ov; else delete next[dim];
      await api.put("/preferences/overrides", next);
      d.reload();
    } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="narrow">
      <h1>What the app has learned</h1>
      <p className="muted small">
        From suggestions you accepted or rejected, variants you picked, Shorts you rated and what your finished renders shipped with.
        It stays on this computer. One choice is never a preference: each needs at least 3 observations and a clear majority, and recent ones count more.
        Learned values only nudge the order of suggestions.
      </p>
      {err && <p className="error small">{err}</p>}
      <table className="exports small">
        <thead><tr><th>what</th><th>preference</th><th>why</th><th></th></tr></thead>
        <tbody>
          {preferences.map((p) => (
            <tr key={p.dimension}>
              <td><b>{p.label}</b><br /><span className="muted">{p.events} observation{p.events === 1 ? "" : "s"}</span></td>
              <td>{p.value ?? <span className="muted">—</span>} <span className="muted">· {STATUS[p.status] ?? p.status}</span></td>
              <td className="muted" title={p.options.map((o) => `${o.value}: weight ${o.weight}, ${o.shipped} shipped, ${o.accepted} accepted, ${o.rejected} rejected`).join("\n")}>{p.why}</td>
              <td>
                {p.options.length > 0 && (
                  <select value={overrides[p.dimension]?.pin ?? ""} onChange={(e) => setOv(p.dimension, e.target.value ? { pin: e.target.value } : null)}>
                    <option value="">{overrides[p.dimension]?.pin ? "unpin" : "pin…"}</option>
                    {p.options.map((o) => <option key={o.value} value={o.value}>{o.value}</option>)}
                  </select>
                )}
                {overrides[p.dimension]?.ignore
                  ? <button className="link small" onClick={() => setOv(p.dimension, null)}>use again</button>
                  : <button className="link small" onClick={() => setOv(p.dimension, { ignore: true })}>ignore</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row">
        <button className="link small danger" onClick={async () => {
          if (!confirm("Forget every recorded choice and rating? Pins and ignores are kept.")) return;
          await api.del("/feedback"); d.reload();
        }}>forget everything learned</button>
      </div>
      {recent.length > 0 && (
        <details className="small">
          <summary>Recent observations ({d.data.events} in all)</summary>
          <ul className="mono">
            {recent.map((e) => <li key={e.id}>{new Date(e.created_at).toLocaleString()} · {e.kind} · {e.action} · {JSON.stringify(e.data).slice(0, 140)}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}
