// Where each overlay sits on the 1080x1920 canvas (E5). The overlay components position
// themselves from these constants and the pre-render QA (qa.ts) uses the box functions, so a
// component can't move without its QA box moving too. backend/tests/test_geometry.py renders
// overlays and compares the drawn pixels with these boxes. Text widths are estimates (average
// glyph widths, no font measuring); the boxes are close, not exact. Every box assumes
// box-sizing: border-box, which the components set explicitly (the web app's stylesheet does it
// globally; the headless render has no stylesheet).
import type { CaptionStyle } from "./captions/presets.ts";
import { CANVAS, CAPTION_SAFE, CAPTION_SAFE_WIDTH } from "./safeZones.ts";
import type { Branding, ChatCard } from "./types.generated";

export interface Box { x: number; y: number; w: number; h: number }

/** Rough rendered width of a line: average glyph width per font family, spaces narrower
 * (checked against rendered text by test_geometry.py). */
export function textWidth(text: string, px: number, family = "Montserrat", upper = false): number {
  const em = family.includes("Anton") ? 0.46 : upper ? 0.72 : 0.6;
  const spaces = text.split(" ").length - 1;
  return ((text.length - spaces) * em + spaces * SPACE_EM) * px;
}
const SPACE_EM = 0.28;

export function lineCount(text: string, px: number, maxW: number, family?: string, upper?: boolean): number {
  // greedy word wrap
  let lines = 1;
  let w = 0;
  const space = textWidth(" ", px, family, upper);
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const ww = textWidth(word, px, family, upper);
    if (w > 0 && w + space + ww > maxW) {
      lines += 1;
      w = ww;
    } else w += (w > 0 ? space : 0) + ww;
    while (w > maxW) { // a word longer than the line breaks (overflow-wrap: break-word)
      lines += 1;
      w -= maxW;
    }
  }
  return lines;
}

/** Chat cards and dialogue cards: top of their stack per position. */
export const CARD_TOP = { top: 330, middle: 820, bottom: 1240 } as const;

/** ChatLayer: cards stack from (60, CARD_TOP), oldest on top. */
export const CHAT = {
  x: 60, maxW: 900, stackGap: 12, borderL: 7, padL: 10, padR: 18, padY: 10, portrait: 64, gap: 14,
  font: 36, tagFont: 26, tagGap: 10, lineH: 1.2,
} as const;
const CHAT_CHROME = CHAT.borderL + CHAT.padL + CHAT.portrait + CHAT.gap + CHAT.padR;

export function chatStackBox(cards: Pick<ChatCard, "sender_username" | "message" | "channel">[], pos: ChatCard["position"]): Box {
  let h = -CHAT.stackGap, w = 0;
  for (const x of cards) {
    const text = `${x.sender_username}: ${x.message}`;
    const tw = textWidth(`(${x.channel}) `, CHAT.tagFont) + CHAT.tagGap + textWidth(text, CHAT.font);
    const textH = lineCount(text, CHAT.font, CHAT.maxW - CHAT_CHROME) * CHAT.font * CHAT.lineH;
    h += Math.max(textH, CHAT.portrait) + 2 * CHAT.padY + CHAT.stackGap;
    w = Math.max(w, Math.min(CHAT.maxW, CHAT_CHROME + tw));
  }
  return { x: CHAT.x, y: CARD_TOP[pos], w, h };
}

/** DialogueLayer: portrait + a speech bubble (name line + text). */
export const DIALOGUE = {
  x: 60, w: 840, gap: 18, portrait: 110, bubbleMaxW: 700, borderL: 8, padX: 22, padY: 14,
  nameFont: 30, nameLineH: 1.2, font: 44, lineH: 1.15,
} as const;

export function dialogueBox(text: string, position: ChatCard["position"]): Box {
  const inner = DIALOGUE.bubbleMaxW - DIALOGUE.borderL - 2 * DIALOGUE.padX;
  const h = DIALOGUE.nameFont * DIALOGUE.nameLineH + lineCount(text, DIALOGUE.font, inner) * DIALOGUE.font * DIALOGUE.lineH
    + 2 * DIALOGUE.padY;
  const w = DIALOGUE.portrait + DIALOGUE.gap + Math.min(inner, textWidth(text, DIALOGUE.font)) + DIALOGUE.borderL + 2 * DIALOGUE.padX;
  return { x: DIALOGUE.x, y: CARD_TOP[position], w: Math.min(DIALOGUE.w, w), h: Math.max(h, DIALOGUE.portrait) };
}

/** TitleBar: centred between the caption-safe side margins, 230 px from the top. */
export const TITLE = { y: 230, font: 54, lineH: 1.15, padX: 30, padY: 18, borderB: 6, maxW: 960 } as const;

