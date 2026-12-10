import type { Composition } from "@studio/composition";
import { useRef } from "react";
import { fmtMs, type Media } from "../api";
import { TimeInput } from "./fields";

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

  const setRange = (inMs: number, outMs: number) =>
    update((c) => {
      c.clip.in_ms = Math.max(0, Math.min(inMs, dur - 100));
      c.clip.out_ms = Math.max(c.clip.in_ms + 100, Math.min(outMs, dur));
      const newLen = c.clip.out_ms - c.clip.in_ms;
      // captions live on the clip timeline: drop/trim those that would fall outside
      c.captions.segments = c.captions.segments
        .filter((s) => s.start_ms < newLen)
        .map((s) => ({ ...s, end_ms: Math.min(s.end_ms, newLen) }))
        .filter((s) => s.end_ms > s.start_ms);
      return c;
    });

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
      {len > 60000 && (
        <p className="warn small">
          Over 60 s. Shorts can be up to 3 min, but funny moments usually land best under 30 s.
        </p>
      )}
    </div>
  );
}
