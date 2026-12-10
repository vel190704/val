import { AGENTS } from "@studio/composition";
import { useState } from "react";
import { api, type Player } from "../api";
import { useLoad } from "../hooks";

export function AgentSelect({ value, onChange, allowNone = false }: { value: string | null; onChange: (v: string | null) => void; allowNone?: boolean }) {
  return (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
      {allowNone && <option value="">agent: –</option>}
      {AGENTS.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
    </select>
  );
}

function Row({ p, reload }: { p: Player; reload: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const patch = async (b: Partial<Player>) => {
    try {
      await api.updatePlayer(p.id, b);
      setErr(null);
      reload();
    } catch (e) {
      setErr(String((e as Error).message));
    }
  };
  return (
    <li className="lib-item">
      <div className="grow">
        <input defaultValue={p.username} onBlur={(e) => e.target.value !== p.username && patch({ username: e.target.value })} />
        {err && <p className="error small">{err}</p>}
      </div>
      <AgentSelect value={p.main_agent_id} allowNone onChange={(v) => patch({ main_agent_id: v })} />
      <label className="row small"><input type="checkbox" checked={p.is_friend} onChange={(e) => patch({ is_friend: e.target.checked })} /> friend</label>
      <button className="link small danger" onClick={async () => confirm(`Delete ${p.username}?`) && (await api.deletePlayer(p.id), reload())}>delete</button>
    </li>
  );
}

/** Player profiles: people you play with, reusable across matches (agent = per match). */
export function PlayersPage() {
  const { data, error, reload } = useLoad(() => api.players(), []);
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="narrow">
      <h1>Players</h1>
      <p className="muted small">
        Your squad by in-game name. Which agent someone played is set per Short in its roster; overlays show the agent portrait + username, never a photo.
      </p>
      <div className="row">
        <input placeholder="Name#TAG" value={name} onChange={(e) => setName(e.target.value)} />
        <button disabled={!name.trim()} onClick={async () => {
          try {
            await api.createPlayer({ username: name.trim() });
            setName("");
            setErr(null);
            reload();
          } catch (e) {
            setErr(String((e as Error).message));
          }
        }}>Add player</button>
      </div>
      {(err || error) && <p className="error">{err || error}</p>}
      <ul className="lib-list">{data?.map((p) => <Row key={p.id} p={p} reload={reload} />)}</ul>
    </div>
  );
}
