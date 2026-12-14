import { AbsoluteFill } from "remotion";
import { TITLE } from "../geometry";
import { CANVAS } from "../safeZones";
import type { TitleBar as TitleBarT } from "../types.generated";

export function TitleBar({ bar }: { bar: TitleBarT }) {
  if (!bar.text) return null;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div
        style={{
          position: "absolute",
          top: TITLE.y,
          left: (CANVAS.w - TITLE.maxW) / 2,
          right: (CANVAS.w - TITLE.maxW) / 2,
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
            fontSize: TITLE.font,
            lineHeight: TITLE.lineH,
            padding: `${TITLE.padY}px ${TITLE.padX}px`,
            boxSizing: "border-box",
            borderRadius: 18,
            borderBottom: `${TITLE.borderB}px solid #FF4655`,
            textAlign: "center",
            maxWidth: TITLE.maxW,
            overflowWrap: "break-word",
          }}
        >
          {bar.text}
        </div>
      </div>
    </AbsoluteFill>
  );
}
