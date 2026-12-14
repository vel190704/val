import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

interface Short {
  upload_id: string; title: string; project: string | null; video_id: string; privacy: string; uploaded: string;
  views: number | null; likes: number | null; comments: number | null; avg_view_pct: number | null; avg_view_s: number | null;
  curve: [number, number][]; fetched_at: string | null; features: Record<string, string | string[]>;
}
interface Pattern { feature: string; label: string; metric: string; groups: { value: string; n: number; median: number | null }[]; readable: boolean; note: string }
interface Report { shorts: Short[]; retention: boolean; patterns: Pattern[] }

function Curve({ c }: { c: [number, number][] }) {
  if (c.length < 2) return null;
  const pts = c.map(([x, y]) => `${(x * 100).toFixed(1)},${(40 - Math.min(1.5, y) * 26).toFixed(1)}`).join(" ");
  return <svg width={100} height={40} aria-label="audience retention"><polyline points={pts} fill="none" stroke="currentColor" strokeWidth={1.5} /></svg>;
}

/** I2: how uploaded Shorts did next to how they were edited. Fetched on request; patterns are
 * descriptive (with group sizes) and never claim an edit caused the numbers. */
export function AnalyticsPage() {
  const r = useLoad(() => api.get<Report>("/analytics"), []);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (r.error) return <p className="error">{r.error}</p>;
  if (!r.data) return <p className="muted">loading…</p>;
  const { shorts, retention, patterns } = r.data;
  return (
    <div className="narrow">
      <h1>How your Shorts did</h1>
      <p className="muted small">
        Only Shorts uploaded from this app, read from your channel when you click refresh. Views, likes and comments use the access you already gave;
        retention (average % watched, the curve) needs read-only analytics access. A handful of videos can't show what causes views: patterns below say what happened in yours, with how many Shorts each rests on.
      </p>
      <div className="row wrap">
        <button disabled={busy} onClick={async () => {
          setBusy(true); setMsg(null);
          try { const x = await api.post<{ fetched: number }>("/youtube/analytics/refresh"); setMsg(`Updated ${x.fetched} Short${x.fetched === 1 ? "" : "s"}.`); r.reload(); }
          catch (e) { setMsg((e as Error).message); }
          setBusy(false);
        }}>{busy ? "fetching…" : "Refresh from YouTube"}</button>
        {!retention && <button className="secondary small" onClick={async () => {
          try { window.open((await api.post<{ auth_url: string }>("/youtube/analytics/connect")).auth_url, "_blank", "noopener"); }
          catch (e) { setMsg((e as Error).message); }
        }}>Allow retention (read-only analytics)…</button>}
        {msg && <span className="small muted">{msg}</span>}
      </div>
      {shorts.length === 0 ? <p className="muted">No Shorts uploaded from the app yet.</p> : (
        <table className="exports small">
          <thead><tr><th>Short</th><th>views</th><th>likes</th><th>comments</th><th>avg watched</th><th>retention</th><th>edit</th></tr></thead>
          <tbody>
            {shorts.map((s) => (
              <tr key={s.upload_id}>
                <td><a href={`https://studio.youtube.com/video/${s.video_id}/analytics`} target="_blank" rel="noreferrer">{s.title}</a><br /><span className="muted">{s.privacy} · {new Date(s.uploaded).toLocaleDateString()}</span></td>
                <td>{s.views ?? "—"}</td><td>{s.likes ?? "—"}</td><td>{s.comments ?? "—"}</td>
                <td>{s.avg_view_pct != null ? `${s.avg_view_pct.toFixed(0)} %` : "—"}</td>
                <td><Curve c={s.curve} /></td>
                <td className="muted">{Object.entries(s.features).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join("+") : v}`).join(" · ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {patterns.length > 0 && (
        <>
          <h4>Patterns</h4>
          <ul className="small">
            {patterns.map((p) => (
              <li key={p.feature + p.metric} className={p.readable ? "" : "muted"}>
                <b>{p.label}</b> ({p.metric.replace(/_/g, " ")}): {p.groups.map((g) => `${g.value} n=${g.n} median ${g.median ?? "—"}`).join("; ")}. {p.note}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
