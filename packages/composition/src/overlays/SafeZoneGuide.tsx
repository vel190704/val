import { AbsoluteFill } from "remotion";
import { CAPTION_SAFE, UI_ZONES } from "../safeZones";

/** Preview-only guide: where the Shorts UI covers the video, and the caption safe box. */
export function SafeZoneGuide() {
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {UI_ZONES.map((z) => (
        <div
          key={z.name}
          title={z.name}
          style={{
            position: "absolute",
            left: z.x,
            top: z.y,
            width: z.w,
            height: z.h,
            background: "rgba(255, 70, 85, 0.22)",
            outline: "2px dashed rgba(255, 70, 85, 0.8)",
          }}
        />
      ))}
      <div
        style={{
          position: "absolute",
          left: CAPTION_SAFE.left,
          top: CAPTION_SAFE.top,
          width: 1080 - CAPTION_SAFE.left - CAPTION_SAFE.right,
          height: CAPTION_SAFE.bottom - CAPTION_SAFE.top,
          outline: "3px dashed rgba(62, 207, 142, 0.9)",
        }}
      />
    </AbsoluteFill>
  );
}
