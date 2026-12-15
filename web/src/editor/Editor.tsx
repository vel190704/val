import type { PlayerRef } from "@remotion/player";
import { beatGridOut, buildEditList, cleanupGeom, compositionQa, mapTime, msToFrame, unmapTime, withVariant, writeVariantEdit, type AssetSrc, type Composition, type PreviewMedia, type QaInput, type SrcInfo } from "@studio/composition";
import { useEffect, useMemo, useRef, useState } from "react";
import { api, type Media } from "../api";
import { AssistantPanel } from "./AssistantPanel";
import { AudioPanel } from "./AudioPanel";
import { CaptionsPanel } from "./CaptionsPanel";
import { ChatPanel } from "./ChatPanel";
import { ClipPanel } from "./ClipPanel";
import { HooksPanel } from "./HooksPanel";
import { LayoutPanel } from "./LayoutPanel";
import { MemesPanel } from "./MemesPanel";
import { ProposalsPanel } from "./ProposalsPanel";
import { NarrationPanel } from "./NarrationPanel";
import { Preview } from "./Preview";
import { RenderPanel } from "./RenderPanel";
import { RosterPanel } from "./RosterPanel";
import { StylePanel } from "./StylePanel";
import { useComposition } from "./useComposition";
import { VariantCtx } from "./variantMode";
import { VersionsPanel } from "./VersionsPanel";

const STEPS = [
  ["clip", "1 · Clip"],
  ["layout", "2 · Layout"],
  ["roster", "3 · Roster & voices"],
  ["captions", "4 · Captions"],
  ["chat", "5 · Chat & privacy"],
  ["hooks", "6 · Hooks"],
  ["memes", "7 · Memes & SFX"],
  ["narration", "8 · Narration"],
  ["audio", "9 · Audio"],
  ["style", "10 · Style"],
  ["assist", "11 · AI edit"],
  ["render", "12 · Render"],
] as const;
/** D-068: the steps that edit what a variant owns (hooks, title, POV, memes, music + levels) */
const VARIANT_STEPS = new Set(["layout", "hooks", "memes", "audio"]);
type Step = (typeof STEPS)[number][0];

