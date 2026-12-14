// Pre-render QA (A3, D-039): what in the *edit* would look wrong in the Short. Pure: the boxes
// mirror the overlay components' fixed geometry (top offsets, widths, font sizes); text sizes are
// estimates (no font measuring here), so the messages say "may".
import { resolveCaptionStyle } from "./captions/presets.ts";
import { CANVAS, CAPTION_SAFE, CAPTION_SAFE_WIDTH, UI_ZONES } from "./safeZones.ts";
import { buildEditList, mapComposition } from "./timeline.ts";
import { LABEL_H, povLabelSlots } from "./povLabels.ts";
import { introOutroBoxes } from "./introOutro.ts";
import { covers, hudZones, type SrcInfo } from "./hud.ts";
import type { Composition } from "./types.generated";

export type QaKind = "safe_zone" | "overlap" | "offscreen" | "caption_long" | "pov_gap" | "hud";
export interface QaWarning {
  kind: QaKind;
  /** output time (ms) where it first happens: the editor seeks there */
  atMs: number;
  message: string;
}
export interface QaInput {
  /** dual POV: the teammate recording's length + offset (preview payload) */
  second?: { durationMs: number; offsetMs: number } | null;
  /** meme asset_id/path -> width / height (unknown: square, video: 16:9) */
  aspect?: Record<string, number>;
  videoAssets?: Set<string>;
  /** dual POV: the teammate POV's cleaned size (PiP label position) */
  secondDims?: { w: number; h: number } | null;
  /** original recording sizes + cleanup: where the VALORANT HUD lands (C) */
  mainSrc?: SrcInfo | null;
  secondSrc?: SrcInfo | null;
}

interface Box { x: number; y: number; w: number; h: number }
interface Item { id: string; label: string; text: boolean; start: number; end: number; box: Box }

const CARD_TOP = { top: 330, middle: 820, bottom: 1240 } as const; // ChatLayer / DialogueLayer
const POV_GAP_MIN_MS = 100;

/** Rough rendered width of a line: average glyph width per font family. */
export function textWidth(text: string, px: number, family = "Montserrat", upper = false): number {
  const em = family.includes("Anton") ? 0.46 : upper ? 0.72 : 0.6;
  return text.length * px * em;
}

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

const area = (b: Box) => Math.max(0, b.w) * Math.max(0, b.h);
function inter(a: Box, b: Box): Box {
  const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
  return { x, y, w: Math.min(a.x + a.w, b.x + b.w) - x, h: Math.min(a.y + a.h, b.y + b.h) - y };
}

export const fmtMs = (ms: number) => {
  const s = Math.max(0, ms) / 1000;
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
};

const short = (s: string, n = 24) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** HookOverlay's labels ("wait for it…" on teasers/freezes, "▶ REPLAY"), in output time. */
function hookLabels(el: ReturnType<typeof buildEditList>): Item[] {
  return el.pieces.filter((p) => p.label && p.kind !== "main").map((p, i) => {
    const replay = p.kind === "replay";
    const font = replay ? 64 : 84;
    const w = Math.min(1000, textWidth(p.label!.toUpperCase(), font, "Anton") + (replay ? 56 + 50 : 68 + 8));
    const h = font * 1.2 + (replay ? 20 : 36);
    return { id: `hook:${i}`, label: `"${short(p.label!, 16)}" label`, text: true, start: p.out_start_ms, end: p.out_end_ms,
      // centred flex + marginTop −380 moves the label up by 190 (half the margin)
      box: { x: 540 - w / 2, y: replay ? 300 : 960 - 190 - h / 2, w, h } };
  });
}

/** Crosshair boxes on the canvas (the title slam keeps off them). */
export const crosshairs = (c: Composition, inp: { mainSrc?: SrcInfo | null; secondSrc?: SrcInfo | null }) =>
  hudZones(c.layout, inp.mainSrc, inp.secondSrc).filter((z) => z.name.endsWith("crosshair")).map((z) => z.box);

