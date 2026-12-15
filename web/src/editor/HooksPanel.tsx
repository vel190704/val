import { TransitionsSection } from "./TransitionsSection";
import { VariantsSection } from "./VariantsSection";
import type { Callout, Composition, ZoomPunch } from "@studio/composition";
import { durationInFrames, povName } from "@studio/composition";
import { fmtMs } from "../api";
import { Slider, TimeInput } from "./fields";
import { StorySuggestions } from "./StorySuggestions";

type Update = (fn: (c: Composition) => Composition) => void;
const uid = (p: string) => `${p}${Math.random().toString(36).slice(2, 8)}`;

/** Hook tools: cold open, freeze frames, replays, speed ramps, zoom punches, loop ending.
 * All times are clip times; "at playhead" converts from the preview's output time. */
export function HooksPanel({ comp, update, playheadMs, seek, projectId, flush, replace, variants }: {
  comp: Composition; update: Update; playheadMs: () => number; seek: (clipMs: number) => void; projectId: string; flush: () => Promise<void>; replace: (c: Composition) => void;
  /** null while editing a variant (no variants of a variant) */
  variants: { editVariant: (id: string) => void } | null;
}) {
  const h = comp.hooks;
  const clip = comp.clip.out_ms - comp.clip.in_ms;
  const at = () => Math.max(0, Math.min(clip - 1, playheadMs()));
  const outMs = Math.round((durationInFrames(comp) / comp.output.fps) * 1000);
  const zooms = comp.overlays.filter((o): o is ZoomPunch => o.type === "zoom_punch");
  const clampEnd = (a: number, len: number) => Math.min(clip, a + len);

  return (
    <div className="panel-body hooks">
      <StorySuggestions comp={comp} update={update} projectId={projectId} flush={flush} />
      <p className="muted small">
        Short length: <b>{fmtMs(outMs)}</b> (clip {fmtMs(clip)}). Scrub the preview, then add a hook at the playhead.
      </p>

      <h4>Cold open</h4>
      <p className="muted small">Show the payoff first, flash, then play from the start.</p>
      {h.cold_open ? (
        <div className="hook-row">
          <TimeInput value={h.cold_open.from_ms} max={clip} onChange={(v) => update((c) => ((c.hooks.cold_open!.from_ms = v), c))} />
          →
          <TimeInput value={h.cold_open.to_ms} max={clip} onChange={(v) => update((c) => ((c.hooks.cold_open!.to_ms = v), c))} />
          <input className="grow" placeholder="label, e.g. wait for it…" value={h.cold_open.label ?? ""}
            onChange={(e) => update((c) => ((c.hooks.cold_open!.label = e.target.value || null), c))} />
          <button className="link small" onClick={() => seek(h.cold_open!.from_ms)}>▶</button>
          <button className="link small danger" onClick={() => update((c) => ((c.hooks.cold_open = null), c))}>remove</button>
        </div>
      ) : (
        <button className="secondary" onClick={() => update((c) => {
          const a = Math.max(0, Math.min(at(), clip - 2000));
          c.hooks.cold_open = { from_ms: a, to_ms: clampEnd(a, 2000), speed: 1, label: "wait for it…" };
          return c;
        })}>+ Teaser from playhead (2 s)</button>
      )}

      <h4>Freeze frames</h4>
      {h.freeze_frames.map((f, i) => (
        <div className="hook-row" key={f.id}>
          <TimeInput value={f.at_ms} max={clip - 1} onChange={(v) => update((c) => ((c.hooks.freeze_frames[i]!.at_ms = v), c))} />
          <select value={f.hold_ms} title="hold" onChange={(e) => update((c) => ((c.hooks.freeze_frames[i]!.hold_ms = parseInt(e.target.value, 10)), c))}>
            {[...new Set([300, 500, 800, 1000, 1200, 1500, 2000, 3000, 5000, f.hold_ms])].sort((a, b) => a - b).map((v) => (
              <option key={v} value={v}>hold {(v / 1000).toFixed(1)} s</option>
            ))}
          </select>
          <input className="grow" placeholder="label" value={f.label ?? ""}
            onChange={(e) => update((c) => ((c.hooks.freeze_frames[i]!.label = e.target.value || null), c))} />
          <button className="link small" onClick={() => seek(f.at_ms)}>▶</button>
          <button className="link small danger" onClick={() => update((c) => (c.hooks.freeze_frames.splice(i, 1), c))}>remove</button>
        </div>
      ))}
      <button className="secondary" onClick={() => update((c) => (c.hooks.freeze_frames.push({ id: uid("f"), at_ms: at(), hold_ms: 1200, label: "wait for it…" }), c))}>
        + Freeze at playhead
      </button>

      <h4>Instant replays</h4>
      <p className="muted small">Plays the range again right after it ends.</p>
      {h.replays.map((r, i) => (
        <div className="hook-row" key={r.id}>
          <TimeInput value={r.from_ms} max={clip} onChange={(v) => update((c) => ((c.hooks.replays[i]!.from_ms = v), c))} />
          →
          <TimeInput value={r.to_ms} max={clip} onChange={(v) => update((c) => ((c.hooks.replays[i]!.to_ms = v), c))} />
          <select value={r.speed} onChange={(e) => update((c) => ((c.hooks.replays[i]!.speed = parseFloat(e.target.value)), c))}>
            {[0.25, 0.5, 0.75, 1].map((s) => <option key={s} value={s}>{s}×</option>)}
          </select>
          <input className="grow" placeholder="label" value={r.label ?? ""}
            onChange={(e) => update((c) => ((c.hooks.replays[i]!.label = e.target.value || null), c))} />
          {comp.sources.length > 1 && (
            <select title="G2: replay from another POV's angle (same moment, synced)" value={r.source_id ?? ""}
              onChange={(e) => update((c) => ((c.hooks.replays[i]!.source_id = e.target.value || null), c))}>
              <option value="">as shown</option>
              {comp.sources.filter((x) => x.id !== comp.clip.source_id).map((x) => <option key={x.id} value={x.id}>from {povName(comp, x.id)}</option>)}
            </select>
          )}
          <button className="link small danger" onClick={() => update((c) => (c.hooks.replays.splice(i, 1), c))}>remove</button>
        </div>
      ))}
      <button className="secondary" onClick={() => update((c) => {
        const b = Math.max(500, at());
        c.hooks.replays.push({ id: uid("r"), from_ms: Math.max(0, b - 1500), to_ms: b, speed: 0.5, label: "REPLAY", source_id: null });
        return c;
      })}>+ Replay the 1.5 s before the playhead</button>

      <h4>Speed ramps</h4>
      {h.speed_ramps.map((r, i) => (
        <div className="hook-row" key={r.id}>
          <TimeInput value={r.from_ms} max={clip} onChange={(v) => update((c) => ((c.hooks.speed_ramps[i]!.from_ms = v), c))} />
          →
          <TimeInput value={r.to_ms} max={clip} onChange={(v) => update((c) => ((c.hooks.speed_ramps[i]!.to_ms = v), c))} />
          <select value={r.speed} onChange={(e) => update((c) => ((c.hooks.speed_ramps[i]!.speed = parseFloat(e.target.value)), c))}>
            {[0.25, 0.5, 0.75, 1.5, 2, 3, 4].map((s) => <option key={s} value={s}>{s}×</option>)}
          </select>
          <button className="link small danger" onClick={() => update((c) => (c.hooks.speed_ramps.splice(i, 1), c))}>remove</button>
        </div>
      ))}
      <button className="secondary" onClick={() => update((c) => {
        const a = at();
        c.hooks.speed_ramps.push({ id: uid("s"), from_ms: a, to_ms: clampEnd(a, 1000), speed: 0.5 });
        return c;
      })}>+ Slow-mo 1 s from playhead</button>

      <h4>Zoom punch</h4>
      {zooms.map((z) => {
        const set = (patch: Partial<ZoomPunch>) => update((c) => ((c.overlays = c.overlays.map((o) => (o.id === z.id ? ({ ...o, ...patch } as typeof o) : o))), c));
        return (
          <div className="hook-card" key={z.id}>
            <div className="hook-row">
              <TimeInput value={z.start_ms} max={clip} onChange={(v) => set({ start_ms: v })} />
              →
              <TimeInput value={z.end_ms} max={clip} onChange={(v) => set({ end_ms: v })} />
              <button className="link small" onClick={() => seek(z.start_ms)}>▶</button>
              <button className="link small danger" onClick={() => update((c) => ((c.overlays = c.overlays.filter((o) => o.id !== z.id)), c))}>remove</button>
            </div>
            <Slider label="Zoom" value={z.zoom} min={1.1} max={3} step={0.05} onChange={(v) => set({ zoom: v })} fmt={(v) => `${v.toFixed(2)}×`} />
            <Slider label="Centre x" value={z.center_x} min={0} max={1} step={0.01} onChange={(v) => set({ center_x: v })} />
            <Slider label="Centre y" value={z.center_y} min={0} max={1} step={0.01} onChange={(v) => set({ center_y: v })} />
          </div>
        );
      })}
      <button className="secondary" onClick={() => update((c) => {
        const a = at();
        c.overlays.push({ id: uid("z"), type: "zoom_punch", start_ms: a, end_ms: clampEnd(a, 800), center_x: 0.5, center_y: 0.5, zoom: 1.4, ease_ms: 120 });
        return c;
      })}>+ Zoom punch at playhead</button>

      <h4>Callouts</h4>
      <p className="muted small">A word slammed in at a moment (e.g. CLUTCH). Use it for what really happened: proposals only add one when the banner was on screen.</p>
      {comp.overlays.filter((o): o is Callout => o.type === "callout").map((o) => {
        const set = (patch: Partial<Callout>) => update((c) => ((c.overlays = c.overlays.map((x) => (x.id === o.id ? ({ ...x, ...patch } as typeof x) : x))), c));
        return (
          <div className="hook-row" key={o.id} title={o.evidence_ids.length ? `evidence: ${o.evidence_ids.join(", ")}` : "added by hand"}>
            <input value={o.text} maxLength={24} onChange={(e) => e.target.value.trim() && set({ text: e.target.value })} />
            <TimeInput value={o.start_ms} max={clip - 1} onChange={(v) => set({ start_ms: v })} />→
            <TimeInput value={o.end_ms} max={clip} onChange={(v) => set({ end_ms: v })} />
            <button className="link small" onClick={() => seek(o.start_ms)}>▶</button>
            <button className="link small danger" onClick={() => update((c) => ((c.overlays = c.overlays.filter((x) => x.id !== o.id)), c))}>remove</button>
          </div>
        );
      })}
      <button className="secondary" onClick={() => update((c) => {
        const a = at();
        c.overlays.push({ id: uid("co"), type: "callout", text: "CLUTCH", start_ms: a, end_ms: clampEnd(a, 1500), evidence_ids: [] });
        return c;
      })}>+ Callout at playhead</button>

      <h4>Ending</h4>
      <label className="row">
        <input type="checkbox" checked={h.loop_ending.enabled} onChange={(e) => update((c) => ((c.hooks.loop_ending.enabled = e.target.checked), c))} />
        Loop-friendly ending (cross-fade into the first frame)
      </label>
      {h.loop_ending.enabled && (
        <Slider label="Cross-fade" value={h.loop_ending.crossfade_ms} min={100} max={1500} step={50}
          onChange={(v) => update((c) => ((c.hooks.loop_ending.crossfade_ms = v), c))} fmt={(v) => `${v} ms`} />
      )}
      <TransitionsSection comp={comp} update={update} />
      {variants && <VariantsSection comp={comp} update={update} projectId={projectId} flush={flush} replace={replace} editVariant={variants.editVariant} />}
    </div>
  );
}