/** `videos`: the project's recordings; the clip is the composition's my_pov source (falls back to `fallback`). */
export function Editor({ projectId, videos, fallback }: { projectId: string; videos: Media[]; fallback: Media }) {
  const { comp: short, loaded, state, errors, update: updateShort, replace, flush, undo, redo, canUndo, canRedo } = useComposition(projectId);
  // D-068: "edit this variant": the panels and the preview see the variant as it renders; their
  // edits are written into that variant only (writeVariantEdit refuses anything else)
  const [variantId, setVariantId] = useState<string | null>(null);
  const [variantMsg, setVariantMsg] = useState<string | null>(null);
  const editing = short && variantId && short.variants.some((v) => v.id === variantId) ? variantId : null;
  const comp = useMemo(() => (short && editing ? withVariant(short, editing) : short), [short, editing]);
  const update = (fn: (c: Composition) => Composition) => {
    if (!editing) return updateShort(fn);
    try {
      updateShort((c) => writeVariantEdit(c, editing, fn(structuredClone(withVariant(c, editing)))));
      setVariantMsg(null);
    } catch (e) { setVariantMsg((e as Error).message); }
  };
  const [step, setStep] = useState<Step>("clip");
  const [safeZone, setSafeZone] = useState(true);
  const [showOriginal, setShowOriginal] = useState(false);
  const [preview, setPreview] = useState<PreviewMedia | null>(null);
  const [assets, setAssets] = useState<Record<string, AssetSrc>>({});
  const [logoSrc, setLogoSrc] = useState<string | null>(null);
  const [portraits, setPortraits] = useState<Record<string, string>>({});
  const [transitionSfxSrc, setTransitionSfxSrc] = useState<string | null>(null);
  const [showVersions, setShowVersions] = useState(false);
  const player = useRef<PlayerRef>(null);

  // the preview payload depends on tracks/gains/music: refresh after each save
  useEffect(() => {
    if (state === "saved" || (loaded && comp && !preview) || state === "idle") {
      api.get<{ preview: PreviewMedia | null; assets?: Record<string, AssetSrc>; logoSrc?: string | null; portraits?: Record<string, string>; transitionSfxSrc?: string | null }>(`/projects/${projectId}/preview${editing ? `?variant_id=${encodeURIComponent(editing)}` : ""}`)
        .then((r) => {
          setPreview(r.preview);
          setAssets(r.assets ?? {});
          setLogoSrc(r.logoSrc ?? null);
          setPortraits(r.portraits ?? {});
          setTransitionSfxSrc(r.transitionSfxSrc ?? null);
        }).catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, loaded, projectId, editing]);

  // Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y (Cmd on macOS). Text fields keep the browser's own undo.
  const keys = useRef({ undo, redo });
  keys.current = { undo, redo };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "TEXTAREA" || (t.tagName === "INPUT" && !["checkbox", "radio", "range", "button"].includes((t as HTMLInputElement).type)) || t.isContentEditable)) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) keys.current.undo();
      else if ((k === "z" && e.shiftKey) || k === "y") keys.current.redo();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const mainId = comp?.sources.find((s) => s.role === "my_pov")?.media_id;
  const media = videos.find((v) => v.id === mainId) ?? fallback;

  // where the recordings (and so the VALORANT HUD) are: original sizes + cleanup (C)
  const hud = useMemo(() => {
    if (!comp || !preview) return { mainSrc: null, secondSrc: null };
    const main = comp.sources.find((s) => s.id === comp.clip.source_id);
    const sec = comp.layout.dual.second_source_id ? comp.sources.find((s) => s.id === comp.layout.dual.second_source_id) : null;
    const mainSrc: SrcInfo = { w: preview.sourceWidth, h: preview.sourceHeight, cleanup: main?.cleanup };
    const secondSrc: SrcInfo | null = sec && preview.second ? { w: preview.second.sourceWidth, h: preview.second.sourceHeight, cleanup: sec.cleanup } : null;
    return { mainSrc, secondSrc };
  }, [comp, preview]);

  // A3: what in the edit may look wrong (estimates; the Render step lists them)
  const qaInput = useMemo((): QaInput | null => {
    if (!comp) return null;
    const sec = comp.layout.dual.second_source_id ? comp.sources.find((s) => s.id === comp.layout.dual.second_source_id) : null;
    const dur = preview?.second?.durationMs;
    return {
      second: sec && dur ? { durationMs: dur, offsetMs: sec.sync_offset_ms } : null,
      secondDims: sec && preview?.second ? (({ w, h }) => ({ w, h }))(cleanupGeom(preview.second.sourceWidth, preview.second.sourceHeight, sec.cleanup)) : null,
      videoAssets: new Set(Object.entries(assets).filter(([, a]) => a.video).map(([k]) => k)),
      // F4b: every other recording, for QA per POV cut piece
      others: Object.fromEntries(Object.entries(preview?.others ?? {}).map(([sid, o]) => [sid, {
        w: o.sourceWidth, h: o.sourceHeight, cleanup: comp.sources.find((s) => s.id === sid)?.cleanup ?? null,
        offsetMs: comp.sources.find((s) => s.id === sid)?.sync_offset_ms ?? o.offsetMs, durationMs: o.durationMs ?? null, sync: o.sync ?? null,
      }])),
      ...hud,
    };
  }, [comp, preview, assets, hud]);
  const qa = useMemo(() => (comp && qaInput ? compositionQa(comp, qaInput) : []), [comp, qaInput]);
  const beatGrid = useMemo(
    () => (comp?.audio.music ? beatGridOut(comp.audio.music, comp.audio.music, buildEditList(comp.hooks, comp.clip.out_ms - comp.clip.in_ms)) : null),
    [comp],
  );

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
  // the player runs in output time (after hooks); panels work in clip time
  const el = buildEditList(comp.hooks, comp.clip.out_ms - comp.clip.in_ms);
  const seek = (clipMs: number) => player.current?.seekTo(msToFrame(mapTime(el, clipMs), fps));
  const playheadMs = () => unmapTime(el, Math.round(((player.current?.getCurrentFrame() ?? 0) / fps) * 1000));
  const seekOut = (outMs: number) => player.current?.seekTo(msToFrame(outMs, fps));
  const playheadOutMs = () => Math.round(((player.current?.getCurrentFrame() ?? 0) / fps) * 1000);

  return (
    <VariantCtx.Provider value={editing}>
    <div className={`editor${editing ? " editing-variant" : ""}`}>
      <div className="editor-preview">
        <Preview ref={player} comp={comp} media={preview && showOriginal ? { ...preview, showOriginal } : preview} safeZone={safeZone} assets={assets} logoSrc={logoSrc} portraits={portraits} beatGrid={beatGrid} transitionSfxSrc={transitionSfxSrc} />
        <div className="row small">
          <label><input type="checkbox" checked={safeZone} onChange={(e) => setSafeZone(e.target.checked)} /> safe-zone guide</label>
          {showOriginal && (
            <label className="warn"><input type="checkbox" checked onChange={() => setShowOriginal(false)} /> showing without cleanup</label>
          )}
          <button className="secondary small" disabled={!canUndo} onClick={undo} title="Undo (Ctrl+Z)">↶ undo</button>
          <button className="secondary small" disabled={!canRedo} onClick={redo} title="Redo (Ctrl+Shift+Z)">↷ redo</button>
          <button className="secondary small" onClick={() => setShowVersions((v) => !v)} title="saved versions of this edit">versions</button>
          <span className={`save ${state}`}>{{ idle: "", dirty: "editing…", saving: "saving…", saved: "saved", error: "not saved" }[state]}</span>
        </div>
        {short && short.variants.length > 0 && (
          <VariantBar short={short} editing={editing} setEditing={(id) => { setVariantId(id); setVariantMsg(null); if (id && !VARIANT_STEPS.has(step)) setStep("memes"); }}
            updateShort={updateShort} msg={variantMsg} />
        )}
        {errors.length > 0 && <ul className="error small">{errors.map((e) => <li key={e}>{e}</li>)}</ul>}
        {showVersions && <VersionsPanel projectId={projectId} flush={flush} replace={replace} onClose={() => setShowVersions(false)} />}
      </div>
      <div className="editor-side panel">
        <nav className="steps">
          {STEPS.map(([id, label]) => (
            <button key={id} className={step === id ? "on" : ""} onClick={() => setStep(id)} disabled={!!editing && !VARIANT_STEPS.has(id)}
              title={editing && !VARIANT_STEPS.has(id) ? "this step edits the whole Short: go back to the Short to use it"
                : id === "render" && qa.length ? `${qa.length} thing(s) to check before rendering` : undefined}>
              {label}{id === "render" && qa.length > 0 && <span className="warn"> ⚠{qa.length}</span>}
            </button>
          ))}
        </nav>
        {step === "clip" && <ClipPanel comp={comp} media={media} update={update} />}
        {step === "layout" && <LayoutPanel comp={comp} update={update} projectId={projectId} flush={flush} showOriginal={showOriginal} setShowOriginal={setShowOriginal} playheadMs={playheadMs} seek={seek} />}
        {step === "roster" && <RosterPanel comp={comp} update={update} projectId={projectId} flush={flush} seek={seek} playheadMs={playheadMs} />}
        {step === "chat" && <ChatPanel comp={comp} update={update} projectId={projectId} flush={flush} seek={seek} playheadMs={playheadMs} />}
        {step === "captions" && (
          <CaptionsPanel comp={comp} projectId={projectId} update={update} seek={seek} playheadMs={playheadMs} />
        )}
        {step === "hooks" && <HooksPanel comp={comp} update={update} playheadMs={playheadMs} seek={seek} projectId={projectId} flush={flush} replace={replace}
          variants={editing ? null : { editVariant: (id) => { setVariantId(id); setVariantMsg(null); } }} />}
        {step === "memes" && <MemesPanel comp={comp} update={update} playheadMs={playheadMs} seek={seek} hud={hud} projectId={projectId} flush={flush} />}
        {step === "narration" && <NarrationPanel comp={comp} projectId={projectId} update={update} />}
        {step === "audio" && <AudioPanel comp={comp} media={media} projectId={projectId} update={update} playheadOutMs={playheadOutMs} flush={flush} seek={seek} seekOut={seekOut} />}
        {step === "style" && <StylePanel comp={comp} update={update} projectId={projectId} replace={replace} flush={flush} />}
        {step === "assist" && <><ProposalsPanel comp={comp} update={update} projectId={projectId} flush={flush} seek={seek} hud={hud} /><AssistantPanel comp={comp} projectId={projectId} flush={flush} replace={replace} /></>}
        {step === "render" && <RenderPanel projectId={projectId} flush={flush} comp={comp} qa={qa} qaInput={qaInput ?? {}} onSeek={seekOut} update={update} />}
      </div>
    </div>
    </VariantCtx.Provider>
  );
}

