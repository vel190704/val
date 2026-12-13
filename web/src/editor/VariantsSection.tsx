import type { Composition, HookVariant } from "@studio/composition";
import { useState } from "react";
import { api } from "../api";

type Update = (fn: (c: Composition) => Composition) => void;

const describeHooks = (h: HookVariant["hooks"]) =>
  [h.cold_open && "cold open", h.freeze_frames.length && `${h.freeze_frames.length} freeze`,
   h.replays.length && `${h.replays.length} replay`, h.speed_ramps.length && `${h.speed_ramps.length} ramp`,
   h.loop_ending.enabled && "loop"].filter(Boolean).join(" · ") || "no hooks";

/** Hook variants (M6): alternative openings of this Short, rendered side by side to A/B them. */
export function VariantsSection({ comp, update, projectId }: { comp: Composition; update: Update; projectId: string }) {
  const [msg, setMsg] = useState<string | null>(null);
  const vs = comp.variants;
  const setV = (id: string, patch: Partial<HookVariant>) =>
    update((c) => ((c.variants = c.variants.map((v) => (v.id === id ? { ...v, ...patch } : v))), c));
  const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
  return (
    <>
      <h4>Variants</h4>
      <p className="muted small">
        Alternative openings of the same Short (render them all in <i>Render</i> and see which works on the channel).
        The hooks above are the main version; <b>edit</b> loads a variant there so you can tweak it, then <b>save from above</b>.
      </p>
      {vs.map((v) => (
        <div className="hook-row" key={v.id}>
          <input value={v.name} style={{ width: 140 }} onChange={(e) => setV(v.id, { name: e.target.value || "variant" })} />
          <span className="small muted grow">{describeHooks(v.hooks)}</span>
          <button className="link small" title="replace the hooks above with this variant's"
            onClick={() => update((c) => ((c.hooks = clone(v.hooks)), c))}>edit</button>
          <button className="link small" title="store the hooks above in this variant"
            onClick={() => setV(v.id, { hooks: clone(comp.hooks) })}>save from above</button>
          <button className="link small danger" onClick={() => update((c) => ((c.variants = c.variants.filter((x) => x.id !== v.id)), c))}>remove</button>
        </div>
      ))}
      <div className="row wrap">
        <button className="secondary small" onClick={async () => {
          try {
            const r = await api.post<{ variants: HookVariant[]; payoff: string }>(`/projects/${projectId}/variants/suggest`);
            update((c) => {
              const ids = new Set(r.variants.map((v) => v.id));
              c.variants = [...c.variants.filter((v) => !ids.has(v.id)), ...r.variants].slice(0, 6);
              return c;
            });
            setMsg(`Built around ${r.payoff}.`);
          } catch (e) { setMsg((e as Error).message); }
        }}>suggest 3 variants</button>
        <button className="secondary small" disabled={vs.length >= 6} onClick={() => update((c) => (c.variants.push({
          id: `v_${Math.random().toString(36).slice(2, 7)}`, name: `Variant ${c.variants.length + 1}`, hooks: clone(c.hooks), title_text: null,
        }), c))}>save hooks above as a variant</button>
      </div>
      {msg && <p className="small muted">{msg}</p>}
    </>
  );
}
