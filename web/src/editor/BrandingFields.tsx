import type { Branding } from "@studio/composition";
import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";
import { Slider } from "./fields";
import { LibraryPicker } from "./LibraryPicker";

/** Logo (library item of kind "logo"), @handle, position, size, opacity. */
export function BrandingFields({ b, set }: { b: Branding; set: (patch: Partial<Branding>) => void }) {
  const [picking, setPicking] = useState(false);
  const logos = useLoad(() => api.library("logo"), [b.logo_asset_id]);
  const logo = logos.data?.find((l) => l.id === b.logo_asset_id);
  return (
    <div>
      <div className="row">
        {logo ? <img src={logo.url} alt="" style={{ height: 40 }} /> : <span className="muted small">no logo</span>}
        <button className="secondary small" onClick={() => setPicking((p) => !p)}>{logo ? "change logo" : "pick logo"}</button>
        {logo && <button className="link small" onClick={() => set({ logo_asset_id: null })}>remove</button>}
      </div>
      {picking && <LibraryPicker kinds={["logo"]} onPick={(it) => { set({ logo_asset_id: it.id }); setPicking(false); }} />}
      <div className="grid2">
        <label>Handle <input placeholder="@yourchannel" value={b.handle ?? ""} onChange={(e) => set({ handle: e.target.value || null })} /></label>
        <label>Corner
          <select value={b.position} onChange={(e) => set({ position: e.target.value as Branding["position"] })}>
            <option value="top_left">top left</option>
            <option value="top_right">top right</option>
            <option value="bottom_left">bottom left</option>
            <option value="bottom_right">bottom right</option>
          </select>
        </label>
      </div>
      <Slider label="Logo size" value={b.size_px} min={40} max={400} step={10} onChange={(v) => set({ size_px: v })} fmt={(v) => `${v}px`} />
      <Slider label="Opacity" value={b.opacity} min={0} max={1} step={0.05} onChange={(v) => set({ opacity: v })} />
    </div>
  );
}
