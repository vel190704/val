import { applyFixes, fmtMs, suggestFixes, type AutoFix, type Composition, type HookVariant, type QaInput, type QaWarning } from "@studio/composition";
import { useEffect, useState } from "react";
import { api, type Job } from "../api";
import { JobBar } from "../components/JobBar";
import { useJob, useLoad } from "../hooks";
import { ExportsSection } from "./ExportsSection";
import { PackagingSuggestions } from "./PackagingSuggestions";
import { YouTubeSection } from "./YouTubeSection";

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
  report: { ok?: boolean; error?: string; stage?: string; hint?: string; encoder?: string; duration_ms?: number; timings_s?: Record<string, number>;
    credits?: Credit[]; validation?: { checks: Check[] }; covers?: { ms: number; score: number; file: string | null }[] } | null;
}
interface Draft { title: string; description: string; tags: string[] }
interface Package extends Draft { variant: string | null; checklist: string[]; saved: boolean; cover_ms: number | null }
type Update = (fn: (c: Composition) => Composition) => void;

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

/** Upload package (title, description, tags): copy it into YouTube Studio, or upload below (H2). */
function UploadPackage({ renderId }: { renderId: string }) {
  // loaded when opened, so edits to the upload details (saved a moment later) are included
  const [opened, setOpened] = useState(0);
  const pk = useLoad(() => (opened ? api.get<Package>(`/renders/${renderId}/package`) : Promise.resolve(null)), [renderId, opened]);
  const p = pk.data;
  return (
    <details className="hook-card" onToggle={(e) => (e.currentTarget.open ? setOpened((n) => n + 1) : undefined)}>
      <summary className="hook-row"><b>Upload package</b><span className="muted small">title, description, tags to paste into YouTube Studio{p ? (p.saved ? " (your saved details)" : " (generated)") : ""}</span></summary>
      {pk.error && <p className="error small">{pk.error}</p>}
      {p && <PackageBody p={p} />}
    </details>
  );
}

function PackageBody({ p }: { p: Package }) {
  return (
    <>
      <div className="hook-row"><span className="grow">{p.title}</span><Copy text={p.title} label="title" /></div>
      <pre className="credits">{p.description}</pre>
      <div className="row"><Copy text={p.description} label="description" /><Copy text={p.tags.join(", ")} label="tags" /></div>
      <p className="small muted">tags: {p.tags.join(", ")}</p>
      <ul className="small">{p.checklist.map((c) => <li key={c}>☐ {c}</li>)}</ul>
    </>
  );
}

/** Suggested cover frames (YouTube picks a Short's cover from its own frames). */
function Covers({ r, comp, update }: { r: Render; comp: Composition; update: Update }) {
  const cv = r.report?.covers ?? [];
  if (r.status !== "succeeded" || !cv.length) return null;
  return (
    <div className="hook-card">
      <p className="small"><b>Cover frame ideas</b> <span className="muted">sharp, colourful moments (hooks score higher). YouTube lets you pick the cover from the video's frames, so note the time.</span></p>
      <div className="row wrap">
        {cv.map((c, i) => (
          <figure key={i} className="cover-pick">
            {c.file && <img src={`/api/renders/${r.id}/cover/${i}`} alt={`frame at ${fmtMs(c.ms)}`} width={108} />}
            <figcaption className="small">
              {fmtMs(c.ms)}{" "}
              {comp.publish.cover_ms === c.ms ? <b>✓ cover</b>
                : <button className="link small" onClick={() => update((x) => ((x.publish.cover_ms = c.ms), x))}>use</button>}
            </figcaption>
          </figure>
        ))}
      </div>
    </div>
  );
}

