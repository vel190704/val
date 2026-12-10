import { PRESETS, type Branding, type Composition } from "@studio/composition";
import { useEffect, useState } from "react";
import { api } from "../api";
import { BrandingFields } from "../editor/BrandingFields";
import { LibraryPicker } from "../editor/LibraryPicker";
import { useLoad } from "../hooks";

interface BrandKit {
  branding: Branding;
  caption_preset: Composition["captions"]["style_preset"];
  caption_overrides: Composition["captions"]["style_overrides"];
  title_bar_style: Composition["title_bar"];
  music_asset_id: string | null;
  loop_ending: boolean;
}

export function BrandKitPage() {
  const { data, error } = useLoad(() => api.get<BrandKit>("/brand-kit"), []);
  const [kit, setKit] = useState<BrandKit | null>(null);
  const [state, setState] = useState<string>("");
  const [pickMusic, setPickMusic] = useState(false);
  const music = useLoad(() => api.library("music"), []);
  useEffect(() => setKit(data), [data]);
  if (error) return <p className="error">{error}</p>;
  if (!kit) return <p className="muted">loading…</p>;
  const save = async (k: BrandKit) => {
    setKit(k);
    setState("saving…");
    try {
      setKit(await api.put<BrandKit>("/brand-kit", k));
      setState("saved");
    } catch (e) {
      setState(String((e as Error).message));
    }
  };
  const m = music.data?.find((x) => x.id === kit.music_asset_id);
  return (
    <div className="narrow">
      <h1>Brand kit</h1>
      <p className="muted small">Channel defaults for every new Short. Existing projects pick them up with <i>Style → Apply brand kit</i>. <span className="save">{state}</span></p>
      <div className="panel">
        <h4>Logo &amp; handle</h4>
        <BrandingFields b={kit.branding} set={(patch) => save({ ...kit, branding: { ...kit.branding, ...patch } })} />
        <h4>Captions</h4>
        <div className="row">
          {(Object.keys(PRESETS) as BrandKit["caption_preset"][]).map((name) => (
            <label key={name} className="radio">
              <input type="radio" checked={kit.caption_preset === name} onChange={() => save({ ...kit, caption_preset: name })} />
              {name}
            </label>
          ))}
        </div>
        <h4>Music</h4>
        <div className="row">
          <span>{m ? `${m.name} (${m.licence})` : <span className="muted">none</span>}</span>
          <button className="secondary small" onClick={() => setPickMusic((p) => !p)}>{m ? "change" : "pick default music"}</button>
          {m && <button className="link small" onClick={() => save({ ...kit, music_asset_id: null })}>remove</button>}
        </div>
        {pickMusic && <LibraryPicker kinds={["music"]} onPick={(it) => { setPickMusic(false); music.reload(); save({ ...kit, music_asset_id: it.id }); }} />}
        <h4>Ending</h4>
        <label className="row">
          <input type="checkbox" checked={kit.loop_ending} onChange={(e) => save({ ...kit, loop_ending: e.target.checked })} />
          Loop-friendly ending by default
        </label>
      </div>
    </div>
  );
}
