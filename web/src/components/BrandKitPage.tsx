import { PRESETS, type Branding, type Composition } from "@studio/composition";
import { useEffect, useState } from "react";
import { api } from "../api";
import { BrandingFields } from "../editor/BrandingFields";
import { LibraryPicker } from "../editor/LibraryPicker";
import { useLoad } from "../hooks";

interface BrandKit {
  name: string;
  branding: Branding;
  caption_preset: Composition["captions"]["style_preset"];
  caption_overrides: Composition["captions"]["style_overrides"];
  title_bar_style: Composition["title_bar"];
  music_asset_id: string | null;
  loop_ending: boolean;
  palette: string[];
  intro: Composition["intro"] | null;
  outro: Composition["outro"] | null;
  transition: Composition["transition"] | null;
}
interface Profiles { active: string; profiles: (BrandKit & { id: string })[]; created?: string }

/** Brand profiles (H4): one brand kit per channel. The active one is what new Shorts start from;
 * Style → Apply brand kit applies any of them to a project. */
export function BrandKitPage() {
  const { data, error, reload } = useLoad(() => api.get<Profiles>("/brand-profiles"), []);
  const [sel, setSel] = useState<string | null>(null);
  const [kit, setKit] = useState<BrandKit | null>(null);
  const [state, setState] = useState<string>("");
  const [pickMusic, setPickMusic] = useState(false);
  const music = useLoad(() => api.library("music"), []);
  const id = sel ?? data?.active ?? null;
  useEffect(() => {
    const p = data?.profiles.find((x) => x.id === id);
    if (p) { const { id: _drop, ...k } = p; void _drop; setKit(k); }
  }, [data, id]);
  if (error) return <p className="error">{error}</p>;
  if (!kit || !data || !id) return <p className="muted">loading…</p>;
  const save = async (k: BrandKit) => {
    setKit(k);
    setState("saving…");
    try {
      setKit(await api.put<BrandKit>(`/brand-profiles/${id}`, k));
      setState("saved");
      reload();
    } catch (e) {
      setState(String((e as Error).message));
    }
  };
  const act = async (fn: () => Promise<Profiles>) => {
    try { const r = await fn(); if (r.created) setSel(r.created); reload(); } catch (e) { setState(String((e as Error).message)); }
  };
  const m = music.data?.find((x) => x.id === kit.music_asset_id);
  return (
    <div className="narrow">
      <h1>Brand profiles</h1>
      <p className="muted small">One brand kit per channel. New Shorts start from the <b>active</b> one; existing projects pick any of them with <i>Style → Apply brand kit</i>. <span className="save">{state}</span></p>
      <div className="row wrap">
        {data.profiles.map((p) => (
          <button key={p.id} className={`secondary small ${p.id === id ? "on" : ""}`} onClick={() => setSel(p.id)}>
            {p.name}{p.id === data.active ? " ★" : ""}
          </button>
        ))}
        <button className="link small" onClick={() => {
          const name = prompt("Name of the new profile (e.g. the channel's name)", `${kit.name} copy`);
          if (name) act(() => api.post<Profiles>("/brand-profiles", { name, copy_from: id }));
        }}>+ new (copy of this)</button>
      </div>
      <div className="panel">
        <div className="row wrap">
          <label>Name <input value={kit.name} maxLength={40} onChange={(e) => setKit({ ...kit, name: e.target.value })} onBlur={() => kit.name.trim() && save(kit)} /></label>
          {id !== data.active ? <button className="secondary small" onClick={() => act(() => api.post<Profiles>(`/brand-profiles/${id}/activate`))}>make active (default for new Shorts)</button>
            : <span className="small muted">★ active: new Shorts start from this</span>}
          {data.profiles.length > 1 && <button className="link small danger" onClick={() => {
            if (confirm(`Delete the brand profile “${kit.name}”? Projects keep what was applied.`)) { setSel(null); act(() => api.del(`/brand-profiles/${id}`) as unknown as Promise<Profiles>); }
          }}>delete</button>}
        </div>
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
        <h4>Colours</h4>
        <p className="muted small">The channel's palette (up to 6): quick picks for caption and highlight colours.</p>
        <div className="row wrap">
          {kit.palette.map((c, i) => (
            <span key={i} className="row">
              <input type="color" value={c.slice(0, 7)} onChange={(e) => setKit({ ...kit, palette: kit.palette.map((x, j) => (j === i ? e.target.value.toUpperCase() : x)) })} onBlur={() => save(kit)} />
              <button className="link small" onClick={() => save({ ...kit, palette: kit.palette.filter((_, j) => j !== i) })}>×</button>
            </span>
          ))}
          {kit.palette.length < 6 && <button className="link small" onClick={() => save({ ...kit, palette: [...kit.palette, "#FF4655"] })}>+ colour</button>}
        </div>
        <div className="row wrap small">
          <span>Caption fill</span>{kit.palette.map((c) => <button key={c} className="swatch" title={c} style={{ background: c, width: 18, height: 18 }} onClick={() => save({ ...kit, caption_overrides: { ...kit.caption_overrides, fill: c } })} />)}
          <span>highlight</span>{kit.palette.map((c) => <button key={c} className="swatch" title={c} style={{ background: c, width: 18, height: 18 }} onClick={() => save({ ...kit, caption_overrides: { ...kit.caption_overrides, highlight_color: c } })} />)}
          {(kit.caption_overrides.fill || kit.caption_overrides.highlight_color) && <button className="link small" onClick={() => save({ ...kit, caption_overrides: { ...kit.caption_overrides, fill: null, highlight_color: null } })}>preset colours</button>}
        </div>
        <h4>Intro, outro, transitions</h4>
        <p className="muted small">Applied with the profile; “keep” leaves each project's own.</p>
        <div className="row wrap small">
          <label>Intro <select value={kit.intro?.style ?? ""} onChange={(e) => save({ ...kit, intro: e.target.value ? { duration_ms: 1800, text: null, ...(kit.intro ?? {}), style: e.target.value as NonNullable<BrandKit["intro"]>["style"] } : null })}>
            <option value="">keep</option><option value="none">none</option><option value="player_cards">player introduction cards</option><option value="title_slam">title slam</option>
          </select></label>
          <label>Outro <select value={kit.outro?.style ?? ""} onChange={(e) => save({ ...kit, outro: e.target.value ? { duration_ms: 2000, text: "Follow for more", ...(kit.outro ?? {}), style: e.target.value as NonNullable<BrandKit["outro"]>["style"] } : null })}>
            <option value="">keep</option><option value="none">none</option><option value="follow_card">follow card (logo + handle)</option>
          </select></label>
          {kit.outro?.style === "follow_card" && <input value={kit.outro.text} maxLength={40} onChange={(e) => setKit({ ...kit, outro: { ...kit.outro!, text: e.target.value } })} onBlur={() => save(kit)} />}
          <label>Transition <select value={kit.transition?.style ?? ""} onChange={(e) => save({ ...kit, transition: e.target.value ? { duration_ms: 260, sfx_asset_id: null, sfx_gain_db: -6, ...(kit.transition ?? {}), style: e.target.value as NonNullable<BrandKit["transition"]>["style"] } : null })}>
            <option value="">keep</option>{["cut", "flash", "dip", "zoom", "whip"].map((x) => <option key={x} value={x}>{x}</option>)}
          </select></label>
        </div>
      </div>
    </div>
  );
}
