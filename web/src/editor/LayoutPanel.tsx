import type { Composition, HudPanel } from "@studio/composition";
import { CleanupSection } from "./CleanupSection";
import { DualPovSection } from "./DualPovSection";
import { PovCutsSection } from "./PovCutsSection";
import { PovRecommendationCard } from "./PovRecommendation";
import { Slider } from "./fields";

// VALORANT HUD regions on a 16:9 recording at default HUD settings (adjust per your settings).
const HUD_PRESETS: Omit<HudPanel, "id">[] = [
  { name: "Killfeed", src_x: 0.7, src_y: 0.08, src_w: 0.29, src_h: 0.22, dst_x: 0.5, dst_y: 0.17, dst_w: 0.86, border_px: 4, border_color: "#FFFFFF", enabled: true },
  { name: "Minimap", src_x: 0.005, src_y: 0.02, src_w: 0.21, src_h: 0.37, dst_x: 0.25, dst_y: 0.3, dst_w: 0.42, border_px: 4, border_color: "#FFFFFF", enabled: true },
  { name: "Health & abilities", src_x: 0.3, src_y: 0.88, src_w: 0.4, src_h: 0.115, dst_x: 0.5, dst_y: 0.7, dst_w: 0.9, border_px: 0, border_color: "#FFFFFF", enabled: true },
  { name: "Score & timer", src_x: 0.36, src_y: 0.0, src_w: 0.28, src_h: 0.075, dst_x: 0.5, dst_y: 0.08, dst_w: 0.7, border_px: 0, border_color: "#FFFFFF", enabled: true },
];

function HudPanelEditor({ p, set, remove }: { p: HudPanel; set: (patch: Partial<HudPanel>) => void; remove: () => void }) {
  return (
    <details className="hook-card" open={false}>
      <summary className="hook-row">
        <input type="checkbox" checked={p.enabled} onChange={(e) => set({ enabled: e.target.checked })} onClick={(e) => e.stopPropagation()} />
        <b>{p.name || p.id}</b>
        <span className="muted small">click to adjust</span>
        <button className="link small danger" onClick={(e) => { e.preventDefault(); remove(); }}>remove</button>
      </summary>
      <p className="muted small">From the recording (fractions of the frame):</p>
      <Slider label="left" value={p.src_x} min={0} max={0.99} step={0.005} onChange={(v) => set({ src_x: v })} fmt={(v) => v.toFixed(3)} />
      <Slider label="top" value={p.src_y} min={0} max={0.99} step={0.005} onChange={(v) => set({ src_y: v })} fmt={(v) => v.toFixed(3)} />
      <Slider label="width" value={p.src_w} min={0.02} max={1} step={0.005} onChange={(v) => set({ src_w: v })} fmt={(v) => v.toFixed(3)} />
      <Slider label="height" value={p.src_h} min={0.02} max={1} step={0.005} onChange={(v) => set({ src_h: v })} fmt={(v) => v.toFixed(3)} />
      <p className="muted small">On the Short:</p>
      <Slider label="centre x" value={p.dst_x} min={0} max={1} step={0.01} onChange={(v) => set({ dst_x: v })} />
      <Slider label="centre y" value={p.dst_y} min={0} max={1} step={0.01} onChange={(v) => set({ dst_y: v })} />
      <Slider label="size" value={p.dst_w} min={0.1} max={1} step={0.01} onChange={(v) => set({ dst_w: v })} />
      <Slider label="border" value={p.border_px} min={0} max={20} step={1} onChange={(v) => set({ border_px: v })} fmt={(v) => `${v}px`} />
      <label className="row small">border colour <input type="color" value={p.border_color.slice(0, 7)} onChange={(e) => set({ border_color: e.target.value.toUpperCase() })} /></label>
    </details>
  );
}