function items(c: Composition, inp: QaInput, durationMs: number, el?: ReturnType<typeof buildEditList>): Item[] {
  const out: Item[] = el ? hookLabels(el) : [];
  for (const b of introOutroBoxes(c, durationMs, crosshairs(c, inp))) out.push({ id: b.id, label: b.label, text: true, start: b.start, end: b.end, box: b.box });
  // chat cards stack per position like a chat log: one item per (position, group of overlapping cards)
  const chats = c.overlays.filter((o) => o.type === "chat_card");
  for (const pos of ["top", "middle", "bottom"] as const) {
    const here = chats.filter((o) => o.position === pos).sort((a, b) => a.start_ms - b.start_ms);
    for (const o of here) {
      const live = here.filter((x) => x.start_ms <= o.start_ms && x.end_ms > o.start_ms);
      const end = Math.min(...live.map((x) => x.end_ms));
      // a card: border 7 + padding 10/18 + portrait 64 + gap 14 around the text; max 900 wide
      const chrome = 7 + 10 + 64 + 14 + 18;
      let h = -12, w = 0;
      for (const x of live) {
        const text = `${x.sender_username}: ${x.message}`;
        const tw = textWidth(`(${x.channel}) `, 26) + textWidth(text, 36);
        h += lineCount(text, 36, 900 - chrome) * 36 * 1.2 + 20 + 12;
        w = Math.max(w, Math.min(900, chrome + tw));
      }
      out.push({ id: `chat:${pos}:${o.id}`, label: live.length > 1 ? `${live.length} chat cards (${pos})` : `chat card "${short(o.message)}"`,
        text: true, start: o.start_ms, end, box: { x: 60, y: CARD_TOP[pos], w, h: Math.max(h, 84) } });
    }
  }
  for (const o of c.overlays) {
    if (o.type === "player_dialogue") {
      const h = 30 * 1.2 + lineCount(o.text, 44, 700 - 44 - 8) * 44 * 1.15 + 28;
      out.push({ id: o.id, label: `dialogue "${short(o.text)}"`, text: true, start: o.start_ms, end: o.end_ms,
        box: { x: 60, y: CARD_TOP[o.position], w: 840, h: Math.max(h, 110) } });
    } else if (o.type === "meme") {
      const key = o.asset_id ?? o.path ?? "";
      const asp = inp.aspect?.[key] ?? (inp.videoAssets?.has(key) ? 16 / 9 : 1);
      const w = CANVAS.w * o.scale, h = w / asp;
      out.push({ id: o.id, label: `meme ${short(o.asset_id ?? o.path?.split(/[\\/]/).pop() ?? o.id, 14)}`, text: false, start: o.start_ms, end: o.end_ms,
        box: { x: o.x * CANVAS.w - w / 2, y: o.y * CANVAS.h - h / 2, w, h } });
    }
  }
  const end = Number.MAX_SAFE_INTEGER;
  if (c.title_bar.text) {
    const tw = Math.min(960 - 60, textWidth(c.title_bar.text, 54, "Montserrat"));
    const lines = lineCount(c.title_bar.text, 54, 960 - 60);
    const w = (lines > 1 ? 960 - 60 : tw) + 60;
    out.push({ id: "title", label: "title bar", text: true, start: 0, end,
      box: { x: CANVAS.w / 2 - w / 2, y: 230, w, h: lines * 54 * 1.15 + 36 + 6 } });
  }
  const b = c.branding;
  if (b.logo_asset_id || b.logo_path || b.handle) {
    const logoH = b.logo_asset_id || b.logo_path ? b.size_px : 0; // logo assumed square
    const handleW = b.handle ? textWidth(b.handle, 34) : 0;
    const w = Math.max(logoH ? b.size_px : 0, handleW), h = logoH + (b.handle ? 34 * 1.2 + (logoH ? 8 : 0) : 0);
    const x = b.position.endsWith("left") ? 50 : CANVAS.w - (b.position === "top_right" ? 50 : 190) - w;
    const y = b.position.startsWith("top") ? 210 : CANVAS.h - 460 - h;
    out.push({ id: "logo", label: b.handle && !logoH ? "@handle" : "logo", text: !!b.handle, start: 0, end, box: { x, y, w, h } });
  }
  if (c.layout.type === "dual_pov") {
    const lb = c.layout.dual.labels;
    for (const sl of povLabelSlots(c.layout.dual, inp.secondDims ?? null)) {
      const pid = sl.which === "main" ? lb.main_player_id : lb.second_player_id;
      const name = (sl.which === "main" ? lb.main_text : lb.second_text)
        || c.roster.players.find((p) => p.player_id === pid)?.username;
      if (!name) continue;
      const w = (pid ? LABEL_H - 12 + 12 : 0) + 28 + textWidth(name, 30);
      out.push({ id: `label:${sl.which}`, label: `POV tag "${short(name, 16)}"`, text: true, start: 0, end,
        box: { x: sl.x, y: sl.y, w, h: LABEL_H } });
    }
  }
  if (c.captions.enabled) {
    const st = resolveCaptionStyle(c.captions.style_preset, c.captions.style_overrides);
    for (const s of c.captions.segments) {
      const lines = lineCount(s.text, st.fontPx, CAPTION_SAFE_WIDTH, st.fontFamily, st.uppercase);
      const h = lines * st.fontPx * st.lineHeight;
      const y = st.position === "upper_third" ? CAPTION_SAFE.top + st.yOffsetPx
        : st.position === "center" ? 960 + st.yOffsetPx - h / 2
        : CAPTION_SAFE.bottom + st.yOffsetPx - h; // CaptionLayer: bottom = 1920 - safe.bottom - offset
      const w = Math.min(CAPTION_SAFE_WIDTH, textWidth(s.text, st.fontPx, st.fontFamily, st.uppercase));
      out.push({ id: `cap:${s.id}`, label: `caption "${short(s.text)}"`, text: true, start: s.start_ms, end: s.end_ms,
        box: { x: CAPTION_SAFE.left + (CAPTION_SAFE_WIDTH - w) / 2, y, w, h } });
    }
  }
  return out;
}

