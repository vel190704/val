import type { Composition } from "@studio/composition";
import { useState } from "react";
import { api, type Job } from "../api";
import { JobBar } from "../components/JobBar";
import { useJob } from "../hooks";
import { Slider } from "./fields";

type Cleanup = Composition["sources"][number]["cleanup"];
type Trim = Cleanup["trim"];
interface ScanResult {
  motion: number;
  frames: number;
  trim: Trim;
  cut_band: { y0: number; y1: number } | null;
  found: { kind: string; side?: string; start: number; end: number }[];
  label: string | null;
}

const NONE: Cleanup = { trim: { left: 0, top: 0, right: 0, bottom: 0 }, cut_band: null };
const pct = (v: number) => `${(v * 100).toFixed(1)} %`;
const firstLine = (e: string | null) => (e ?? "failed").split("\n")[0]!;
const anyTrim = (t: Trim) => t.left > 0 || t.top > 0 || t.right > 0 || t.bottom > 0;

/** Clean up each recording in the Short (your POV, and the teammate POV in dual POV) before the
 * layout: cut out a replay/player control bar, trim black borders. Scans are suggestions. */
export function CleanupSection({ comp, update, showOriginal, setShowOriginal }: {
  comp: Composition;
  update: (fn: (c: Composition) => Composition) => void;
  showOriginal: boolean;
  setShowOriginal: (v: boolean) => void;
}) {
  const second = comp.layout.type === "dual_pov" ? comp.layout.dual.second_source_id : null;
  const ids = [comp.clip.source_id, ...(second ? [second] : [])];
  return (
    <details className="hook-card">
      <summary className="hook-row"><b>Clean up the recordings</b><span className="muted small">replay/player control bar, black borders</span></summary>
      <p className="muted small">
        Removed before the layout, so it applies to every layout. Cutting out a bar joins the picture above and below it,
        which keeps the HUD underneath.
      </p>
      {ids.map((id) => <SourceCleanup key={id} comp={comp} sourceId={id} update={update} />)}
      <label className="small">
        <input type="checkbox" checked={showOriginal} onChange={(e) => setShowOriginal(e.target.checked)} /> show the
        recordings without cleanup (before / after)
      </label>
    </details>
  );
}

function SourceCleanup({ comp, sourceId, update }: { comp: Composition; sourceId: string; update: (fn: (c: Composition) => Composition) => void }) {
  const src = comp.sources.find((s) => s.id === sourceId);
  const [jobId, setJobId] = useState<string | null>(null);
  const [scan, setScan] = useState<ScanResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded") setScan(j.result as unknown as ScanResult);
    else if (j.status === "failed") setErr(firstLine(j.error));
    setJobId(null);
  });
  if (!src) return null;
  const cl = src.cleanup ?? NONE;
  const isMain = sourceId === comp.clip.source_id;

  const set = (fn: (cl: Cleanup) => void) =>
    update((c) => {
      const s = c.sources.find((x) => x.id === sourceId);
      if (s) {
        s.cleanup = s.cleanup ?? structuredClone(NONE);
        fn(s.cleanup);
      }
      return c;
    });

  const run = async () => {
    if (!src.media_id) return;
    setErr(null);
    setScan(null);
    const off = isMain ? 0 : src.sync_offset_ms;
    try {
      const j = await api.post<Job>(`/media/${src.media_id}/cleanup-scan`, {
        in_ms: Math.max(0, comp.clip.in_ms + off),
        out_ms: Math.max(1, comp.clip.out_ms + off),
      });
      setJobId(j.id);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  return (
    <div className="cleanup-card">
      <div className="row wrap">
        <b>{isMain ? "Your POV" : "Teammate POV"}</b>
        <button className="secondary small" disabled={!!jobId || !src.media_id} onClick={run}>Scan for a bar / borders</button>
        {(cl.cut_band || anyTrim(cl.trim)) && (
          <button className="link small" onClick={() => set((x) => Object.assign(x, structuredClone(NONE)))}>reset</button>
        )}
      </div>
      <JobBar job={jobId ? job : null} />
      {err && <p className="error small">{err}</p>}
      {scan && <ScanFindings scan={scan} set={set} />}

      <label className="small">
        <input type="checkbox" checked={!!cl.cut_band}
          onChange={(e) => set((x) => { x.cut_band = e.target.checked ? { y0: 0.765, y1: 0.85 } : null; })} />{" "}
        cut out a band (e.g. VALORANT's replay bar)
      </label>
      {cl.cut_band && (
        <>
          <Slider label="band top" value={cl.cut_band.y0} min={0} max={0.98} step={0.002} fmt={pct}
            onChange={(v) => set((x) => { if (x.cut_band) x.cut_band.y0 = Math.min(v, x.cut_band.y1 - 0.01); })} />
          <Slider label="band bottom" value={cl.cut_band.y1} min={0.02} max={1} step={0.002} fmt={pct}
            onChange={(v) => set((x) => { if (x.cut_band) x.cut_band.y1 = Math.min(Math.max(v, x.cut_band.y0 + 0.01), x.cut_band.y0 + 0.3); })} />
        </>
      )}
      <details>
        <summary className="small">trim edges{anyTrim(cl.trim) ? ` (${(["left", "top", "right", "bottom"] as const).filter((k) => cl.trim[k] > 0).join(", ")})` : ""}</summary>
        {(["top", "bottom", "left", "right"] as const).map((k) => (
          <Slider key={k} label={k} value={cl.trim[k]} min={0} max={0.4} step={0.002} fmt={pct}
            onChange={(v) => set((x) => { x.trim[k] = v; })} />
        ))}
      </details>
    </div>
  );
}

function ScanFindings({ scan, set }: { scan: ScanResult; set: (fn: (cl: Cleanup) => void) => void }) {
  const borders = anyTrim(scan.trim);
  if (!scan.cut_band && !borders) {
    return (
      <p className="muted small">
        {scan.motion < 2 ? "The clip barely moves, so a still bar can't be told apart from the picture." : "Nothing to clean up found."}
      </p>
    );
  }
  return (
    <div className="small">
      {scan.cut_band && (
        <p>
          Found a still, dark bar at {pct(scan.cut_band.y0)}–{pct(scan.cut_band.y1)} of the height
          {scan.label === "valorant_replay_bar" ? " (VALORANT's replay controls)" : ""}.{" "}
          <button className="small" onClick={() => set((x) => { x.cut_band = { ...scan.cut_band! }; })}>Cut it out</button>
        </p>
      )}
      {borders && (
        <p>
          Black borders: {(["top", "bottom", "left", "right"] as const).filter((k) => scan.trim[k] > 0).map((k) => `${k} ${pct(scan.trim[k])}`).join(", ")}.{" "}
          <button className="small" onClick={() => set((x) => { x.trim = { ...scan.trim }; })}>Trim them</button>
        </p>
      )}
    </div>
  );
}
