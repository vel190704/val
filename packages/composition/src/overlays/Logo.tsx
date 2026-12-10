import { AbsoluteFill, Img } from "remotion";
import type { Branding } from "../types.generated";

// Kept clear of YouTube's top bar, right-hand button column and bottom title area.
const POS = {
  top_left: { top: 210, left: 50, alignItems: "flex-start" },
  top_right: { top: 210, right: 50, alignItems: "flex-end" },
  bottom_left: { bottom: 460, left: 50, alignItems: "flex-start" },
  bottom_right: { bottom: 460, right: 190, alignItems: "flex-end" },
} as const;

export function Logo({ branding, src }: { branding: Branding; src?: string | null }) {
  if (!src && !branding.handle) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div style={{ position: "absolute", display: "flex", flexDirection: "column", gap: 8, opacity: branding.opacity, ...POS[branding.position] }}>
        {src ? <Img src={src} style={{ width: branding.size_px }} /> : null}
        {branding.handle ? (
          <div
            style={{
              fontFamily: "Montserrat",
              fontWeight: 800,
              fontSize: 34,
              color: "white",
              textShadow: "0 2px 6px rgba(0,0,0,0.8)",
            }}
          >
            {branding.handle}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
}
