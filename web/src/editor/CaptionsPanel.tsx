import { ProfanitySection } from "./ProfanitySection";
import type { CaptionSegment, Composition } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs, type Job } from "../api";
import { useJob } from "../hooks";
import { JobBar } from "../components/JobBar";
import { TimeInput } from "./fields";

const MODELS = ["tiny", "base", "small", "medium", "large-v3"];

export function CaptionsPanel({
  comp,
  projectId,
  update,
  seek,
  playheadMs,
}: {
  comp: Composition;
  projectId: string;
  update: (fn: (c: Composition) => Composition) => void;
  seek: (ms: number) => void;
  playheadMs: () => number;
}) {
  const [model, setModel] = useState("");
  const [language, setLanguage] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [draft, setDraft] = useState<CaptionSegment[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") setDraft((j.result?.segments as CaptionSegment[]) ?? []);
  });
  const dur = comp.clip.out_ms - comp.clip.in_ms;
  const sourceTracks = comp.audio.tracks.filter((t) => t.kind === "source" || t.kind === "speaker");
  const players = comp.roster.players;
  const nameOf = (label: string | null, id: string) => {
    const pl = label?.startsWith("player:") ? players.find((p) => p.player_id === label.slice(7)) : null;
    return pl ? `🎙 ${pl.username}` : (label ?? id);
  };
  const chosen = comp.captions.transcript_track_ids;

  const run = async () => {
    setErr(null);
    setDraft(null);
    try {
      const j = await api.post<Job>(`/projects/${projectId}/transcribe`, {
        track_ids: chosen, model: model || null, language: language || null,
      });
      setJobId(j.id);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const setSeg = (id: string, patch: Partial<CaptionSegment>) =>
    update((c) => {
      c.captions.segments = c.captions.segments
        .map((s) => (s.id === id ? { ...s, ...patch } : s))
        .sort((a, b) => a.start_ms - b.start_ms);
      return c;
    });

  const editText = (s: CaptionSegment, text: string) => {
    // keep word timings only while the words still match the text
    const same = s.words.map((w) => w.w).join(" ") === text;
    setSeg(s.id, { text, words: same ? s.words : [] });
  };

  const addAtPlayhead = () =>
    update((c) => {
      const t = Math.min(playheadMs(), dur - 200);
      const id = `m${Date.now().toString(36)}`;
      c.captions.segments = [...c.captions.segments, {
        id, start_ms: t, end_ms: Math.min(dur, t + 1200), text: "NEW CAPTION", words: [],
        speaker_player_id: null, uncertain: false,
      }].sort((a, b) => a.start_ms - b.start_ms);
      return c;
    });

  return (
    <div className="panel-body">
      <label className="row">
        <input type="checkbox" checked={comp.captions.enabled}
          onChange={(e) => update((c) => ((c.captions.enabled = e.target.checked), c))} />
        Show captions
      </label>
      <h4>Caption the comms</h4>
      <div className="row wrap">
        {sourceTracks.map((t) => (
          <label key={t.id}>
            <input type="checkbox" checked={chosen.includes(t.id)}
              onChange={(e) => update((c) => {
                const set = new Set(c.captions.transcript_track_ids);
                if (e.target.checked) set.add(t.id);
                else set.delete(t.id);
                c.captions.transcript_track_ids = [...set];
                return c;
              })} />{" "}
            {nameOf(t.label, t.id)}
          </label>
        ))}
      </div>
      {players.length > 0 && (
        <label className="row small">
          <input type="checkbox" checked={comp.captions.speaker_labels}
            onChange={(e) => update((c) => ((c.captions.speaker_labels = e.target.checked), c))} />
          Show who's talking (agent portrait + username) above lines with a speaker
        </label>
      )}
      <div className="row wrap">
        <select value={model} onChange={(e) => setModel(e.target.value)} aria-label="Whisper model">
          <option value="">model: default</option>
          {MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
        <select value={language} onChange={(e) => setLanguage(e.target.value)} aria-label="Language">
          <option value="">language: auto</option>
          <option value="en">English</option>
          <option value="hi">Hindi</option>
          <option value="ta">Tamil</option>
        </select>
        <button onClick={run} disabled={!chosen.length || job?.status === "running" || job?.status === "queued"}>
          Transcribe
        </button>
      </div>
      <JobBar job={job} onRetry={(j) => setJobId(j.id)} />
      {err && <p className="error">{err}</p>}
      {draft && (
        <div className="draft">
          <p>
            Draft: <b>{draft.length}</b> lines
            {draft.some((d) => d.uncertain) && (
              <span className="warn"> · {draft.filter((d) => d.uncertain).length} unsure (check them)</span>
            )}
          </p>
          <ul className="small">
            {draft.slice(0, 6).map((d) => (
              <li key={d.id} className={d.uncertain ? "warn" : ""}>{fmtMs(d.start_ms)} {d.text}</li>
            ))}
            {draft.length > 6 && <li className="muted">…</li>}
          </ul>
          <div className="row">
            <button onClick={() => {
              update((c) => {
                c.captions.segments = draft;
                c.captions.source = "transcript";
                return c;
              });
              setDraft(null);
            }}>Use these captions (replace)</button>
            <button className="secondary" onClick={() => setDraft(null)}>Discard</button>
          </div>
        </div>
      )}
      <h4>Lines ({comp.captions.segments.length})</h4>
      <p className="muted small">
        Click a word to emphasise it. Lines Whisper was unsure about are marked ⚠. Edit the text
        freely: nothing is published without you.
      </p>
      <div className="segments">
        {comp.captions.segments.map((s) => (
          <div key={s.id} className={`seg ${s.uncertain ? "uncertain" : ""}`}>
            <div className="row">
              <button className="link small" onClick={() => seek(s.start_ms)} title="jump preview here">▶</button>
              <TimeInput label="start" value={s.start_ms} max={dur}
                onChange={(v) => setSeg(s.id, { start_ms: v, end_ms: Math.max(s.end_ms, v + 100) })} />
              <TimeInput label="end" value={s.end_ms} max={dur}
                onChange={(v) => v > s.start_ms && setSeg(s.id, { end_ms: v })} />
              {s.uncertain && <span className="warn" title="low confidence">⚠</span>}
              {players.length > 0 && (
                <select className="small" value={s.speaker_player_id ?? ""} title="who says this line"
                  onChange={(e) => setSeg(s.id, { speaker_player_id: e.target.value || null })}>
                  <option value="">speaker: ?</option>
                  {players.map((p) => <option key={p.player_id} value={p.player_id}>{p.username}</option>)}
                </select>
              )}
              {s.speaker_player_id && (
                <button className="link small" title="show this line as a dialogue card instead" onClick={() => update((c) => {
                  c.overlays.push({ id: `d_${s.id}`, type: "player_dialogue", player_id: s.speaker_player_id!, text: s.text,
                    caption_segment_id: s.id, position: "top", start_ms: s.start_ms, end_ms: s.end_ms });
                  c.captions.segments = c.captions.segments.filter((x) => x.id !== s.id);
                  return c;
                })}>→ card</button>
              )}
              <button className="link small" onClick={() => update((c) => {
                c.captions.segments = c.captions.segments.filter((x) => x.id !== s.id);
                return c;
              })}>delete</button>
            </div>
            <input className="seg-text" value={s.text} onChange={(e) => editText(s, e.target.value)} />
            {s.words.length > 0 && (
              <div className="words">
                {s.words.map((w, i) => (
                  <button key={i} className={`chip ${w.emph ? "on" : ""}`}
                    onClick={() => setSeg(s.id, {
                      words: s.words.map((x, j) => (j === i ? { ...x, emph: !x.emph } : x)),
                      uncertain: false,
                    })}>
                    {w.w}
                  </button>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
      <button className="secondary" onClick={addAtPlayhead}>+ Add caption at playhead</button>
      <ProfanitySection comp={comp} update={update} />
    </div>
  );
}
