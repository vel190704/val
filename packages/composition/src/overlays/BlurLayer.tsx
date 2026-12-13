import { AbsoluteFill, Sequence, useVideoConfig } from "remotion";
import { msToFrame } from "../props";
import type { BlurBox } from "../types.generated";

/** blur_box overlays: blur whatever is under the rectangle (the laid-out gameplay). */
export function BlurLayer({ boxes }: { boxes: BlurBox[] }) {
  const { fps, width, height } = useVideoConfig();
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {boxes.map((b) => {
        const from = msToFrame(b.start_ms, fps);
        const len = msToFrame(b.end_ms, fps) - from;
        return len > 0 ? (
          <Sequence key={b.id} from={from} durationInFrames={len} layout="none">
            <div
              style={{
                position: "absolute", left: b.x * width, top: b.y * height, width: b.w * width, height: b.h * height,
                backdropFilter: `blur(${b.strength}px)`, WebkitBackdropFilter: `blur(${b.strength}px)`,
                background: "rgba(0,0,0,0.05)", borderRadius: 10,
              }}
            />
          </Sequence>
        ) : null;
      })}
    </AbsoluteFill>
  );
}
