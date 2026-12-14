import { AbsoluteFill, interpolate, Sequence, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { msToFrame } from "../props";
import { HOOK_LABEL } from "../geometry";
import type { EditList } from "../timeline";

function Label({ text, kind }: { text: string; kind: string }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = spring({ frame: f, fps, config: { damping: 12, stiffness: 180 } });
  const replay = kind === "replay";
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div
        style={{
          // "wait for it…" centred on HOOK_LABEL.centerY, "▶ REPLAY" from replayTop (geometry.ts)
          position: "absolute",
          left: "50%",
          top: replay ? HOOK_LABEL.replayTop : HOOK_LABEL.centerY,
          transform: `translate(-50%, ${replay ? 0 : -50}%) scale(${0.6 + 0.4 * s}) rotate(${replay ? 0 : -3}deg)`,
          boxSizing: "border-box",
          lineHeight: HOOK_LABEL.lineH,
          opacity: s,
          padding: replay ? `${HOOK_LABEL.replayPadY}px ${HOOK_LABEL.replayPadX}px` : `${HOOK_LABEL.padY}px ${HOOK_LABEL.padX}px`,
          background: replay ? "#E5383B" : "rgba(0,0,0,0.75)",
          color: replay ? "white" : "#FFD60A",
          border: replay ? "none" : `${HOOK_LABEL.border}px solid #FFD60A`,
          borderRadius: 14,
          fontFamily: "Anton",
          fontSize: replay ? HOOK_LABEL.replayFont : HOOK_LABEL.font,
          letterSpacing: HOOK_LABEL.letterSpacing,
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
