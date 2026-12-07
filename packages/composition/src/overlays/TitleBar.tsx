import { AbsoluteFill } from "remotion";
import { CAPTION_SAFE } from "../safeZones";
import type { TitleBar as TitleBarT } from "../types.generated";

export function TitleBar({ bar }: { bar: TitleBarT }) {
  if (!bar.text) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div
        style={{
          position: "absolute",
          top: 230,
          left: CAPTION_SAFE.left,
          right: CAPTION_SAFE.left,
          display: "flex",
          justifyContent: "center",
        }}
      >
        <div
          style={{
            background: "rgba(10, 10, 14, 0.82)",
            color: "#fff",
            fontFamily: '"Montserrat", system-ui, sans-serif',
            fontWeight: 900,
            fontSize: 54,
            lineHeight: 1.15,
            padding: "18px 30px",
            borderRadius: 18,
            borderBottom: "6px solid #FF4655",
            textAlign: "center",
            maxWidth: 960,
          }}
        >
          {bar.text}
        </div>
      </div>
    </AbsoluteFill>
  );
}