export function LayoutPanel({
  comp,
  update,
  projectId,
  flush,
  showOriginal,
  setShowOriginal,
  playheadMs,
  seek,
}: {
  comp: Composition;
  update: (fn: (c: Composition) => Composition) => void;
  projectId: string;
  flush: () => Promise<void>;
  showOriginal: boolean;
  setShowOriginal: (v: boolean) => void;
  playheadMs: () => number;
  seek: (clipMs: number) => void;
}) {
  const L = comp.layout;
  return (
    <div className="panel-body">
      {comp.sources.length > 1 && <PovRecommendationCard projectId={projectId} comp={comp} update={update} flush={flush} />}
      {comp.sources.length > 1 && <PovCutsSection comp={comp} update={update} playheadMs={playheadMs} seek={seek} />}
      <CleanupSection comp={comp} update={update} showOriginal={showOriginal} setShowOriginal={setShowOriginal} />
      <div className="row">
        {(["center_crop", "blurred_fill", "hud_remix", "dual_pov"] as const).map((t) => (
          <label key={t} className="radio">
            <input
              type="radio"
              checked={L.type === t}
              onChange={() => update((c) => ((c.layout.type = t), c))}
            />
            {{ center_crop: "Crop around crosshair", blurred_fill: "Full frame on blurred background", hud_remix: "HUD remix", dual_pov: "Two POVs" }[t]}
          </label>
        ))}
      </div>
      {L.type === "hud_remix" && (
        <>
          <p className="muted small">Gameplay in the background, HUD pieces (killfeed, minimap…) floated on top. Background:</p>
          <div className="row">
            {(["center_crop", "blurred_fill"] as const).map((t) => (
              <label key={t} className="radio">
                <input type="radio" checked={L.hud.background === t} onChange={() => update((c) => ((c.layout.hud.background = t), c))} />
                {t === "center_crop" ? "crop" : "blurred fill"}
              </label>
            ))}
          </div>
          {L.hud.panels.map((p, i) => (
            <HudPanelEditor key={p.id} p={p}
              set={(patch) => update((c) => ((c.layout.hud.panels[i] = { ...c.layout.hud.panels[i]!, ...patch }), c))}
              remove={() => update((c) => (c.layout.hud.panels.splice(i, 1), c))} />
          ))}
          <div className="row wrap">
            {HUD_PRESETS.map((pr) => (
              <button key={pr.name} className="secondary small"
                onClick={() => update((c) => (c.layout.hud.panels.push({ ...pr, id: `${pr.name.toLowerCase().replace(/\W+/g, "_")}_${Math.random().toString(36).slice(2, 6)}` }), c))}>
                + {pr.name}
              </button>
            ))}
          </div>
          <h4>Background</h4>
        </>
      )}
      {L.type === "dual_pov" ? (
        <DualPovSection comp={comp} update={update} projectId={projectId} flush={flush} />
      ) : (L.type === "hud_remix" ? L.hud.background : L.type) === "center_crop" ? (
        <>
          <Slider label="Centre X" value={L.crop.center_x} min={0} max={1} step={0.01}
            onChange={(v) => update((c) => ((c.layout.crop.center_x = v), c))} />
          <Slider label="Centre Y" value={L.crop.center_y} min={0} max={1} step={0.01}
            onChange={(v) => update((c) => ((c.layout.crop.center_y = v), c))} />
          <Slider label="Zoom" value={L.crop.zoom} min={1} max={4} step={0.05}
            onChange={(v) => update((c) => ((c.layout.crop.zoom = v), c))} fmt={(v) => `${v.toFixed(2)}×`} />
          <button className="link small" onClick={() => update((c) => ((c.layout.crop = { center_x: 0.5, center_y: 0.5, zoom: 1 }), c))}>
            reset to crosshair centre
          </button>
        </>
      ) : (
        <>
          <Slider label="Panel size" value={L.blur_fill.panel_scale} min={0.5} max={2.5} step={0.05}
            onChange={(v) => update((c) => ((c.layout.blur_fill.panel_scale = v), c))} fmt={(v) => `${v.toFixed(2)}×`} />
          <Slider label="Panel height" value={L.blur_fill.panel_y} min={0} max={1} step={0.01}
            onChange={(v) => update((c) => ((c.layout.blur_fill.panel_y = v), c))} />
          <Slider label="Blur" value={L.blur_fill.blur} min={0} max={100} step={1}
            onChange={(v) => update((c) => ((c.layout.blur_fill.blur = v), c))} fmt={(v) => v.toFixed(0)} />
          <Slider label="Darken" value={L.blur_fill.dim} min={0} max={1} step={0.05}
            onChange={(v) => update((c) => ((c.layout.blur_fill.dim = v), c))} />
        </>
      )}
    </div>
  );
}
