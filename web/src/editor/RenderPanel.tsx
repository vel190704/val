import { fmtMs, type Composition, type HookVariant, type QaWarning } from "@studio/composition";
import { useEffect, useState } from "react";
import { api, type Job } from "../api";
import { JobBar } from "../components/JobBar";
import { useJob, useLoad } from "../hooks";

interface Check { name: string; ok: boolean; expected: string | null; actual: string | null; warning?: boolean }

const CHECK_HINTS: Record<string, string> = {
  audible: "The Short has no sound. In Audio, tick a track (or add music), then render again.",
  black_frames: "Whole-screen black. Check the clip in/out and the teammate's offset (Layout → Two POVs).",
  frozen_gameplay: "The recording itself doesn't move there (paused replay or a stalled capture). Trim the clip around it, or keep it if it's on purpose.",
  av_sync: "Sound and picture don't start/end together. Render again; if it stays, report it with the render's report.json.",
};

/** True when nothing in the edit can make a sound (every track muted, no music/sfx/meme audio). */
export function isSilent(c: Composition): boolean {
  if (c.audio.music) return false;
  if (c.audio.tracks.some((t) => !t.mute)) return false;
  return !c.overlays.some((o) => o.type === "sfx" || (o.type === "meme" && !o.muted));
}
interface Credit { id: string; name: string; licence: string; attribution: string | null; source_url: string | null }
export interface Render {
  id: string; project_id: string; status: string; output_url: string | null; created_at: string; job_id: string | null;
  variant_id: string | null; variant_name: string | null; batch_id: string | null;
  report: { ok?: boolean; error?: string; encoder?: string; duration_ms?: number; timings_s?: Record<string, number>;
    credits?: Credit[]; validation?: { checks: Check[] } } | null;
}
interface Package { title: string; description: string; tags: string[]; variant: string | null; checklist: string[] }

function Copy({ text, label }: { text: string; label: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button className="secondary small" onClick={async () => {
      await navigator.clipboard?.writeText(text);
      setOk(true);
      setTimeout(() => setOk(false), 1200);
    }}>{ok ? "copied" : `copy ${label}`}</button>
  );
}

/** Manual-upload package: nothing is uploaded from the app (rule 4). */
function UploadPackage({ renderId }: { renderId: string }) {
  const pk = useLoad(() => api.get<Package>(`/renders/${renderId}/package`), [renderId]);
  if (!pk.data) return pk.error ? <p className="error small">{pk.error}</p> : null;
  const p = pk.data;
  return (
    <details className="hook-card">
      <summary className="hook-row"><b>Upload package</b><span className="muted small">title, description, tags to paste into YouTube Studio</span></summary>
      <div className="hook-row"><span className="grow">{p.title}</span><Copy text={p.title} label="title" /></div>
      <pre className="credits">{p.description}</pre>
      <div className="row"><Copy text={p.description} label="description" /><Copy text={p.tags.join(", ")} label="tags" /></div>
      <p className="small muted">tags: {p.tags.join(", ")}</p>
      <ul className="small">{p.checklist.map((c) => <li key={c}>☐ {c}</li>)}</ul>
    </details>
  );
}

function RenderDetails({ r }: { r: Render }) {
  return (
    <div className="render">
      <p>
        <b>{r.variant_name ?? "As edited"}</b> · <b className={r.status === "succeeded" ? "ok" : r.status === "failed" ? "error" : ""}>{r.status}</b>{" "}
        {r.output_url && <a href={r.output_url} download>download</a>}
      </p>
      {r.output_url && <video className="render-video" src={r.output_url} controls />}
      {r.report?.error && <pre className="error small">{r.report.error}</pre>}
      {r.report?.validation && (
        <ul className="checks small">
          {r.report.validation.checks.map((c) => (
            <li key={c.name} className={c.ok ? "ok" : c.warning ? "warn" : "error"}>
              {c.ok ? "✓" : c.warning ? "⚠" : "✗"} {c.name} {c.actual ? `· ${c.actual}` : ""}
              {!c.ok && CHECK_HINTS[c.name] && <span> — {CHECK_HINTS[c.name]}</span>}
            </li>
          ))}
        </ul>
      )}
      {r.report?.credits && r.report.credits.length > 0 && (
        <p className="small"><b>Credits:</b> {r.report.credits.map((c) => `${c.attribution || c.name} (${c.licence})`).join("; ")}</p>
      )}
      {r.status === "succeeded" && <UploadPackage renderId={r.id} />}
      {r.report?.timings_s && (
        <p className="muted small">
          {r.report.encoder && `encoder ${r.report.encoder} · `}
          {Object.entries(r.report.timings_s).map(([k, v]) => `${k} ${v}s`).join(" · ")}
        </p>
      )}
    </div>
  );
}

