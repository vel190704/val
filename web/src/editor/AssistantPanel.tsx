import type { Composition } from "@studio/composition";
import { useCallback, useEffect, useState } from "react";
import { api, type Job } from "../api";
import { useJob } from "../hooks";

type TurnStatus = "pending" | "proposed" | "failed" | "accepted" | "partial" | "rejected" | "superseded" | "undone";
interface Turn {
  id: string; n: number; brief: string; status: TurnStatus; job_id: string | null;
  summary: string; patch: unknown[]; changes: string[]; uncertain: string[];
  kept: number[] | null; base_hash: string; error: string;
}
interface Conversation { id: string | null; undone?: boolean; can_undo: boolean; turns: Turn[] }

const IDEAS = [
  ["tighten captions", "Tighten the captions: shorter lines, emphasise the punchline words."],
  ["freeze + replay", "Add a freeze frame and a slowed replay at the payoff moment."],
  ["meme / SFX", "Add a meme or sound effect from my library where it fits the joke."],
  ["make it loop", "Make it loop: cold open with the funniest line, loop-friendly ending."],
] as const;

const OUTCOME: Record<TurnStatus, string> = {
  pending: "thinking…", proposed: "waiting for you", failed: "failed", accepted: "accepted",
  partial: "partly accepted", rejected: "rejected", superseded: "skipped", undone: "undone",
};

/** Edit-by-chat (G4: a conversation). Each brief is a turn; the model sees the earlier turns and
 * which changes were kept, so "make that smaller" refers to the item it added. Every proposal is
 * reviewed (all or the ticked changes); "Undo this conversation" restores the edit as it was
 * before its first accepted change. */