export function titleBox(text: string): Box {
  const inner = TITLE.maxW - 2 * TITLE.padX;
  const lines = lineCount(text, TITLE.font, inner);
  const w = (lines > 1 ? inner : Math.min(inner, textWidth(text, TITLE.font))) + 2 * TITLE.padX;
  return { x: CANVAS.w / 2 - w / 2, y: TITLE.y, w, h: lines * TITLE.font * TITLE.lineH + 2 * TITLE.padY + TITLE.borderB };
}

/** Logo + @handle: kept clear of YouTube's top bar, button column and title area. */
export const LOGO = { top: 210, bottom: 460, side: 50, rightBottom: 190, gap: 8, handleFont: 34, handleLineH: 1.2 } as const;

export function logoAnchor(p: Branding["position"]): { top?: number; bottom?: number; left?: number; right?: number } {
  return p === "top_left" ? { top: LOGO.top, left: LOGO.side }
    : p === "top_right" ? { top: LOGO.top, right: LOGO.side }
    : p === "bottom_left" ? { bottom: LOGO.bottom, left: LOGO.side }
    : { bottom: LOGO.bottom, right: LOGO.rightBottom };
}

/** `logoAspect` = width / height of the logo image (unknown: square). */
export function logoBox(b: Pick<Branding, "position" | "size_px" | "handle">, hasLogo: boolean, logoAspect = 1): Box | null {
  if (!hasLogo && !b.handle) return null;
  const logoW = hasLogo ? b.size_px : 0, logoH = hasLogo ? b.size_px / logoAspect : 0;
  const handleW = b.handle ? textWidth(b.handle, LOGO.handleFont) : 0;
  const w = Math.max(logoW, handleW);
  const h = logoH + (b.handle ? LOGO.handleFont * LOGO.handleLineH + (hasLogo ? LOGO.gap : 0) : 0);
  const p = logoAnchor(b.position);
  const x = p.left != null ? p.left : CANVAS.w - p.right! - w;
  const y = p.top != null ? p.top : CANVAS.h - p.bottom! - h;
  return { x, y, w, h };
}

/** A meme: (x, y) is its centre as fractions of the canvas; width = scale x canvas width. */
export function memeBox(m: { x: number; y: number; scale: number }, aspect: number): Box {
  const w = CANVAS.w * m.scale, h = w / aspect;
  return { x: m.x * CANVAS.w - w / 2, y: m.y * CANVAS.h - h / 2, w, h };
}

/** CaptionLayer: the caption block's vertical anchor (CSS), and its box. */
export function captionAnchor(st: Pick<CaptionStyle, "position" | "yOffsetPx">): { top: number; centred: boolean } | { bottom: number } {
  if (st.position === "upper_third") return { top: CAPTION_SAFE.top + st.yOffsetPx, centred: false };
  if (st.position === "center") return { top: CANVAS.h / 2 + st.yOffsetPx, centred: true };
  return { bottom: CANVAS.h - CAPTION_SAFE.bottom - st.yOffsetPx }; // bottom edge on the safe-area bottom
}

export function captionBox(text: string, st: CaptionStyle): Box {
  const lines = lineCount(text, st.fontPx, CAPTION_SAFE_WIDTH, st.fontFamily, st.uppercase);
  const h = lines * st.fontPx * st.lineHeight;
  const w = Math.min(CAPTION_SAFE_WIDTH, textWidth(text, st.fontPx, st.fontFamily, st.uppercase));
  const a = captionAnchor(st);
  const y = "bottom" in a ? CANVAS.h - a.bottom - h : a.centred ? a.top - h / 2 : a.top;
  return { x: CAPTION_SAFE.left + (CAPTION_SAFE_WIDTH - w) / 2, y, w, h };
}

/** HookOverlay labels: "wait for it…" (teasers / freezes) centred at y 770, "▶ REPLAY" from y 300. */
export const HOOK_LABEL = {
  centerY: 770, replayTop: 300, font: 84, replayFont: 64, padX: 34, padY: 14, replayPadX: 28,
  replayPadY: 10, border: 4, letterSpacing: 2, lineH: 1.2,
} as const;

export function hookLabelBox(label: string, replay: boolean): Box {
  const font = replay ? HOOK_LABEL.replayFont : HOOK_LABEL.font;
  const text = (replay ? "▶ " : "") + label.toUpperCase();
  const padX = replay ? HOOK_LABEL.replayPadX : HOOK_LABEL.padX + HOOK_LABEL.border;
  const padY = replay ? HOOK_LABEL.replayPadY : HOOK_LABEL.padY + HOOK_LABEL.border;
  const w = Math.min(1000, textWidth(text, font, "Anton") + text.length * HOOK_LABEL.letterSpacing + 2 * padX);
  const h = font * HOOK_LABEL.lineH + 2 * padY;
  return { x: CANVAS.w / 2 - w / 2, y: replay ? HOOK_LABEL.replayTop : HOOK_LABEL.centerY - h / 2, w, h };
}
