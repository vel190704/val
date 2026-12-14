import { PRESETS, type Composition, type StyleOverrides } from "@studio/composition";
import { useState } from "react";
import { api } from "../api";
import { BrandingFields } from "./BrandingFields";
import { PresetsSection } from "./PresetsSection";
import { Slider } from "./fields";

export function StylePanel({
  comp,
  update,
  projectId,
  replace,
  flush,
}: {
  comp: Composition;
  update: (fn: (c: Composition) => Composition) => void;
  projectId: string;
  replace: (c: Composition) => void;
  flush: () => Promise<void>;
}) {
  const [msg, setMsg] = useState<string | null>(null);
  const o = comp.captions.style_overrides;
  const p = PRESETS[comp.captions.style_preset];
  const set = (patch: Partial<StyleOverrides>) =>
    update((c) => ((c.captions.style_overrides = { ...c.captions.style_overrides, ...patch }), c));
  const clear = () =>
    update((c) => {
      for (const k of Object.keys(c.captions.style_overrides) as (keyof StyleOverrides)[])
        c.captions.style_overrides[k] = null as never;
      return c;
    });
  return (
    <div className="panel-body">
      <div className="row">
        {(Object.keys(PRESETS) as (keyof typeof PRESETS)[]).map((name) => (
          <label key={name} className="radio">
            <input type="radio" checked={comp.captions.style_preset === name}
              onChange={() => update((c) => ((c.captions.style_preset = name), c))} />
            {name}
          </label>
        ))}
      </div>
      <div className="grid2">
        <label>Size
          <select value={o.size ?? p.size} onChange={(e) => set({ size: e.target.value as "S" | "M" | "L", font_px: null })}>
            <option>S</option><option>M</option><option>L</option>
          </select>
        </label>
        <label>Position
          <select value={o.position ?? p.position} onChange={(e) => set({ position: e.target.value as StyleOverrides["position"] })}>
            <option value="lower_third">lower third</option>
            <option value="center">centre</option>
            <option value="upper_third">upper third</option>
          </select>
        </label>
        <label>Animation
          <select value={o.animation ?? p.animation} onChange={(e) => set({ animation: e.target.value as StyleOverrides["animation"] })}>
            {["none", "pop", "bounce", "fade"].map((a) => <option key={a}>{a}</option>)}
          </select>
        </label>
        <label>Text <input type="color" value={o.fill ?? p.fill} onChange={(e) => set({ fill: e.target.value.toUpperCase() })} /></label>
        <label>Outline <input type="color" value={o.outline ?? p.outline} onChange={(e) => set({ outline: e.target.value.toUpperCase() })} /></label>
        <label>Emphasis <input type="color" value={o.highlight_color ?? p.highlight} onChange={(e) => set({ highlight_color: e.target.value.toUpperCase() })} /></label>
        <label><input type="checkbox" checked={o.shadow ?? p.shadow} onChange={(e) => set({ shadow: e.target.checked })} /> shadow</label>
        <label><input type="checkbox" checked={o.uppercase ?? p.uppercase} onChange={(e) => set({ uppercase: e.target.checked })} /> UPPERCASE</label>
      </div>
      <Slider label="Outline" value={o.outline_px ?? p.outlinePx} min={0} max={30} step={1}
        onChange={(v) => set({ outline_px: v })} fmt={(v) => `${v}px`} />
      <Slider label="Nudge up/down" value={o.y_offset_px ?? 0} min={-400} max={400} step={10}
        onChange={(v) => set({ y_offset_px: v })} fmt={(v) => `${v}px`} />
      <button className="link small" onClick={clear}>reset to preset</button>
      <h4>Title bar</h4>
      <input placeholder="optional, e.g. 'when your duo finally listens'" value={comp.title_bar.text ?? ""}
        onChange={(e) => update((c) => ((c.title_bar.text = e.target.value || null), c))} />
      <h4>Logo &amp; handle</h4>
      <BrandingFields b={comp.branding} set={(patch) => update((c) => ((c.branding = { ...c.branding, ...patch }), c))} />
      <div className="row">
        <button className="secondary" onClick={async () => {
          try {
            replace(await api.post<Composition>(`/projects/${projectId}/composition/apply-brand-kit`));
            setMsg("Brand kit applied.");
          } catch (e) {
            setMsg(String((e as Error).message));
          }
        }}>Apply brand kit</button>
        <a className="small" href="#/brand">edit brand kit</a>
        {msg && <span className="small muted">{msg}</span>}
      </div>
      <PresetsSection projectId={projectId} flush={flush} replace={replace} />
    </div>
  );
}