export function AssistantPanel({ projectId, flush, replace }: { comp: Composition; projectId: string; flush: () => Promise<void>; replace: (c: Composition) => void }) {
  const [brief, setBrief] = useState("");
  const [conv, setConv] = useState<Conversation>({ id: null, can_undo: false, turns: [] });
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [keep, setKeep] = useState<boolean[]>([]); // ticks for the open proposal

  const load = useCallback(async () => {
    const c = await api.get<Conversation>(`/projects/${projectId}/assist/session`);
    setConv(c);
    const open = c.turns.find((t) => t.status === "proposed");
    setKeep(open ? open.changes.map(() => true) : []);
  }, [projectId]);
  useEffect(() => { load().catch((e) => setErr((e as Error).message)); }, [load]);

  const pending = conv.turns.find((t) => t.status === "pending");
  useJob(pending?.job_id ?? null, (j: Job) => {
    if (j.status === "succeeded" || j.status === "failed") load().catch((e) => setErr((e as Error).message));
  });
  const open = conv.turns.find((t) => t.status === "proposed");
  const live = conv.id !== null && !conv.undone;

  const send = async (fresh: boolean) => {
    setErr(null); setDone(null);
    try {
      await flush();
      await api.post<Job>(`/projects/${projectId}/assist`, { brief, new_session: fresh });
      setBrief("");
      await load();
    } catch (e) { setErr((e as Error).message); }
  };

  const accept = async (t: Turn) => {
    const n = keep.filter(Boolean).length;
    const all = n === t.changes.length;
    setErr(null);
    try {
      await flush();
      const c = await api.post<Composition>(`/projects/${projectId}/composition/patch`, {
        patch: t.patch, base_hash: t.base_hash, turn_id: t.id,
        keep: all ? null : keep.flatMap((v, i) => (v ? [i] : [])),
      });
      replace(c);
      setDone(`Applied ${n} change${n > 1 ? "s" : ""}${all ? "" : ` of ${t.changes.length}`}. Check the preview; ↶ undo takes it back.`);
      await load();
    } catch (e) { setErr((e as Error).message); }
  };

  return (
    <div className="panel-body">
      <p className="muted small">
        Describe the edit you want, then keep talking: “make that meme smaller”, “undo the replay you added”.
        The assistant (Claude) reads this project, its captions, the moment hints and this conversation, and proposes changes.
        Nothing changes until you accept. It is told not to invent kills or quotes, and lists anything it guessed.
        This sends the project text (not the video) to the Claude API.
      </p>

      {conv.turns.length > 0 && (
        <div className="row wrap small">
          <span className="muted">{conv.undone ? "This conversation was undone; the next brief starts a new one." : `Conversation: ${conv.turns.length} turn${conv.turns.length > 1 ? "s" : ""}`}</span>
          {live && <button className="secondary small" disabled={!!pending} onClick={async () => {
            setErr(null);
            try { await api.post(`/projects/${projectId}/assist/sessions`); await load(); } catch (e) { setErr((e as Error).message); }
          }}>New conversation</button>}
          {conv.can_undo && conv.id && <button className="secondary small" disabled={!!pending} onClick={async () => {
            if (!confirm("Put the edit back as it was before this conversation's first accepted change? Hand edits made since then are undone too (the current state is kept in Versions).")) return;
            setErr(null);
            try {
              await flush();
              replace(await api.post<Composition>(`/assist/sessions/${conv.id}/undo`));
              setDone("Conversation undone. The state before it is restored; the previous one is in Versions.");
              await load();
            } catch (e) { setErr((e as Error).message); }
          }}>Undo this conversation</button>}
        </div>
      )}

      {conv.turns.map((t) => (
        <div key={t.id} className="hook-card">
          <p className="small"><b>You ({t.n}):</b> {t.brief}</p>
          {t.status === "pending" && <p className="small muted">thinking…</p>}
          {t.status === "failed" && <p className="error small">{t.error || "failed"}</p>}
          {t.status !== "pending" && t.status !== "failed" && (
            <>
              <p className="small"><b>Assistant:</b> {t.summary || "Proposed changes"} <span className="muted">· {OUTCOME[t.status]}</span></p>
              {t.uncertain.length > 0 && <ul className="warn small">{t.uncertain.map((u) => <li key={u}>⚠ {u}</li>)}</ul>}
              {t.status === "proposed" ? (
                <>
                  <ul className="small mono changes">
                    {t.changes.map((c, i) => (
                      <li key={i}>
                        <label><input type="checkbox" checked={keep[i] ?? true} onChange={(e) => setKeep((k) => k.map((v, j) => (j === i ? e.target.checked : v)))} /> {c}</label>
                      </li>
                    ))}
                  </ul>
                  {t.changes.length === 0 && <p className="small muted">No changes proposed.</p>}
                  <div className="row">
                    {t.changes.length > 0 && (() => {
                      const n = keep.filter(Boolean).length;
                      return <button disabled={n === 0} onClick={() => accept(t)}>{n === t.changes.length ? "Accept all" : `Accept ${n} selected`}</button>;
                    })()}
                    <button className="secondary" onClick={async () => {
                      setErr(null);
                      try { await api.patch(`/assist/turns/${t.id}`, { status: "rejected" }); await load(); } catch (e) { setErr((e as Error).message); }
                    }}>Reject</button>
                  </div>
                </>
              ) : t.changes.length > 0 && (
                <details className="small"><summary className="muted">{t.changes.length} change{t.changes.length > 1 ? "s" : ""}</summary>
                  <ul className="mono changes">{t.changes.map((c, i) => <li key={i} className={t.kept && !t.kept.includes(i) ? "muted" : ""}>{t.kept && !t.kept.includes(i) ? "✗ " : ""}{c}</li>)}</ul>
                </details>
              )}
            </>
          )}
        </div>
      ))}

      <textarea rows={3} style={{ width: "100%" }} value={brief}
        placeholder={live && conv.turns.length ? "Reply… e.g. make that meme smaller, or move it after the kill" : "e.g. Freeze right when Jett says 'bro what', then replay it slowed down"}
        onChange={(e) => setBrief(e.target.value)} />
      <div className="row wrap">
        <span className="small muted">ideas:</span>
        {IDEAS.map(([label, text]) => <button key={label} className="secondary small" onClick={() => setBrief(text)}>{label}</button>)}
      </div>
      <button disabled={!!pending || brief.trim().length < 3} onClick={() => send(false)}>
        {pending ? "thinking…" : open ? "Send (skips the open proposal)" : live && conv.turns.length ? "Send" : "Propose edits"}
      </button>
      {err && <p className="error small">{err}</p>}
      {done && <p className="small">{done}</p>}
    </div>
  );
}