/** D-068: which version the editor edits, and "use the Short's …" for what the variant overrides. */
function VariantBar({ short, editing, setEditing, updateShort, msg }: {
  short: Composition; editing: string | null; setEditing: (id: string | null) => void;
  updateShort: (fn: (c: Composition) => Composition) => void; msg: string | null;
}) {
  const v = short.variants.find((x) => x.id === editing);
  const reset = (patch: Partial<Composition["variants"][number]>) =>
    updateShort((c) => ((c.variants = c.variants.map((x) => (x.id === editing ? { ...x, ...patch } : x))), c));
  return (
    <div className={`variant-bar small${v ? " on" : ""}`}>
      <label>Editing{" "}
        <select value={editing ?? ""} onChange={(e) => setEditing(e.target.value || null)}>
          <option value="">the Short</option>
          {short.variants.map((x) => <option key={x.id} value={x.id}>variant: {x.name}</option>)}
        </select>
      </label>
      {v && (
        <>
          <span className="muted"> Preview, Hooks, Layout, Memes and Audio show and change this variant only; the Short and the other variants stay as they are.</span>
          <div className="row wrap">
            <span className="muted">Use the Short's:</span>
            <button className="link small" disabled={v.memes == null} onClick={() => reset({ memes: null })}>memes</button>
            <button className="link small" disabled={v.music_mode === "keep"} onClick={() => reset({ music_mode: "keep", music: null })}>music</button>
            <button className="link small" disabled={v.ducking == null} onClick={() => reset({ ducking: null })}>music levels</button>
            <button className="link small" disabled={v.layout == null} onClick={() => reset({ layout: null })}>POV</button>
            <button className="link small" disabled={v.title_text == null} onClick={() => reset({ title_text: null })}>title</button>
            <button className="secondary small" onClick={() => setEditing(null)}>back to the Short</button>
          </div>
        </>
      )}
      {msg && <p className="error small">{msg}</p>}
    </div>
  );
}

