import { CHANNEL, type BlurBox, type ChatCard, type Composition } from "@studio/composition";
import { useState } from "react";
import { api, type Job } from "../api";
import { useJob } from "../hooks";
import { Slider, TimeInput } from "./fields";

/** job errors carry a traceback after the message */
const firstLine = (e: string | null) => (e ?? "failed").split("\n")[0]!;
type Update = (fn: (c: Composition) => Composition) => void;
type Channel = ChatCard["channel"];
interface Draft {
  channel: Channel; sender: string; message: string; first_ms: number; last_ms: number;
  conf: number; frames: number; player_id: string | null; uncertain: boolean; keep: boolean;
}

const uid = (p: string) => `${p}_${Math.random().toString(36).slice(2, 8)}`;
// default chat box of the source frame (VALORANT default HUD, 16:9): adjust to your settings
const CHAT_REGION = { x: 0.01, y: 0.55, w: 0.36, h: 0.3 };

/** In-game chat as cards (manual or read from the video), "hide non-friends", blur boxes. */
export function ChatPanel({ comp, update, projectId, flush, playheadMs, seek }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>;
  playheadMs: () => number; seek: (ms: number) => void;
}) {
  const clip = comp.clip.out_ms - comp.clip.in_ms;
  const roster = comp.roster.players;
  const cards = comp.overlays.filter((o): o is ChatCard => o.type === "chat_card");
  const blurs = comp.overlays.filter((o): o is BlurBox => o.type === "blur_box");
  const [region, setRegion] = useState(CHAT_REGION);
  const [jobId, setJobId] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") {
      const ds = (j.result?.drafts as Omit<Draft, "keep">[]) ?? [];
      setDrafts(ds.map((d) => ({ ...d, keep: !d.uncertain })));
    } else if (j.status === "failed") setErr(firstLine(j.error));
    if (j.status === "succeeded" || j.status === "failed") setJobId(null);
  });

  const setOv = <T extends ChatCard | BlurBox>(id: string, patch: Partial<T>) =>
    update((c) => ((c.overlays = c.overlays.map((o) => (o.id === id ? ({ ...o, ...patch } as typeof o) : o))), c));
  const remove = (id: string) => update((c) => ((c.overlays = c.overlays.filter((o) => o.id !== id)), c));

  const addCard = () => {
    const a = Math.max(0, Math.min(clip - 500, playheadMs()));
    const p = roster[0];
    update((c) => (c.overlays.push({
      id: uid("chat"), type: "chat_card", start_ms: a, end_ms: Math.min(clip, a + 3500),
      sender_username: p?.username ?? "Teammate", sender_player_id: p?.player_id ?? null,
      message: "…", channel: "team", highlight: true, position: "middle",
    }), c));
  };

  const acceptDrafts = () => {
    const keep = (drafts ?? []).filter((d) => d.keep);
    update((c) => {
      for (const d of keep) {
        const end = Math.min(clip, Math.max(d.last_ms + 1500, d.first_ms + 3000));
        c.overlays.push({
          id: uid("chat"), type: "chat_card", start_ms: d.first_ms, end_ms: Math.max(d.first_ms + 200, end),
          sender_username: d.sender, sender_player_id: d.player_id, message: d.message,
          channel: d.channel, highlight: true, position: "middle",
        });
      }
      return c;
    });
    setDrafts(null);
  };

  return (
    <div className="panel-body">
      <h4>Chat cards</h4>
      <p className="muted small">Messages from in-game chat. A sender on the roster shows their agent portrait + name.</p>
      {cards.map((m) => (
        <div className="hook-card" key={m.id}>
          <div className="hook-row">
            <button className="link small" onClick={() => seek(m.start_ms)}>▶</button>
            <TimeInput value={m.start_ms} max={clip - 1} onChange={(v) => setOv<ChatCard>(m.id, { start_ms: v })} />
            →
            <TimeInput value={m.end_ms} max={clip} onChange={(v) => setOv<ChatCard>(m.id, { end_ms: v })} />
            <select value={m.channel} onChange={(e) => setOv<ChatCard>(m.id, { channel: e.target.value as Channel })}
              style={{ color: CHANNEL[m.channel].color }}>
              {(["team", "all", "party"] as const).map((ch) => <option key={ch} value={ch}>{CHANNEL[ch].label}</option>)}
            </select>
            <select value={m.position} onChange={(e) => setOv<ChatCard>(m.id, { position: e.target.value as ChatCard["position"] })}>
              {["top", "middle", "bottom"].map((x) => <option key={x}>{x}</option>)}
            </select>
            <button className="link small danger" onClick={() => remove(m.id)}>remove</button>
          </div>
          <div className="hook-row">
            <select value={m.sender_player_id ?? ""} onChange={(e) => {
              const p = roster.find((x) => x.player_id === e.target.value);
              setOv<ChatCard>(m.id, p ? { sender_player_id: p.player_id, sender_username: p.username } : { sender_player_id: null });
            }}>
              <option value="">not on roster:</option>
              {roster.map((p) => <option key={p.player_id} value={p.player_id}>{p.username}</option>)}
            </select>
            {!m.sender_player_id && (
              <input value={m.sender_username} style={{ width: 150 }} onChange={(e) => setOv<ChatCard>(m.id, { sender_username: e.target.value || "?" })} />
            )}
            <input className="grow" value={m.message} onChange={(e) => setOv<ChatCard>(m.id, { message: e.target.value })} />
            <label className="small"><input type="checkbox" checked={m.highlight} onChange={(e) => setOv<ChatCard>(m.id, { highlight: e.target.checked })} /> highlight</label>
          </div>
        </div>
      ))}
      <button className="secondary small" onClick={addCard}>+ chat card at playhead</button>

      <h4>Read chat from the video</h4>
      <p className="muted small">Reads the chat box with OCR (on this computer) and lists what it found. Nothing is added until you tick and confirm. Lines it is unsure about are marked ⚠ and start unticked.</p>
      <details className="hook-card">
        <summary className="hook-row"><b>Chat box position</b><span className="muted small">fractions of the recording's frame</span></summary>
        <Slider label="left" value={region.x} min={0} max={0.9} step={0.01} onChange={(v) => setRegion({ ...region, x: v, w: Math.min(region.w, 1 - v) })} />
        <Slider label="top" value={region.y} min={0} max={0.9} step={0.01} onChange={(v) => setRegion({ ...region, y: v, h: Math.min(region.h, 1 - v) })} />
        <Slider label="width" value={region.w} min={0.05} max={1 - region.x} step={0.01} onChange={(v) => setRegion({ ...region, w: v })} />
        <Slider label="height" value={region.h} min={0.05} max={1 - region.y} step={0.01} onChange={(v) => setRegion({ ...region, h: v })} />
        <button className="link small" onClick={() => setRegion(CHAT_REGION)}>reset</button>
      </details>
      <button disabled={!!jobId} onClick={async () => {
        setErr(null); setDrafts(null);
        try {
          await flush();
          setJobId((await api.post<Job>(`/projects/${projectId}/ocr/chat`, { region })).id);
        } catch (e) { setErr((e as Error).message); }
      }}>{jobId ? `reading… ${Math.round((job?.progress ?? 0) * 100)}%` : "Read chat"}</button>
      {err && <p className="error small">{err}</p>}
      {drafts && drafts.length === 0 && <p className="small muted">No chat lines found. Check the chat box position.</p>}
      {drafts && drafts.length > 0 && (
        <div className="hook-card">
          {drafts.map((d, i) => {
            const set = (patch: Partial<Draft>) => setDrafts((ds) => ds!.map((x, j) => (j === i ? { ...x, ...patch } : x)));
            return (
              <div className="hook-row" key={i}>
                <input type="checkbox" checked={d.keep} onChange={(e) => set({ keep: e.target.checked })} />
                <button className="link small" onClick={() => seek(d.first_ms)}>{(d.first_ms / 1000).toFixed(1)}s</button>
                <span className="small" style={{ color: CHANNEL[d.channel].color }}>({CHANNEL[d.channel].label})</span>
                <select value={d.player_id ?? ""} onChange={(e) => {
                  const p = roster.find((x) => x.player_id === e.target.value);
                  set(p ? { player_id: p.player_id, sender: p.username } : { player_id: null });
                }}>
                  <option value="">{d.player_id ? "not on roster" : d.sender}</option>
                  {roster.map((p) => <option key={p.player_id} value={p.player_id}>{p.username}</option>)}
                </select>
                <input className="grow" value={d.message} onChange={(e) => set({ message: e.target.value })} />
                <span className={`small ${d.uncertain ? "warn" : "muted"}`} title={`confidence ${d.conf}, seen in ${d.frames} frames`}>
                  {d.uncertain ? "⚠ " : ""}{Math.round(d.conf * 100)}%
                </span>
              </div>
            );
          })}
          <button onClick={acceptDrafts} disabled={!drafts.some((d) => d.keep)}>Add {drafts.filter((d) => d.keep).length} ticked as chat cards</button>
          <button className="link small" onClick={() => setDrafts(null)}>discard</button>
        </div>
      )}

      <h4>Privacy</h4>
      <label className="small"><input type="checkbox" checked={comp.privacy.hide_non_friends}
        onChange={(e) => update((c) => ((c.privacy.hide_non_friends = e.target.checked), c))} /> Hide players who aren't friends on the roster</label>
      {comp.privacy.hide_non_friends && (
        <div className="row">
          {(["rename", "blur"] as const).map((m) => (
            <label key={m} className="radio">
              <input type="radio" checked={comp.privacy.mode === m} onChange={() => update((c) => ((c.privacy.mode = m), c))} />
              {m === "rename" ? "show as Teammate / Enemy / Player" : "blur their name"}
            </label>
          ))}
        </div>
      )}
      <p className="muted small">That covers chat cards, dialogue cards and speaker tags. Names inside the gameplay itself (killfeed, scoreboard) need a blur box:</p>
      {blurs.map((b) => (
        <details className="hook-card" key={b.id} open>
          <summary className="hook-row">
            <button className="link small" onClick={(e) => { e.preventDefault(); seek(b.start_ms); }}>▶</button>
            <TimeInput value={b.start_ms} max={clip - 1} onChange={(v) => setOv<BlurBox>(b.id, { start_ms: v })} />
            →
            <TimeInput value={b.end_ms} max={clip} onChange={(v) => setOv<BlurBox>(b.id, { end_ms: v })} />
            <button className="link small danger" onClick={(e) => { e.preventDefault(); remove(b.id); }}>remove</button>
          </summary>
          <Slider label="left" value={b.x} min={0} max={0.95} step={0.005} onChange={(v) => setOv<BlurBox>(b.id, { x: v })} />
          <Slider label="top" value={b.y} min={0} max={0.95} step={0.005} onChange={(v) => setOv<BlurBox>(b.id, { y: v })} />
          <Slider label="width" value={b.w} min={0.02} max={1} step={0.005} onChange={(v) => setOv<BlurBox>(b.id, { w: v })} />
          <Slider label="height" value={b.h} min={0.01} max={1} step={0.005} onChange={(v) => setOv<BlurBox>(b.id, { h: v })} />
          <Slider label="strength" value={b.strength} min={4} max={80} step={1} onChange={(v) => setOv<BlurBox>(b.id, { strength: v })} fmt={(v) => `${v}px`} />
        </details>
      ))}
      <button className="secondary small" onClick={() => {
        const a = Math.max(0, Math.min(clip - 200, playheadMs()));
        update((c) => (c.overlays.push({ id: uid("blur"), type: "blur_box", start_ms: a, end_ms: clip, x: 0.55, y: 0.12, w: 0.4, h: 0.06, strength: 24 }), c));
      }}>+ blur box from playhead</button>
    </div>
  );
}
