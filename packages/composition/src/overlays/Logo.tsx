import { AbsoluteFill, Img } from "remotion";
import type { Branding } from "../types.generated";

const POS = {
  top_left: { top: 210, left: 50 },
  top_right: { top: 210, right: 50 },
  bottom_left: { bottom: 460, left: 50 },
  bottom_right: { bottom: 460, right: 190 },
} as const;

export function Logo({ branding, src }: { branding: Branding; src?: string | null }) {
  if (!src) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <Img
        src={src}
        style={{ position: "absolute", height: 110, opacity: branding.opacity, ...POS[branding.position] }}
      />
    </AbsoluteFill>
  );
}
