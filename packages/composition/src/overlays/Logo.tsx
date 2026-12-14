import { AbsoluteFill, Img } from "remotion";
import { LOGO, logoAnchor } from "../geometry";
import type { Branding } from "../types.generated";


export function Logo({ branding, src }: { branding: Branding; src?: string | null }) {
  if (!src && !branding.handle) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div style={{ position: "absolute", display: "flex", flexDirection: "column", gap: LOGO.gap, opacity: branding.opacity, ...logoAnchor(branding.position),
        alignItems: branding.position.endsWith("left") ? "flex-start" : "flex-end" }}>
        {src ? <Img src={src} style={{ width: branding.size_px, display: "block" }} /> : null}
        {branding.handle ? (
          <div
            style={{
              fontFamily: "Montserrat",
              fontWeight: 800,
              fontSize: LOGO.handleFont,
              lineHeight: LOGO.handleLineH,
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
