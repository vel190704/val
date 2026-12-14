import { AbsoluteFill, Sequence, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { CARD_TOP, DIALOGUE } from "../geometry";
import { msToFrame } from "../props";
import type { PlayerDialogue } from "../types.generated";
import { agentOf, nameStyle, Portrait, type Speaker } from "./SpeakerTag";


function Card({ d, s }: { d: PlayerDialogue; s: Speaker }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const k = spring({ frame: f, fps, config: { damping: 14, stiffness: 170 } });
  const a = agentOf(s);
  return (
    <div
      style={{
        position: "absolute",
        left: DIALOGUE.x,
        width: DIALOGUE.w,
        top: CARD_TOP[d.position],
        transform: `translateX(${(1 - k) * -120}px)`,
        opacity: k,
        display: "flex",
        gap: DIALOGUE.gap,
        alignItems: "flex-start",
      }}
    >
      <Portrait s={s} size={DIALOGUE.portrait} />
      <div style={{ background: "rgba(10,12,18,0.86)", borderLeft: `${DIALOGUE.borderL}px solid ${a.color}`, borderRadius: 18, padding: `${DIALOGUE.padY}px ${DIALOGUE.padX}px`, maxWidth: DIALOGUE.bubbleMaxW, boxSizing: "border-box" }}>
        <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: DIALOGUE.nameFont, lineHeight: DIALOGUE.nameLineH, color: a.color }}>
          <span style={nameStyle(s)}>{s.username}</span>{a.name && <span style={{ color: "#aaa", fontWeight: 700, fontSize: 24 }}> · {a.name}</span>}
        </div>
        <div style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: DIALOGUE.font, color: "white", lineHeight: DIALOGUE.lineH, overflowWrap: "break-word" }}>{d.text}</div>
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
