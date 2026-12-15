import { api } from "../api";
import { useLoad } from "../hooks";

interface Item { id: string; title: string; start_ms: number; status: string }
interface Round {
  n: number; start_ms: number; end_ms: number; start_basis: string; end_basis: string;
  result: { side: string | null } | null; spike: { at_ms: number; state: string }[]; note?: string;
  incidents: Item[]; moments: Item[];
}
interface Timeline { notes: string[]; rounds: Round[]; best: (Item & { round: number | null })[] }

const t = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;

/** J2: the main recording's rounds as read off the HUD, with incidents and moments in each. */
export function MatchRounds({ projectId }: { projectId: string }) {
  const d = useLoad(() => api.get<Timeline>(`/projects/${projectId}/match`), [projectId]);
  if (d.error) return null;
  if (!d.data) return null;
  return (
    <details className="small">
      <summary>Match: {d.data.rounds.length ? `${d.data.rounds.length} rounds read` : "rounds not read"}</summary>
      {d.data.notes.map((n) => <p key={n} className="muted">{n}</p>)}
      {d.data.best.length > 0 && <p>Best moments: {d.data.best.map((m) => `${m.title} (${m.round ? `round ${m.round}` : "outside rounds"}, ${t(m.start_ms)})`).join(" · ")}</p>}
      <ol>
        {d.data.rounds.map((r) => (
          <li key={r.n} title={`${r.start_basis} → ${r.end_basis}`}>
            {t(r.start_ms)}–{t(r.end_ms)} · {r.result ? `result: ${r.result.side ?? "read"}` : <span className="muted">{r.note}</span>}
            {r.spike.length > 0 && ` · spike ${r.spike.map((x) => x.state).join(", ")}`}
            {(r.incidents.length > 0 || r.moments.length > 0) && <span className="muted"> · {r.incidents.length} incidents, {r.moments.length} moments</span>}
          </li>
        ))}
      </ol>
    </details>
  );
}
