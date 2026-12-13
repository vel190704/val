import { AbsoluteFill, Sequence, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { msToFrame } from "../props";
import type { PlayerDialogue } from "../types.generated";
import { agentOf, nameStyle, Portrait, type Speaker } from "./SpeakerTag";

const TOP = { top: 330, middle: 820, bottom: 1240 } as const;

function Card({ d, s }: { d: PlayerDialogue; s: Speaker }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const k = spring({ frame: f, fps, config: { damping: 14, stiffness: 170 } });
  const a = agentOf(s);
  return (
    <div
      style={{
        position: "absolute",
        left: 60,
        width: 840,
        top: TOP[d.position],
        transform: `translateX(${(1 - k) * -120}px)`,
        opacity: k,
        display: "flex",
        gap: 18,
        alignItems: "flex-start",
      }}
    >
      <Portrait s={s} size={110} />
      <div style={{ background: "rgba(10,12,18,0.86)", borderLeft: `8px solid ${a.color}`, borderRadius: 18, padding: "14px 22px", maxWidth: 700 }}>
        <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 30, color: a.color }}>
          <span style={nameStyle(s)}>{s.username}</span>{a.name && <span style={{ color: "#aaa", fontWeight: 700, fontSize: 24 }}> · {a.name}</span>}
        </div>
        <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 44, color: "white", lineHeight: 1.15 }}>{d.text}</div>
      </div>
    </div>
  );
}

/** player_dialogue overlays (mapped to output time): agent portrait + username + the line. */
export function DialogueLayer({ items, speaker }: { items: PlayerDialogue[]; speaker: (playerId: string) => Speaker | null }) {
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {items.map((d) => {
        const s = speaker(d.player_id);
        const from = msToFrame(d.start_ms, fps);
        const len = msToFrame(d.end_ms, fps) - from;
        return s && len > 0 ? (
          <Sequence key={d.id} from={from} durationInFrames={len} layout="none">
            <Card d={d} s={s} />
          </Sequence>
        ) : null;
      })}
    </AbsoluteFill>
  );
}