/** Pre-render QA of the edit (overlaps, safe zones, long captions, POV gaps): click to look. */
function BeforeRender({ qa, onSeek }: { qa: QaWarning[]; onSeek: (outMs: number) => void }) {
  if (!qa.length) return <p className="small muted">✔ Nothing in the edit looks off (overlaps, YouTube's UI areas, long captions).</p>;
  return (
    <div className="qa-list">
      <p className="small"><b>Before you render</b> <span className="muted">(estimates; check them in the preview)</span></p>
      <ul className="small">
        {qa.map((w, i) => (
          <li key={i} className="warn">
            ⚠ <button className="link small" onClick={() => onSeek(w.atMs)}>{fmtMs(w.atMs)}</button> {w.message}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function RenderPanel({ projectId, flush, comp, qa = [], onSeek = () => {} }: {
  projectId: string; flush: () => Promise<void>; comp: Composition; qa?: QaWarning[]; onSeek?: (outMs: number) => void;
}) {
  const variants: HookVariant[] = comp.variants;
  const renders = useLoad(() => api.get<Render[]>(`/projects/${projectId}/renders`), [projectId]);
  const [err, setErr] = useState<string | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const busy = renders.data?.filter((r) => r.status === "queued" || r.status === "running") ?? [];
  const running = busy.find((r) => r.status === "running") ?? busy[0];
  const job = useJob(running?.job_id ?? null, () => renders.reload());

  // keep the list fresh while anything is queued (batches finish one by one)
  useEffect(() => {
    if (!busy.length) return;
    const t = setInterval(() => renders.reload(), 3000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy.length]);

  const go = async (fn: () => Promise<unknown>) => {
    setErr(null);
    try {
      await flush();
      await fn();
      renders.reload();
    } catch (e) { setErr((e as Error).message); }
  };
  const shown = renders.data?.find((r) => r.id === sel) ?? renders.data?.[0];

  return (
    <div className="panel-body">
      {isSilent(comp) && (
        <p className="warn small">
          ⚠ This Short will have no sound: every audio track is muted and there's no music. Tick a
          track in the <b>Audio</b> step (or add music) unless you want it silent.
        </p>
      )}
      <BeforeRender qa={qa} onSeek={onSeek} />
      <div className="row wrap">
        <button onClick={() => go(() => api.post<Render & { job: Job }>(`/projects/${projectId}/renders`, {}))}>Render 1080×1920 MP4</button>
        {variants.map((v) => (
          <button key={v.id} className="secondary" onClick={() => go(() => api.post(`/projects/${projectId}/renders`, { variant_id: v.id }))}>{v.name}</button>
        ))}
        {variants.length > 0 && (
          <button className="secondary" onClick={() => go(() => api.post("/renders/batch", { all_variants_of: [projectId] }))}>
            Render all ({variants.length + 1})
          </button>
        )}
      </div>
      {busy.length > 0 && <p className="small muted">{busy.length} render{busy.length > 1 ? "s" : ""} waiting or running (one at a time).</p>}
      <JobBar job={job} onRetry={() => renders.reload()} />
      {err && <p className="error">{err}</p>}
      {renders.data && renders.data.length > 1 && (
        <div className="row wrap small">
          {renders.data.slice(0, 12).map((r) => (
            <button key={r.id} className={`link small ${shown?.id === r.id ? "on" : ""}`} onClick={() => setSel(r.id)}>
              {r.variant_name ?? "As edited"} · {r.status === "succeeded" ? "✓" : r.status === "failed" ? "✗" : "…"} {new Date(r.created_at).toLocaleTimeString()}
            </button>
          ))}
        </div>
      )}
      {shown && <RenderDetails r={shown} />}
    </div>
  );
}