/** Boxes of everything else on screen while overlay `id` is (canvas px): "move to a free spot"
 * avoids them. */
export function boxesDuring(comp: Composition, id: string, inp: QaInput = {}): Box[] {
  const el = buildEditList(comp.hooks, comp.clip.out_ms - comp.clip.in_ms);
  const its = items(mapComposition(comp, el), inp, el.duration_ms, el);
  const me = its.find((i) => i.id === id);
  if (!me) return [];
  return its.filter((i) => i.id !== id && i.start < me.end && i.end > me.start).map((i) => i.box);
}

/** Warnings about the edit, in output time. Each problem is reported once (where it starts). */
export function compositionQa(comp: Composition, inp: QaInput = {}): QaWarning[] {
  const el = buildEditList(comp.hooks, comp.clip.out_ms - comp.clip.in_ms);
  const c = mapComposition(comp, el);
  const out: QaWarning[] = [];
  const its = items(c, inp, el.duration_ms, el);
  const at = (i: Item) => (i.start === 0 && i.end === Number.MAX_SAFE_INTEGER ? 0 : i.start);

  for (const i of its) {
    for (const z of UI_ZONES) {
      const o = inter(i.box, z);
      if (o.w >= 20 && o.h >= 20 && (i.text || area(o) > 0.3 * area(i.box))) {
        out.push({ kind: "safe_zone", atMs: at(i), message: `${i.label} may be hidden under YouTube's ${z.name} (move it or make it smaller)` });
        break;
      }
    }
    const inside = area(inter(i.box, { x: 0, y: 0, w: CANVAS.w, h: CANVAS.h }));
    if (area(i.box) > 0 && inside < 0.75 * area(i.box)) {
      out.push({ kind: "offscreen", atMs: at(i), message: `${i.label} is partly off the screen` });
    }
    if (i.id.startsWith("cap:")) {
      const st = resolveCaptionStyle(c.captions.style_preset, c.captions.style_overrides);
      const seg = c.captions.segments.find((s) => `cap:${s.id}` === i.id)!;
      const n = lineCount(seg.text, st.fontPx, CAPTION_SAFE_WIDTH, st.fontFamily, st.uppercase);
      if (n > 2) out.push({ kind: "caption_long", atMs: i.start, message: `${i.label} may wrap onto ${n} lines (split it or use a smaller size)` });
    }
  }
  const zones = hudZones(c.layout, inp.mainSrc, inp.secondSrc);
  const hudSeen = new Set<string>();
  for (const i of its) {
    for (const z of zones) {
      if (!covers(i.box, z.box)) continue;
      const key = `${i.id.startsWith("cap:") ? "captions" : i.id}|${z.name}`;
      if (hudSeen.has(key)) continue;
      hudSeen.add(key);
      const what = i.id.startsWith("cap:") ? "captions" : i.label;
      out.push({ kind: "hud", atMs: at(i), message: `${what} cover${what === "captions" ? "" : "s"} ${z.name} (move ${what === "captions" ? "them" : "it"} so viewers can follow the play)` });
    }
  }
  const seen = new Set<string>();
  for (let a = 0; a < its.length; a++) {
    for (let b = a + 1; b < its.length; b++) {
      const A = its[a]!, B = its[b]!;
      const t0 = Math.max(A.start, B.start), t1 = Math.min(A.end, B.end);
      if (t1 - t0 < 200) continue; // a brief touch while one fades in/out
      if (A.id.startsWith("cap:") && B.id.startsWith("cap:")) continue; // captions replace each other
      const o = area(inter(A.box, B.box));
      if (o <= 0.15 * Math.min(area(A.box), area(B.box))) continue;
      const kinds = [A, B].map((x) => x.id.split(":")[0] === "cap" ? "captions" : x.label).sort().join(" + ");
      // one warning per kind pair (all captions count as one), at the first time it happens
      const key = [A, B].map((x) => (x.id.startsWith("cap:") ? "captions" : x.id)).sort().join("|");
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ kind: "overlap", atMs: t0, message: `${kinds} overlap` });
    }
  }
  const sec = inp.second;
  if (c.layout.type === "dual_pov" && sec) {
    const lead = Math.max(0, -(c.clip.in_ms + sec.offsetMs));
    const tail = Math.max(0, c.clip.out_ms + sec.offsetMs - sec.durationMs);
    // under ~3 frames nobody sees it (files are rarely exactly the same length)
    if (lead >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: 0, message: `the teammate's recording starts ${fmtMs(lead)} into the clip: their half is black until then` });
    if (tail >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: Math.max(0, el.duration_ms - tail), message: `the teammate's recording ends ${fmtMs(tail)} before the clip: their half is black at the end` });
  }
  return out.sort((x, y) => x.atMs - y.atMs);
}
