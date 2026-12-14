import { describeNote, rebaseClip, type Composition } from "@studio/composition";
import { useRef, useState } from "react";
import { fmtMs, type Media } from "../api";
import { TimeInput } from "./fields";
import { CandidatesPanel } from "./CandidatesPanel";
import { EvidencePanel } from "./EvidencePanel";
import { IncidentsPanel } from "./IncidentsPanel";
import { MomentsFinder } from "./MomentsFinder";

export function ClipPanel({
  comp,
  media,
  update,
}: {
  comp: Composition;
  media: Media;
  update: (fn: (c: Composition) => Composition) => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const dur = media.duration_ms ?? 0;
  const len = comp.clip.out_ms - comp.clip.in_ms;
  const here = () => Math.round((video.current?.currentTime ?? 0) * 1000);

  const [notes, setNotes] = useState<string[]>([]);
  /** E2: a new clip moves captions, overlays, hooks, narration/sfx and music with its start
   * (they stay on the same gameplay moment) and clips them to the new length. One undo step. */
  const setRange = (inMs: number, outMs: number) => {
    const i = Math.max(0, Math.min(inMs, dur - 100));
    const o = Math.max(i + 100, Math.min(outMs, dur));
    if (i === comp.clip.in_ms && o === comp.clip.out_ms) return;
    const r = rebaseClip(comp, i, o);
    setNotes(r.notes.map(describeNote));
    update(() => r.composition);
  };

  return (
    <div className="panel-body">
      <p className="muted small">
        Scrub the full recording, then set the clip. Times are on the source recording.
      </p>
      {media.proxy_url && (
        <video ref={video} className="scrub" src={media.proxy_url} controls preload="metadata" />
      )}
      <div className="row wrap">
        <button className="secondary" onClick={() => setRange(here(), comp.clip.out_ms)}>
          Set IN at playhead
        </button>
        <button className="secondary" onClick={() => setRange(comp.clip.in_ms, here())}>
          Set OUT at playhead
        </button>
        <button
          className="secondary"
          onClick={() => video.current && (video.current.currentTime = comp.clip.in_ms / 1000)}
        >
          Go to IN
        </button>
      </div>
      <div className="row wrap">
        <label>
          IN <TimeInput value={comp.clip.in_ms} max={dur} onChange={(v) => setRange(v, comp.clip.out_ms)} />
        </label>
        <label>
          OUT <TimeInput value={comp.clip.out_ms} max={dur} onChange={(v) => setRange(comp.clip.in_ms, v)} />
        </label>
        <span>
          length <b>{fmtMs(len)}</b> of {fmtMs(dur)}
        </span>
      </div>
      <p className="muted small">
        Captions, memes, hooks and sounds move with the clip's start, so they stay on the same moment.
      </p>
      {notes.length > 0 && (
        <div className="warn small">
          The last change ({notes.length}): {notes.slice(0, 6).join("; ")}
          {notes.length > 6 ? ` … and ${notes.length - 6} more` : ""}. Undo (Ctrl+Z) brings them back.
          <button className="link" onClick={() => setNotes([])}>ok</button>
        </div>
      )}
      <CandidatesPanel projectId={comp.project.id} duration={dur}
        onSeek={(ms) => video.current && (video.current.currentTime = ms / 1000)}
        onUse={(a, b) => setRange(a, b)} />
      <details>
        <summary className="small muted">Signals and evidence (comms scan, incidents, HUD readings)</summary>
      <MomentsFinder mediaId={media.id}
        onSeek={(ms) => video.current && (video.current.currentTime = ms / 1000)}
        onUse={(a, b) => setRange(a, b)} />
      <IncidentsPanel projectId={comp.project.id}
        mediaIds={comp.sources.flatMap((x) => (x.media_id ? [x.media_id] : []))}
        onSeek={(ms) => video.current && (video.current.currentTime = ms / 1000)}
        onUse={(a, b) => setRange(a, b)} />
      <EvidencePanel mediaId={media.id}
        onSeek={(ms) => video.current && (video.current.currentTime = ms / 1000)}
        onUse={(a, b) => setRange(a, Math.min(b, media.duration_ms ?? b))} />
      </details>
      {len > 60000 && (
        <p className="warn small">
          Over 60 s. Shorts can be up to 3 min, but funny moments usually land best under 30 s.
        </p>
      )}
    </div>
  );
}
