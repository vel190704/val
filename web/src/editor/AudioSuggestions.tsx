// F6: "Suggest audio" — mood, music (with licence), beat alignment, drops, SFX and level, each with its reasons.
import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api, fmtMs } from "../api";
import { applyAudio, canApply, isApplied, removeDrop, type AudioResponse, type AudioSuggestion } from "./audioChoice";
import { useVariantQuery } from "./variantMode";

type Update = (fn: (c: Composition) => Composition) => void;
const KIND: Record<AudioSuggestion["kind"], string> = {
  music: "Music", align: "Beat", drop: "Drop", sfx: "Sound effect", level: "Level", beat_note: "Beat",
};

export function AudioSuggestions({ comp, update, projectId, flush, seek, seekOut }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>;
  seek: (clipMs: number) => void; seekOut: (outMs: number) => void;
}) {
  const vq = useVariantQuery();
  const [res, setRes] = useState<AudioResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async () => {
    setBusy(true); setErr(null);
    try { await flush(); setRes(await api.post<AudioResponse>(`/projects/${projectId}/audio/recommend${vq}`, {})); }
    catch (e) { setErr(String(e)); } finally { setBusy(false); }
  };
  const apply = async (s: AudioSuggestion) => {
    if (s.requires_confirm && !window.confirm(`Replace your music with "${s.title}"? (${s.licence ?? "licence unknown"})`)) return;
    await flush();
    await api.post(`/projects/${projectId}/versions`, { label: `before audio suggestion (${s.kind})` }).catch(() => undefined);
    update((c) => applyAudio(c, s, true));
  };
  const at = (s: AudioSuggestion) =>
    s.kind === "beat_note" ? () => seekOut(s.data.out_ms as number)
      : typeof s.data.start_ms === "number" ? () => seek(s.data.start_ms as number) : null;
  const drops = comp.audio.music?.drops ?? [];
  const sm = res?.summary;

  return (
    <div className="hook-card">
      <div className="hook-row">
        <b>Suggestions</b>
        <span className="muted small">from what happened in the clip; nothing changes until you apply</span>
        <button disabled={busy} onClick={run}>{busy ? "Listening…" : res ? "Look again" : "Suggest audio"}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {sm && (
        <p className="small">
          Mood: <b>{sm.mood ?? "unknown"}</b>
          {sm.mood_reasons[0] && <span className="muted"> — {sm.mood_reasons[0]}</span>}
          {sm.speech && <span className="muted"> · speech: {sm.speech_reason}</span>}
          {sm.music && <><br />Your music: <b>{sm.music.name}</b> <span className="muted">({sm.music.licence || "no licence noted"}{sm.music.analysed ? `, ${sm.music.bpm} bpm` : ", not analysed"})</span></>}
        </p>
      )}
      {res?.notes.map((n) => <p key={n} className="muted small">{n}</p>)}
      {res && !res.suggestions.length && <p className="muted small">Nothing to suggest for this clip.</p>}
      {res?.suggestions.map((s, i) => {
        const go = at(s);
        return (
          <div key={i} className="hook-row small" title={[...s.reasons, ...(s.evidence_ids.length ? [`evidence: ${s.evidence_ids.join(", ")}`] : [])].join("\n")}>
            <span className="muted">{KIND[s.kind]}</span>
            <b className="ellipsis">{s.title}</b>
            <span className="muted ellipsis">{s.reasons[0]}</span>
            {s.licence && <span className="muted ellipsis">licence: {s.licence}</span>}
            {s.warnings.map((w) => <span key={w} className="warn" title={w}>⚠</span>)}
            {go && <button className="link small" onClick={go}>▶</button>}
            {s.kind === "beat_note" ? null : isApplied(comp, s) ? <span className="muted">applied</span>
              : s.needs_music && !comp.audio.music ? <span className="muted">needs music</span>
              : <button className="small" disabled={!canApply(comp, s)} onClick={() => apply(s)}>{s.requires_confirm ? "Replace…" : "Apply"}</button>}
          </div>
        );
      })}
      {drops.length > 0 && (
        <div className="small">
          <b>Music drops</b> <span className="muted">(the music is silent here)</span>
          {drops.map((d, i) => (
            <div key={i} className="hook-row">
              <span>{fmtMs(d.start_ms)}–{fmtMs(d.end_ms)}</span>
              <button className="link small" onClick={() => seek(d.start_ms)}>▶</button>
              <button className="link small danger" onClick={() => update((c) => removeDrop(c, i))}>remove</button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
