import type { Composition } from "@studio/composition";
import { Slider } from "./fields";

export function LayoutPanel({
  comp,
  update,
}: {
  comp: Composition;
  update: (fn: (c: Composition) => Composition) => void;
}) {
  const L = comp.layout;
  return (
    <div className="panel-body">
      <div className="row">
        {(["center_crop", "blurred_fill"] as const).map((t) => (
          <label key={t} className="radio">
            <input
              type="radio"
              checked={L.type === t}
              onChange={() => update((c) => ((c.layout.type = t), c))}
            />
            {t === "center_crop" ? "Crop around crosshair" : "Full frame on blurred background"}
          </label>
        ))}
      </div>
      {L.type === "center_crop" ? (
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