/** Title / description / tags saved with the project; empty = the generated draft (shown greyed). */
function PublishDetails({ projectId, comp, update }: { projectId: string; comp: Composition; update: Update }) {
  const d = useLoad(() => api.get<Draft>(`/projects/${projectId}/publish-draft`), [projectId, comp.title_bar.text, comp.roster.players.length]);
  const p = comp.publish;
  const set = (patch: Partial<Composition["publish"]>) => update((c) => ((c.publish = { ...c.publish, ...patch }), c));
  const draft = d.data;
  return (
    <details className="hook-card">
      <summary className="hook-row"><b>Upload details</b><span className="muted small">{p.title || p.description || p.tags ? "saved with the project" : "generated (edit to keep your own)"}</span></summary>
      <label>Title <span className="muted small">{(p.title ?? draft?.title ?? "").length}/100</span>
        <input value={p.title ?? ""} placeholder={draft?.title} maxLength={100} onChange={(e) => set({ title: e.target.value || null })} />
      </label>
      <label>Description
        <textarea rows={6} value={p.description ?? ""} placeholder={draft?.description} onChange={(e) => set({ description: e.target.value || null })} />
      </label>
      <label>Tags <span className="muted small">comma-separated</span>
        <input value={p.tags?.join(", ") ?? ""} placeholder={draft?.tags.join(", ")}
          onChange={(e) => set({ tags: e.target.value.trim() ? e.target.value.split(",").map((t) => t.trim()).filter(Boolean) : null })} />
      </label>
      <div className="row wrap small">
        {draft && !p.title && !p.description && !p.tags && (
          <button className="link small" onClick={() => set({ title: draft.title, description: draft.description, tags: draft.tags })}>start from the generated text</button>
        )}
        {(p.title || p.description || p.tags) && (
          <button className="link small" onClick={() => set({ title: null, description: null, tags: null })}>back to generated</button>
        )}
        <span className="muted">Cover: {p.cover_ms != null ? <>frame at {fmtMs(p.cover_ms)} <button className="link small" onClick={() => set({ cover_ms: null })}>clear</button></> : "pick one under a finished render"}</span>
      </div>
      <PackagingSuggestions projectId={projectId} comp={comp} update={update} />
      <p className="muted small">Saved with the project; used by every render's upload package and to pre-fill the YouTube upload. Nothing is uploaded unless you confirm an upload below.</p>
    </details>
  );
}

/** I1: how the creator rates a finished Short (its choices count for / against them). */
function Rating({ renderId }: { renderId: string }) {
  const cur = useLoad(() => api.get<{ stars: number | null }>(`/renders/${renderId}/rating`), [renderId]);
  const stars = cur.data?.stars ?? 0;
  return (
    <span className="small" title="How happy are you with this Short? Used only to learn your taste, on this computer.">
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} className="link small" style={{ padding: 0 }} onClick={async () => { await api.post(`/renders/${renderId}/rating`, { stars: n }); cur.reload(); }}>
          {n <= stars ? "★" : "☆"}
        </button>
      ))}
    </span>
  );
}

