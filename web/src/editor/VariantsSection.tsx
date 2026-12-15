import type { Composition, HookVariant } from "@studio/composition";
import { useState } from "react";
import { api } from "../api";
import { describeExtras, describeHooks, variantFromHooks } from "./variantChoice";

type Update = (fn: (c: Composition) => Composition) => void;

interface Why { reasons: string[]; evidence_ids: string[]; duration_ms: number; effects: number; changes?: string[] }
interface Promoted { composition: Composition; promoted: string; changes: string[]; previous_variant_id: string | null }
interface Suggested { variants: HookVariant[]; payoff: string; basis: "evidence" | "presets"; why: Record<string, Why>; notes: string[] }

/** Variants (M6): alternative versions of this Short, rendered side by side to A/B them.
 * G5: suggestions come from the strongest moment in the clip (story plan, teaser, replay, straight;
 * each with its reasons), or fixed presets when nothing was detected there. F7: a variant can
 * also have its own POV, music and memes; promote makes one the main edit (the edit before is
 * kept as the variant "Previous main" and in Versions). */
export function VariantsSection({ comp, update, projectId, flush, replace }: {
  comp: Composition; update: Update; projectId: string; flush: () => Promise<void>; replace: (c: Composition) => void;
}) {
  const [msg, setMsg] = useState<string | null>(null);
  const [why, setWhy] = useState<Record<string, Why>>({});
  const vs = comp.variants;
  const setV = (id: string, patch: Partial<HookVariant>) =>
    update((c) => ((c.variants = c.variants.map((v) => (v.id === id ? { ...v, ...patch } : v))), c));
  const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
  return (
    <>
      <h4>Variants</h4>
      <p className="muted small">
        Alternative versions of the same Short (render them all in <i>Render</i> and see which works on the channel).
        The hooks above are the main version; <b>edit</b> loads a variant's hooks there so you can tweak them, then <b>save from above</b>.
        A variant can also bring its own POV, music and memes; <b>promote</b> makes it the main edit.
      </p>
      {vs.map((v) => (
        <div className="hook-row" key={v.id}>
          <input value={v.name} style={{ width: 140 }} onChange={(e) => setV(v.id, { name: e.target.value || "variant" })} />
          <span className="small muted grow" title={why[v.id]?.reasons.join("\n")}>
            {describeHooks(v.hooks)}{v.title_text ? ` · title “${v.title_text}”` : ""}
            {describeExtras(v, comp).map((x) => <span key={x} className="tag small" style={{ marginLeft: 6 }}>{x}</span>)}
            {why[v.id] && ` · ${(why[v.id]!.duration_ms / 1000).toFixed(1)} s · ${why[v.id]!.effects} effect${why[v.id]!.effects === 1 ? "" : "s"}`}
            {why[v.id] && <><br />{why[v.id]!.reasons[0]}</>}
          </span>
          <button className="link small" title="replace the hooks above with this variant's"
            onClick={() => update((c) => ((c.hooks = clone(v.hooks)), c))}>edit</button>
          <button className="link small" title="store the hooks above in this variant"
            onClick={() => setV(v.id, { hooks: clone(comp.hooks) })}>save from above</button>
          <button className="link small" title="make this variant the main edit (hooks, title, POV, music, memes)"
            onClick={async () => {
              const extra = describeExtras(v, comp);
              if (!window.confirm(`Make “${v.name}” the main edit?\n\nIt replaces the hooks${v.title_text != null ? ", title" : ""}${extra.length ? `, ${extra.join(", ")}` : ""} above. `
                + "Your current edit is kept as the variant “Previous main” and in Versions.")) return;
              try {
                await flush();
                const r = await api.post<Promoted>(`/projects/${projectId}/variants/${v.id}/promote`, { keep_previous: true });
                replace(r.composition);
                setMsg(`“${r.promoted}” is now the main edit (${r.changes.join(", ")}). The edit before is the variant “Previous main”; promote it to go back.`);
              } catch (e) { setMsg((e as Error).message); }
            }}>promote</button>
          <button className="link small danger" onClick={() => {
            if (why[v.id]) api.feedback("variant", "rejected", { approach: v.id }, projectId);
            update((c) => ((c.variants = c.variants.filter((x) => x.id !== v.id)), c));
          }}>remove</button>
        </div>
      ))}
      <div className="row wrap">
        <button className="secondary small" onClick={async () => {
          try {
            const r = await api.post<Suggested>(`/projects/${projectId}/variants/suggest`);
            update((c) => {
              const ids = new Set(r.variants.map((v) => v.id));
              c.variants = [...c.variants.filter((v) => !ids.has(v.id)), ...r.variants].slice(0, 6);
              return c;
            });
            setWhy((w) => ({ ...w, ...r.why }));
            setMsg(r.variants.length === 0 ? `Nothing new to suggest. ${r.notes.join(" ")}`
              : `${r.basis === "evidence" ? "From what was detected" : "Presets"}: built around ${r.payoff}. ${r.notes.join(" ")}`);
          } catch (e) { setMsg((e as Error).message); }
        }}>suggest variants</button>
        <button className="secondary small" disabled={vs.length >= 6} onClick={() => update((c) => (c.variants.push(
          variantFromHooks(c, `v_${Math.random().toString(36).slice(2, 7)}`)), c))}>save hooks above as a variant</button>
      </div>
      {msg && <p className="small muted">{msg}</p>}
    </>
  );
}
