import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

interface Pair { a: string; b: string; overlap: number; level: string; evidence: string[] }
interface Rec { project_id: string; media_id: string; name: string; start_s: number; end_s: number; banners: number; analysed: boolean | null }
interface Group {
  key: string; level: string; project_ids: string[]; recordings: Rec[]; pairs: Pair[]; caveat: string;
  projects: { id: string; title: string; origin: string | null; rendered: boolean }[];
}

const LEVEL: Record<string, string> = {
  weak: "possible: file times only", supported: "likely: file times + HUD agree", contradicted: "doubtful: the HUD disagrees",
};

/** J2: recordings made at the same time, suggested as one match. Nothing is grouped until you
 * merge; only drafts from a watched folder (never rendered) can be merged into another project. */
export function MatchesPage() {
  const groups = useLoad(() => api.get<Group[]>("/match-groups"), []);
  const [main, setMain] = useState<Record<string, string>>({});
  const [err, setErr] = useState<string | null>(null);
  if (groups.error) return <p className="error">{groups.error}</p>;
  if (!groups.data) return <p className="muted">loading…</p>;
  const run = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try { await fn(); groups.reload(); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="narrow">
      <h1>Matches</h1>
      <p className="muted small">
        Recordings from different projects whose times overlap by at least half are suggested as one match (several POVs).
        File times are weak evidence: when the HUD of both recordings has been read, their round and spike banners are lined up as a second check.
        Merging moves the drafts' recordings into the project you pick, where you can use them as teammate POVs. Nothing is deleted.
      </p>
      {err && <p className="error small">{err}</p>}
      {groups.data.length === 0 && <p className="muted">No overlapping recordings across projects.</p>}
      {groups.data.map((g) => {
        const target = main[g.key] ?? g.projects[0]?.id;
        const mergeable = g.projects.filter((p) => p.id !== target && p.origin === "watch" && !p.rendered);
        const stays = g.projects.filter((p) => p.id !== target && !(p.origin === "watch" && !p.rendered));
        return (
          <section key={g.key} className="panel">
            <h3>{LEVEL[g.level] ?? g.level}</h3>
            <ul className="list small">
              {g.recordings.map((r) => (
                <li key={r.media_id}>
                  <b>{r.name}</b> · {new Date(r.start_s * 1000).toLocaleTimeString()}–{new Date(r.end_s * 1000).toLocaleTimeString()}
                  {" "}· <a href={`#/p/${r.project_id}`}>{g.projects.find((p) => p.id === r.project_id)?.title ?? "project"}</a>
                  <span className="muted"> · {r.analysed === false ? "HUD not read" : `${r.banners} round / spike banner${r.banners === 1 ? "" : "s"} read`}</span>
                </li>
              ))}
            </ul>
            <ul className="small muted">
              {g.pairs.flatMap((p) => p.evidence).filter((x, i, a) => a.indexOf(x) === i).map((e) => <li key={e}>{e}</li>)}
              <li>{g.caveat}</li>
            </ul>
            <div className="row small">
              <label>merge into <select value={target} onChange={(e) => setMain({ ...main, [g.key]: e.target.value })}>
                {g.projects.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
              </select></label>
              <button disabled={!mergeable.length} onClick={() => {
                const msg = g.level === "contradicted"
                  ? "The HUD suggests these are different matches. Merge anyway?"
                  : `Move the recordings of ${mergeable.length} draft(s) into this project?`;
                if (confirm(msg)) run(() => api.post("/match-groups/merge", { main_project_id: target, project_ids: mergeable.map((p) => p.id) }));
              }}>Merge {mergeable.length} draft{mergeable.length === 1 ? "" : "s"}</button>
              <button className="link" onClick={() => run(() => api.post("/match-groups/dismiss", { key: g.key }))}>not the same match</button>
            </div>
            {stays.length > 0 && <p className="muted small">Not merged (made by hand or already rendered): {stays.map((p) => p.title).join(", ")}. Add their recordings yourself if you want them here.</p>}
          </section>
        );
      })}
    </div>
  );
}
