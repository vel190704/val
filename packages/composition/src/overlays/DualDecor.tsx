import { AbsoluteFill } from "remotion";
import { dualTopHeight } from "../layout";
import { LABEL_H, povLabelSlots } from "../povLabels";
import type { Composition } from "../types.generated";
import { agentOf, nameStyle, Portrait, type Speaker } from "./SpeakerTag";

/** Line between the two POVs (top/bottom). Drawn over the base so preview and render match. */
export function DualSeparator({ c }: { c: Composition }) {
  const d = c.layout.dual;
  if (c.layout.type !== "dual_pov" || d.arrangement !== "top_bottom" || !d.separator_px) return null;
  const top = dualTopHeight(d.split);
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div style={{ position: "absolute", left: 0, right: 0, top: top - d.separator_px / 2, height: d.separator_px, background: d.separator_color }} />
    </AbsoluteFill>
  );
}

function Tag({ s, text }: { s: Speaker | null; text: string | null }) {
  const a = s ? agentOf(s) : null;
  return (
    <div style={{ display: "inline-flex", alignItems: "center", gap: 12, height: LABEL_H, boxSizing: "border-box", padding: s ? "6px 22px 6px 6px" : "6px 22px", borderRadius: LABEL_H / 2, background: "rgba(0,0,0,0.7)" }}>
      {s && <Portrait s={s} size={LABEL_H - 12} />}
      <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.05 }}>
        <span style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 30, color: "white", ...(s && !text ? nameStyle(s) : {}) }}>{text ?? s?.username}</span>
        {a?.name ? <span style={{ fontFamily: "Montserrat", fontWeight: 700, fontSize: 18, color: a.color, textTransform: "uppercase", letterSpacing: 1 }}>{a.name}</span> : null}
      </div>
    </div>
  );
}

/** A tag per POV: roster player (agent portrait + name, through resolveSpeaker so privacy
 * applies) and/or a short text. `second`: the teammate POV's cleaned size (PiP position). */
export function DualLabels({ c, second, speaker }: { c: Composition; second: { w: number; h: number } | null; speaker: (pid: string) => Speaker | null }) {
  if (c.layout.type !== "dual_pov") return null;
  const lb = c.layout.dual.labels;
  const slots = povLabelSlots(c.layout.dual, second);
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {slots.map((sl) => {
        const pid = sl.which === "main" ? lb.main_player_id : lb.second_player_id;
        const text = (sl.which === "main" ? lb.main_text : lb.second_text) || null;
        const s = pid ? speaker(pid) : null;
        if (!s && !text) return null;
        return (
          <div key={sl.which} style={{ position: "absolute", left: sl.x, top: sl.y }}>
            <Tag s={s} text={text} />
          </div>
        );
      })}
    </AbsoluteFill>
  );
}
