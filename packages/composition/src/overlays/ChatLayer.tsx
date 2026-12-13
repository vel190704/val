import { AbsoluteFill, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { msToFrame } from "../props";
import type { ChatCard } from "../types.generated";
import { agentOf, nameStyle, Portrait, type Speaker } from "./SpeakerTag";

const TOP = { top: 330, middle: 820, bottom: 1240 } as const;
export const CHANNEL = {
  team: { label: "TEAM", color: "#5CE1E6" },
  all: { label: "ALL", color: "#FFB347" },
  party: { label: "PARTY", color: "#C792EA" },
} as const;

function Line({ card, s, age }: { card: ChatCard; s: Speaker; age: number }) {
  const { fps } = useVideoConfig();
  const k = spring({ frame: age, fps, config: { damping: 15, stiffness: 180 } });
  const a = agentOf(s);
  const ch = CHANNEL[card.channel];
  return (
    <div
      style={{
        display: "flex", alignItems: "center", gap: 14, padding: "10px 18px 10px 10px", borderRadius: 16,
        background: card.highlight ? "rgba(12,14,20,0.9)" : "rgba(12,14,20,0.62)",
        borderLeft: `7px solid ${card.highlight ? ch.color : "transparent"}`,
        transform: `translateY(${(1 - k) * 40}px) scale(${0.96 + 0.04 * k})`, opacity: k,
        maxWidth: 900,
      }}
    >
      <Portrait s={s} size={64} />
      <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 36, lineHeight: 1.2, color: "white" }}>
        <span style={{ color: ch.color, fontSize: 26, marginRight: 10 }}>({ch.label})</span>
        <span style={{ color: a.color === "#8A8F98" ? "#DDE2EA" : a.color, ...nameStyle(s) }}>{s.username}</span>
        <span style={{ color: "#B8BEC8" }}>: </span>
        {card.message}
      </div>
    </div>
  );
}

/** chat_card overlays (already in output time): cards visible together at one position stack
 * like a chat log, oldest on top. Sender → roster → portrait + username (rule 3). */
export function ChatLayer({ cards, sender }: { cards: ChatCard[]; sender: (c: ChatCard) => Speaker }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const live = cards
    .filter((c) => frame >= msToFrame(c.start_ms, fps) && frame < msToFrame(c.end_ms, fps))
    .sort((a, b) => a.start_ms - b.start_ms);
  if (!live.length) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {(["top", "middle", "bottom"] as const).map((pos) => {
        const here = live.filter((c) => c.position === pos);
        return here.length ? (
          <div key={pos} style={{ position: "absolute", left: 60, right: 60, top: TOP[pos], display: "flex", flexDirection: "column", gap: 12, alignItems: "flex-start" }}>
            {here.map((c) => <Line key={c.id} card={c} s={sender(c)} age={frame - msToFrame(c.start_ms, fps)} />)}
          </div>
        ) : null;
      })}
    </AbsoluteFill>
  );
}
