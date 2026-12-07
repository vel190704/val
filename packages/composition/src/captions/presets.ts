import type { Captions, StyleOverrides } from "../types.generated";

export interface CaptionStyle {
  fontFamily: string;
  fontWeight: number;
  fontPx: number;
  fill: string;
  outline: string;
  outlinePx: number;
  shadow: boolean;
  position: "lower_third" | "center" | "upper_third";
  yOffsetPx: number;
  animation: "none" | "pop" | "bounce" | "fade";
  highlight: string;
  uppercase: boolean;
  letterSpacing: number;
  lineHeight: number;
}

type Size = "S" | "M" | "L";
interface Preset extends Omit<CaptionStyle, "fontPx"> {
  sizes: Record<Size, number>;
  size: Size;
}

export const PRESETS: Record<Captions["style_preset"], Preset> = {
  // white, black outline, medium, centred lower third; emphasised words in gold
  gold_omen_clean: {
    fontFamily: '"Montserrat", system-ui, sans-serif',
    fontWeight: 800,
    sizes: { S: 58, M: 72, L: 88 },
    size: "M",
    fill: "#FFFFFF",
    outline: "#000000",
    outlinePx: 6,
    shadow: true,
    position: "lower_third",
    yOffsetPx: 0,
    animation: "none",
    highlight: "#FFD400",
    uppercase: false,
    letterSpacing: 0,
    lineHeight: 1.12,
  },
  // white, purple outline/accent, bold condensed, larger, pop animation
  purple_outline_bold: {
    fontFamily: '"Anton", "Impact", system-ui, sans-serif',
    fontWeight: 400,
    sizes: { S: 76, M: 94, L: 116 },
    size: "M",
    fill: "#FFFFFF",
    outline: "#5B21B6",
    outlinePx: 10,
    shadow: true,
    position: "lower_third",
    yOffsetPx: 0,
    animation: "pop",
    highlight: "#D8B4FE",
    uppercase: true,
    letterSpacing: 1,
    lineHeight: 1.05,
  },
};

export function resolveCaptionStyle(
  preset: Captions["style_preset"],
  o: StyleOverrides,
): CaptionStyle {
  const p = PRESETS[preset];
  const size = (o.size ?? p.size) as Size;
  return {
    fontFamily: p.fontFamily,
    fontWeight: p.fontWeight,
    fontPx: o.font_px ?? p.sizes[size],
    fill: o.fill ?? p.fill,
    outline: o.outline ?? p.outline,
    outlinePx: o.outline_px ?? p.outlinePx,
    shadow: o.shadow ?? p.shadow,
    position: o.position ?? p.position,
    yOffsetPx: o.y_offset_px ?? p.yOffsetPx,
    animation: o.animation ?? p.animation,
    highlight: o.highlight_color ?? p.highlight,
    uppercase: o.uppercase ?? p.uppercase,
    letterSpacing: p.letterSpacing,
    lineHeight: p.lineHeight,
  };
}
