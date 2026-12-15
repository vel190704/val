import { useState } from "react";
import { api, type Job, type Media } from "../api";
import { Editor } from "../editor/Editor";
import { useJob, useLoad } from "../hooks";
import { JobBar } from "./JobBar";
import { MediaInfo } from "./MediaCard";
import { MatchRounds } from "./MatchRounds";
import { MediaPicker } from "./MediaPicker";
import { PipelineCard } from "./PipelineCard";

export function ProjectPage({ projectId }: { projectId: string }) {
  const project = useLoad(() => api.project(projectId), [projectId]);
  const media = useLoad(() => api.media(projectId), [projectId]);
  const [ingestJobId, setIngestJobId] = useState<string | null>(null);
  const ingest = useJob(ingestJobId, () => media.reload());
  const [showMedia, setShowMedia] = useState(false);
  const videos = media.data?.filter((m) => m.kind === "video") ?? [];
  // the first ready recording starts the Short; later ones are teammate POVs (the editor
  // follows the composition's my_pov source once there is one)
  const current: Media | undefined = videos.find((v) => v.status === "ready") ?? videos[videos.length - 1];
  const ready = current?.status === "ready";

  const onAdded = (m: Media & { job: Job }) => {
    setIngestJobId(m.job.id);
    media.reload();
  };
  const patch = (m: Media) => media.setData((ms) => ms?.map((x) => (x.id === m.id ? m : x)) ?? null);

  return (
    <div className="project">
      <div className="row between">
        <h1>{project.data?.title ?? "…"}</h1>
        {ready && (
          <button className="secondary" onClick={() => setShowMedia((s) => !s)}>
            {showMedia ? "Back to editor" : "Recording & audio tracks"}
          </button>
        )}
      </div>
      {project.error && <p className="error">{project.error}</p>}
      {videos.length > 0 && <PipelineCard projectId={projectId} />}
      {ready && !showMedia ? (
        <Editor key={projectId} projectId={projectId} videos={videos} fallback={current} />
      ) : (
        <div className="cols">
          <section className="panel">
            {current?.proxy_url ? (
              <video className="proxy" src={current.proxy_url} controls preload="metadata" />
            ) : (
              <div className="placeholder">{current ? "Building preview…" : "Add a recording to start"}</div>
            )}
            <JobBar job={ingest} onRetry={(j) => setIngestJobId(j.id)} />
          </section>
          <aside className="panel">
            {current && <MediaInfo media={current} onChange={patch} />}
            {current && ready && (
              <p className="small muted">
                Label the tracks (game / my_mic / voice_chat) before making the Short: the labels
                pick the default gains and which tracks get captioned.
              </p>
            )}
            {ready && <MatchRounds projectId={projectId} />}
            <MediaPicker projectId={projectId} onAdded={onAdded} />
          </aside>
        </div>
      )}
    </div>
  );
}