function RenderDetails({ r, comp, update }: { r: Render; comp: Composition; update: Update }) {
  return (
    <div className="render">
      <p>
        <b>{r.variant_name ?? "As edited"}</b> · <b className={r.status === "succeeded" ? "ok" : r.status === "failed" ? "error" : ""}>{r.status}</b>{" "}
        {r.output_url && <a href={r.output_url} download>download</a>}
        {r.status === "succeeded" && <> · <Rating renderId={r.id} /></>}
      </p>
      {r.output_url && <video className="render-video" src={r.output_url} controls />}
      {r.report?.error && (
        <>
          {/* D-069A: where it stopped and, for the usual machine problems, what to do */}
          {(r.report.stage || r.report.hint) && (
            <p className="small">
              {r.report.stage && <>Stopped during <b>{r.report.stage}</b>{r.report.encoder ? ` (encoder ${r.report.encoder})` : ""}. </>}
              {r.report.hint}
            </p>
          )}
          <pre className="error small">{r.report.error}</pre>
        </>
      )}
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
      <Covers r={r} comp={comp} update={update} />
      {r.status === "succeeded" && <UploadPackage renderId={r.id} key={r.id} />}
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

const describeFix = (f: AutoFix): string =>
  f.kind === "meme_spot" ? `position ${f.from.x.toFixed(2)}, ${f.from.y.toFixed(2)} → ${f.to.x.toFixed(2)}, ${f.to.y.toFixed(2)}`
  : f.kind === "caption_place" ? `${f.from.position.replace("_", " ")} ${f.from.yOffsetPx >= 0 ? "+" : ""}${f.from.yOffsetPx} px → ${f.to.position.replace("_", " ")} ${f.to.yOffsetPx >= 0 ? "+" : ""}${f.to.yOffsetPx} px`
  : `${fmtMs(f.from.inMs)}–${fmtMs(f.from.outMs)} → ${fmtMs(f.to.inMs)}–${fmtMs(f.to.outMs)} of the recording`;

/** E6: suggested fixes for the QA warnings. Nothing changes until the creator ticks some and
 * applies them: a version is saved first ("before Auto Fix") and the change is one undo step. */
function AutoFixes({ projectId, comp, qaInput, flush, update }: {
  projectId: string; comp: Composition; qaInput: QaInput; flush: () => Promise<void>; update: Update;
}) {
  const [fixes, setFixes] = useState<AutoFix[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [notes, setNotes] = useState<string[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const suggest = () => {
    const f = suggestFixes(comp, qaInput);
    setFixes(f);
    setPicked(new Set(f.map((x) => x.id)));
    setNotes(null);
  };
  const apply = async () => {
    if (!fixes) return;
    const chosen = fixes.filter((f) => picked.has(f.id));
    if (!chosen.length) return;
    setBusy(true);
    setErr(null);
    try {
      await flush();
      await api.post(`/projects/${projectId}/versions`, { label: "before Auto Fix" });
      const r = applyFixes(comp, chosen);
      update(() => r.composition);
      setNotes([`Applied ${chosen.length} fix${chosen.length > 1 ? "es" : ""} (undo with ↶, or restore "before Auto Fix" in versions).`, ...r.notes]);
      setFixes(null);
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <div className="qa-list">
      <div className="row">
        <button className="secondary" onClick={suggest}>Suggest fixes</button>
        <span className="small muted">moves memes / captions off the HUD and YouTube's UI, trims the clip to the teammate's footage. Nothing changes until you apply.</span>
      </div>
      {fixes && !fixes.length && <p className="small muted">No automatic fix found for these. Adjust them by hand.</p>}
      {fixes && fixes.length > 0 && (
        <>
          <ul className="small">
            {fixes.map((f) => (
              <li key={f.id}>
                <label>
                  <input type="checkbox" checked={picked.has(f.id)} onChange={(e) => {
                    const n = new Set(picked);
                    if (e.target.checked) n.add(f.id); else n.delete(f.id);
                    setPicked(n);
                  }} />{" "}
                  <b>{f.title}</b> <span className="muted">({describeFix(f)})</span>
                </label>
                <div className="muted">why: {f.why}</div>
                {f.kind === "clip_range" && f.notes.length > 0 && (
                  <ul className="muted">{f.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
                )}
              </li>
            ))}
          </ul>
          <div className="row">
            <button disabled={busy || !picked.size} onClick={apply}>Apply {picked.size} selected</button>
            <button className="secondary" onClick={() => setFixes(null)}>Dismiss</button>
          </div>
        </>
      )}
      {notes && (
        <div className="small">
          {notes.map((n, i) => <div key={i}>{n}</div>)}
          <button className="link small" onClick={() => setNotes(null)}>ok</button>
        </div>
      )}
      {err && <p className="error small">{err}</p>}
    </div>
  );
}

export function RenderPanel({ projectId, flush, comp, qa = [], qaInput = {}, onSeek = () => {}, update }: {
  projectId: string; flush: () => Promise<void>; comp: Composition; qa?: QaWarning[]; qaInput?: QaInput; onSeek?: (outMs: number) => void; update: Update;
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
      {qa.length > 0 && <AutoFixes projectId={projectId} comp={comp} qaInput={qaInput} flush={flush} update={update} />}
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
      <PublishDetails projectId={projectId} comp={comp} update={update} />
      {shown && <RenderDetails r={shown} comp={comp} update={update} />}
      {renders.data && renders.data.length > 0 && (
        <ExportsSection projectId={projectId} render={shown} renders={renders.data} coverMs={comp.publish.cover_ms ?? null} />
      )}
      {renders.data && renders.data.length > 0 && (
        <YouTubeSection projectId={projectId} render={shown} coverMs={comp.publish.cover_ms ?? null} />
      )}
    </div>
  );
}
