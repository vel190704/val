import { agentById, type Composition, type PlayerDialogue } from "@studio/composition";
import { useState } from "react";
import { api, type Job } from "../api";
import { AgentSelect } from "../components/PlayersPage";
import { useJob, useLoad } from "../hooks";
import { FilePicker } from "./FilePicker";
import { TimeInput } from "./fields";
import { OffsetControl } from "./OffsetControl";

type Update = (fn: (c: Composition) => Composition) => void;
const AUDIO_EXTS = [".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"];

/** Match roster (who played which agent), per-speaker comms files, dialogue cards. */
export function RosterPanel({ comp, update, projectId, flush, seek }: { comp: Composition; update: Update; projectId: string; flush: () => Promise<void>; seek: (ms: number) => void }) {
  const profiles = useLoad(() => api.players(), []);
  const [newName, setNewName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [speakerFor, setSpeakerFor] = useState<string | null>(null);
  const [ingest, setIngest] = useState<{ jobId: string; mediaId: string; playerId: string } | null>(null);
  const roster = comp.roster.players;
  const inRoster = new Set(roster.map((p) => p.player_id));
  const clip = comp.clip.out_ms - comp.clip.in_ms;

  const addToRoster = (id: string, username: string, agent: string | null) =>
    update((c) => (c.roster.players.push({ player_id: id, username, agent_id: agent ?? "jett", is_friend: true, team: "ally" }), c));

  useJob(ingest?.jobId, (j: Job) => {
    if (!ingest) return;
    if (j.status === "succeeded") {
      update((c) => {
        const id = `spk_${ingest.mediaId.slice(0, 8)}`;
        c.audio.tracks.push({
          id, kind: "speaker", source_id: null, stream_index: null,
          asset_id: ingest.mediaId, path: null, label: `player:${ingest.playerId}`, start_ms: 0,
          gain_db: 0, mute: false, fade_in_ms: 0, fade_out_ms: 0, sync_offset_ms: 0,
        });
        c.captions.transcript_track_ids.push(id); // preselected for transcription
        return c;
      });
      setIngest(null);
    } else if (j.status === "failed") {
      setErr(j.error);
      setIngest(null);
    }
  });

  const speakers = comp.audio.tracks.filter((t) => t.kind === "speaker");
  const cards = comp.overlays.filter((o): o is PlayerDialogue => o.type === "player_dialogue");
  const setCard = (id: string, patch: Partial<PlayerDialogue>) =>
    update((c) => ((c.overlays = c.overlays.map((o) => (o.id === id ? ({ ...o, ...patch } as typeof o) : o))), c));

  return (
    <div className="panel-body">
      <h4>Roster</h4>
      <p className="muted small">Who played which agent in this match. Players come from your <a href="#/players">player list</a>.</p>
      {roster.map((p, i) => (
        <div className="hook-row" key={p.player_id}>
          <span className="agent-dot" style={{ background: agentById(p.agent_id).color }} />
          <b>{p.username}</b>
          <AgentSelect value={p.agent_id} onChange={(v) => update((c) => ((c.roster.players[i]!.agent_id = v ?? "jett"), c))} />
          <select value={p.team} onChange={(e) => update((c) => ((c.roster.players[i]!.team = e.target.value as "ally" | "enemy"), c))}>
            <option value="ally">ally</option>
            <option value="enemy">enemy</option>
          </select>
          <label className="small"><input type="checkbox" checked={p.is_friend} onChange={(e) => update((c) => ((c.roster.players[i]!.is_friend = e.target.checked), c))} /> friend</label>
          <button className="link small" onClick={() => setSpeakerFor(speakerFor === p.player_id ? null : p.player_id)}>+ voice file</button>
          <button className="link small danger" onClick={() => update((c) => {
            c.roster.players = c.roster.players.filter((x) => x.player_id !== p.player_id);
            c.captions.segments = c.captions.segments.map((s) => (s.speaker_player_id === p.player_id ? { ...s, speaker_player_id: null } : s));
            c.overlays = c.overlays.filter((o) => !(o.type === "player_dialogue" && o.player_id === p.player_id));
            const gone = new Set(c.audio.tracks.filter((t) => t.kind === "speaker" && t.label === `player:${p.player_id}`).map((t) => t.id));
            c.audio.tracks = c.audio.tracks.filter((t) => !gone.has(t.id));
            c.captions.transcript_track_ids = c.captions.transcript_track_ids.filter((x) => !gone.has(x));
            return c;
          })}>remove</button>
        </div>
      ))}
      {speakerFor && (
        <div className="lib-picker">
          <p className="small">Pick <b>{roster.find((p) => p.player_id === speakerFor)?.username}</b>'s voice recording (e.g. from a Discord recorder bot, one file per person):</p>
          <FilePicker exts={AUDIO_EXTS} onPick={async (path) => {
            setErr(null);
            try {
              const m = await api.addLocalKind(projectId, path, "speaker");
              setIngest({ jobId: m.job.id, mediaId: m.id, playerId: speakerFor });
              setSpeakerFor(null);
            } catch (e) {
              setErr(String((e as Error).message));
            }
          }} />
        </div>
      )}
      {ingest && <p className="small muted">reading voice file…</p>}
      <div className="row wrap">
        <select value="" onChange={(e) => {
          const p = profiles.data?.find((x) => x.id === e.target.value);
          if (p) addToRoster(p.id, p.username, p.main_agent_id);
        }}>
          <option value="">+ add a player…</option>
          {profiles.data?.filter((p) => !inRoster.has(p.id)).map((p) => <option key={p.id} value={p.id}>{p.username}</option>)}
        </select>
        <input placeholder="or new: Name#TAG" value={newName} onChange={(e) => setNewName(e.target.value)} />
        <button className="secondary" disabled={!newName.trim()} onClick={async () => {
          try {
            const p = await api.createPlayer({ username: newName.trim() });
            setNewName("");
            profiles.reload();
            addToRoster(p.id, p.username, null);
          } catch (e) {
            setErr(String((e as Error).message));
          }
        }}>create + add</button>
      </div>
      {err && <p className="error">{err}</p>}

      {speakers.length > 0 && <h4>Voice files</h4>}
      {speakers.map((t) => {
        const who = roster.find((p) => `player:${p.player_id}` === t.label);
        return (
          <div className="hook-card" key={t.id}>
            <div className="hook-row">
              <b>🎙 {who?.username ?? t.label ?? t.id}</b>
              <label className="small"><input type="checkbox" checked={!t.mute} onChange={(e) => update((c) => ((c.audio.tracks.find((x) => x.id === t.id)!.mute = !e.target.checked), c))} /> in the mix</label>
              <button className="link small danger" onClick={() => update((c) => {
                c.audio.tracks = c.audio.tracks.filter((x) => x.id !== t.id);
                c.captions.transcript_track_ids = c.captions.transcript_track_ids.filter((x) => x !== t.id);
                return c;
              })}>remove</button>
            </div>
            <OffsetControl value={t.sync_offset_ms} projectId={projectId} flush={flush} target={{ track_id: t.id }}
              onChange={(v) => update((c) => ((c.audio.tracks.find((x) => x.id === t.id)!.sync_offset_ms = v), c))} />
          </div>
        );
      })}
      {speakers.length > 0 && <p className="small muted">Voice files are ticked for transcription in <i>Captions</i>: each line from them gets that player as speaker.</p>}

      {cards.length > 0 && <h4>Dialogue cards</h4>}
      {cards.map((d) => (
        <div className="hook-row" key={d.id}>
          <button className="link small" onClick={() => seek(d.start_ms)}>▶</button>
          <TimeInput value={d.start_ms} max={clip - 1} onChange={(v) => setCard(d.id, { start_ms: v })} />
          →
          <TimeInput value={d.end_ms} max={clip} onChange={(v) => setCard(d.id, { end_ms: v })} />
          <select value={d.player_id} onChange={(e) => setCard(d.id, { player_id: e.target.value })}>
            {roster.map((p) => <option key={p.player_id} value={p.player_id}>{p.username}</option>)}
          </select>
          <input className="grow" value={d.text} onChange={(e) => setCard(d.id, { text: e.target.value })} />
          <select value={d.position} onChange={(e) => setCard(d.id, { position: e.target.value as PlayerDialogue["position"] })}>
            {["top", "middle", "bottom"].map((x) => <option key={x}>{x}</option>)}
          </select>
          <button className="link small danger" onClick={() => update((c) => ((c.overlays = c.overlays.filter((o) => o.id !== d.id)), c))}>remove</button>
        </div>
      ))}
      <p className="small muted">Agent portraits: add an image per agent in the <a href="#/library">library</a> (kind “Agent portrait”); otherwise a coloured badge is used.</p>
    </div>
  );
}
