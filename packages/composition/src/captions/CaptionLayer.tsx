import type React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { frameToMs, msToFrame } from "../props";
import { CAPTION_SAFE, CAPTION_SAFE_WIDTH } from "../safeZones";
import type { CaptionSegment, Captions } from "../types.generated";
import { resolveCaptionStyle, type CaptionStyle } from "./presets";
import { SpeakerTag, type Speaker } from "../overlays/SpeakerTag";

function activeSegment(segments: CaptionSegment[], tMs: number): CaptionSegment | undefined {
  // segments are sorted by start; last one that has started and not ended
  let found: CaptionSegment | undefined;
  for (const s of segments) {
    if (s.start_ms <= tMs && tMs < s.end_ms) found = s;
    if (s.start_ms > tMs) break;
  }
  return found;
}

function placement(style: CaptionStyle): React.CSSProperties {
  const base: React.CSSProperties = {
    position: "absolute",
    left: CAPTION_SAFE.left,
    width: CAPTION_SAFE_WIDTH,
    display: "flex",
    justifyContent: "center",
    textAlign: "center",
  };
  if (style.position === "upper_third")
    return { ...base, top: CAPTION_SAFE.top + style.yOffsetPx };
  if (style.position === "center")
    return { ...base, top: 960 + style.yOffsetPx, transform: "translateY(-50%)" };
  // lower third: bottom edge sits on the safe-area bottom
  return { ...base, bottom: 1920 - CAPTION_SAFE.bottom - style.yOffsetPx };
}

function Words({
  seg,
  style,
  stroke,
}: {
  seg: CaptionSegment;
  style: CaptionStyle;
  stroke: boolean;
}) {
  const words = seg.words.length
    ? seg.words.map((w) => ({ text: w.w, emph: w.emph }))
    : seg.text.split(/\s+/).map((t) => ({ text: t, emph: false }));
  // text is the creator-edited truth; if it no longer matches the timed words, show it as-is
  const tokens =
    words.map((w) => w.text).join(" ") === seg.text
      ? words
      : seg.text.split(/\s+/).map((t) => ({ text: t, emph: false }));
  return (
    <>
      {tokens.map((w, i) => (
        <span
          key={i}
          style={{
            color: stroke ? "transparent" : w.emph ? style.highlight : style.fill,
            WebkitTextStroke: stroke ? `${style.outlinePx * 2}px ${style.outline}` : undefined,
            display: "inline-block",
            whiteSpace: "pre",
          }}
        >
          {w.text}
          {i < tokens.length - 1 ? " " : ""}
        </span>
      ))}
    </>
  );
}

export function CaptionLayer({ captions, speaker }: { captions: Captions; speaker?: (playerId: string) => Speaker | null }) {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!captions.enabled) return null;
  const t = frameToMs(frame, fps);
  const seg = activeSegment(captions.segments, t);
  if (!seg) return null;
  const style = resolveCaptionStyle(captions.style_preset, captions.style_overrides);

  const local = frame - msToFrame(seg.start_ms, fps);
  const len = msToFrame(seg.end_ms, fps) - msToFrame(seg.start_ms, fps);
  let scale = 1;
  let opacity = 1;
  let ty = 0;
  if (style.animation === "pop") {
    scale = interpolate(spring({ frame: local, fps, config: { damping: 14, mass: 0.6 } }),
      [0, 1], [0.78, 1]);
  } else if (style.animation === "bounce") {
    ty = interpolate(spring({ frame: local, fps, config: { damping: 7, mass: 0.5 } }),
      [0, 1], [40, 0]);
  } else if (style.animation === "fade") {
    const f = Math.max(1, Math.round(fps * 0.12));
    opacity = interpolate(local, [0, f, Math.max(f + 1, len - f), len], [0, 1, 1, 0], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    });
  }

  const who = captions.speaker_labels && seg.speaker_player_id && speaker ? speaker(seg.speaker_player_id) : null;
  const textStyle: React.CSSProperties = {
    fontFamily: style.fontFamily,
    fontWeight: style.fontWeight,
    fontSize: style.fontPx,
    lineHeight: style.lineHeight,
    letterSpacing: style.letterSpacing,
    textTransform: style.uppercase ? "uppercase" : "none",
    maxWidth: CAPTION_SAFE_WIDTH,
    overflowWrap: "break-word",
  };
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div style={placement(style)}>
        {who ? <div style={{ display: "flex", justifyContent: "center", opacity }}><SpeakerTag s={who} /></div> : null}
        <div
          data-caption-id={seg.id}
          style={{
            position: "relative",
            transform: `translateY(${ty}px) scale(${scale})`,
            opacity,
            filter: style.shadow ? "drop-shadow(0 6px 10px rgba(0,0,0,0.55))" : undefined,
          }}
        >
          {/* outline layer behind, fill layer on top: a clean outside stroke */}
          {style.outlinePx > 0 && (
            <div style={{ ...textStyle, position: "absolute", inset: 0 }} aria-hidden>
              <Words seg={seg} style={style} stroke />
            </div>
          )}
          <div style={{ ...textStyle, position: "relative" }}>
            <Words seg={seg} style={style} stroke={false} />
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
}
