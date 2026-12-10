import { AbsoluteFill, interpolate, Sequence, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { msToFrame } from "../props";
import type { EditList } from "../timeline";

function Label({ text, kind }: { text: string; kind: string }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = spring({ frame: f, fps, config: { damping: 12, stiffness: 180 } });
  const replay = kind === "replay";
  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: replay ? "flex-start" : "center", pointerEvents: "none" }}>
      <div
        style={{
          marginTop: replay ? 300 : -380,
          transform: `scale(${0.6 + 0.4 * s}) rotate(${replay ? 0 : -3}deg)`,
          opacity: s,
          padding: replay ? "10px 28px" : "14px 34px",
          background: replay ? "#E5383B" : "rgba(0,0,0,0.75)",
          color: replay ? "white" : "#FFD60A",
          border: replay ? "none" : "4px solid #FFD60A",
          borderRadius: 14,
          fontFamily: "Anton",
          fontSize: replay ? 64 : 84,
          letterSpacing: 2,
          textTransform: "uppercase",
          whiteSpace: "nowrap",
        }}
      >
        {replay ? `▶ ${text}` : text}
      </div>
    </AbsoluteFill>
  );
}

function Flash({ frames }: { frames: number }) {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{ background: "white", opacity: interpolate(f, [0, frames], [0.9, 0], { extrapolateRight: "clamp" }) }} />;
}

/** Labels on teaser/freeze/replay pieces ("wait for it…", "REPLAY") + the flash after a cold open. */
export function HookOverlay({ el, flashMs }: { el: EditList; flashMs: number }) {
  const { fps } = useVideoConfig();
  const flash = msToFrame(flashMs, fps);
  return (
    <>
      {el.pieces.map((p, i) => {
        if (!p.label || p.kind === "main") return null;
        const from = msToFrame(p.out_start_ms, fps);
        const len = msToFrame(p.out_end_ms, fps) - from;
        return len > 0 ? (
          <Sequence key={i} from={from} durationInFrames={len} layout="none">
            <Label text={p.label} kind={p.kind} />
          </Sequence>
        ) : null;
      })}
      {el.flash_at_ms !== null && flash > 0 ? (
        <Sequence from={msToFrame(el.flash_at_ms, fps)} durationInFrames={flash} layout="none">
          <Flash frames={flash} />
        </Sequence>
      ) : null}
    </>
  );
}
