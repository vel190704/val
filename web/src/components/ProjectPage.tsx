import { useState } from "react";
import { api, type Job, type Media } from "../api";
import { useJob, useLoad } from "../hooks";
import { JobBar } from "./JobBar";
import { MediaInfo } from "./MediaCard";
import { MediaPicker } from "./MediaPicker";

export function ProjectPage({ projectId }: { projectId: string }) {
  const project = useLoad(() => api.project(projectId), [projectId]);
  const media = useLoad(() => api.media(projectId), [projectId]);
  const [ingestJobId, setIngestJobId] = useState<string | null>(null);
  const ingest = useJob(ingestJobId, () => media.reload());
  const current: Media | undefined = media.data?.[media.data.length - 1];

  const onAdded = (m: Media & { job: Job }) => {
    setIngestJobId(m.job.id);
    media.reload();
  };

  return (
    <div className="project">
      <h1>{project.data?.title ?? "…"}</h1>
      {project.error && <p className="error">{project.error}</p>}
      <div className="cols">
        <section className="panel">
          {current?.proxy_url ? (
            <video className="proxy" src={current.proxy_url} controls preload="metadata" />
          ) : (
            <div className="placeholder">
              {current ? "Building preview…" : "Add a recording to start"}
            </div>
          )}
          <JobBar job={ingest} onRetry={(j) => setIngestJobId(j.id)} />
        </section>
        <aside className="panel">
          {current ? (
            <MediaInfo
              media={current}
              onChange={(m) => media.setData((ms) => ms?.map((x) => (x.id === m.id ? m : x)) ?? null)}
            />
          ) : null}
          <MediaPicker projectId={projectId} onAdded={onAdded} />
        </aside>
      </div>
    </div>
  );
}
