import type { PlayerRef } from "@remotion/player";
import { msToFrame, type PreviewMedia } from "@studio/composition";
import { useEffect, useRef, useState } from "react";
import { api, type Media } from "../api";
import { AudioPanel } from "./AudioPanel";
import { CaptionsPanel } from "./CaptionsPanel";
import { ClipPanel } from "./ClipPanel";
import { LayoutPanel } from "./LayoutPanel";
import { NarrationPanel } from "./NarrationPanel";
import { Preview } from "./Preview";
import { RenderPanel } from "./RenderPanel";
import { StylePanel } from "./StylePanel";
import { useComposition } from "./useComposition";

const STEPS = [
  ["clip", "1 · Clip"],
  ["layout", "2 · Layout"],
  ["captions", "3 · Captions"],
  ["narration", "4 · Narration"],
  ["audio", "5 · Audio"],
  ["style", "6 · Style"],
  ["render", "7 · Render"],
] as const;
type Step = (typeof STEPS)[number][0];

export function Editor({ projectId, media }: { projectId: string; media: Media }) {
  const { comp, loaded, state, errors, update, replace, flush } = useComposition(projectId);
  const [step, setStep] = useState<Step>("clip");
  const [safeZone, setSafeZone] = useState(true);
  const [preview, setPreview] = useState<PreviewMedia | null>(null);
  const player = useRef<PlayerRef>(null);

  // the preview payload depends on tracks/gains/music: refresh after each save
  useEffect(() => {
    if (state === "saved" || (loaded && comp && !preview)) {
      api.get<{ preview: PreviewMedia | null }>(`/projects/${projectId}/preview`)
        .then((r) => setPreview(r.preview)).catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, loaded, projectId]);

  if (!loaded) return <p className="muted">loading…</p>;
  if (!comp) {
    return (
      <div className="panel">
        <p>Start a Short from <b>{media.original_filename}</b>.</p>
        <button
          disabled={media.status !== "ready"}
          onClick={async () => replace(await api.post(`/projects/${projectId}/composition/init`, { media_id: media.id }))}
        >
          Make a Short from this clip
        </button>
      </div>
    );
  }

  const fps = comp.output.fps;
  const seek = (ms: number) => player.current?.seekTo(msToFrame(ms, fps));
  const playheadMs = () => Math.round(((player.current?.getCurrentFrame() ?? 0) / fps) * 1000);

  return (
    <div className="editor">
      <div className="editor-preview">
        <Preview ref={player} comp={comp} media={preview} safeZone={safeZone} />
        <div className="row small">
          <label><input type="checkbox" checked={safeZone} onChange={(e) => setSafeZone(e.target.checked)} /> safe-zone guide</label>
          <span className={`save ${state}`}>{{ idle: "", dirty: "editing…", saving: "saving…", saved: "saved", error: "not saved" }[state]}</span>
        </div>
        {errors.length > 0 && <ul className="error small">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
      </div>
      <div className="editor-side panel">
        <nav className="steps">
          {STEPS.map(([id, label]) => (
            <button key={id} className={step === id ? "on" : ""} onClick={() => setStep(id)}>{label}</button>
          ))}
        </nav>
        {step === "clip" && <ClipPanel comp={comp} media={media} update={update} />}
        {step === "layout" && <LayoutPanel comp={comp} update={update} />}
        {step === "captions" && (
          <CaptionsPanel comp={comp} projectId={projectId} update={update} seek={seek} playheadMs={playheadMs} />
        )}
        {step === "narration" && <NarrationPanel comp={comp} projectId={projectId} update={update} />}
        {step === "audio" && <AudioPanel comp={comp} media={media} projectId={projectId} update={update} />}
        {step === "style" && <StylePanel comp={comp} update={update} />}
        {step === "render" && <RenderPanel projectId={projectId} flush={flush} />}
      </div>
    </div>
  );
}
