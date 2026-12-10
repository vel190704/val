import type React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { msToFrame } from "../props";
import type { ZoomPunch as Zoom } from "../types.generated";

/** Scales its children (the gameplay) during zoom_punch overlays: ease in, hold, ease out. */
export function ZoomPunchWrap({ zooms, children }: { zooms: Zoom[]; children: React.ReactNode }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  let scale = 1;
  let ox = 540;
  let oy = 960;
  for (const z of zooms) {
    const a = msToFrame(z.start_ms, fps);
    const b = msToFrame(z.end_ms, fps);
    if (f < a || f >= b) continue;
    const e = Math.max(1, Math.min(msToFrame(z.ease_ms, fps), Math.floor((b - a) / 2)));
    const k = interpolate(f, [a, a + e, b - e, b], [0, 1, 1, 0], {
      easing: Easing.out(Easing.cubic),
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
    scale = 1 + (z.zoom - 1) * k;
    ox = z.center_x * 1080;
    oy = z.center_y * 1920;
  }
  return (
    <AbsoluteFill style={{ overflow: "hidden" }}>
      <AbsoluteFill style={{ transform: `scale(${scale})`, transformOrigin: `${ox}px ${oy}px` }}>{children}</AbsoluteFill>
    </AbsoluteFill>
  );
}
