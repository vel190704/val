// Pre-render QA (A3, D-039): what in the *edit* would look wrong in the Short. Pure: the boxes
// come from geometry.ts, which the overlay components position themselves from (E5); text sizes
// are estimates (no font measuring here), so the messages say "may".
import { resolveCaptionStyle } from "./captions/presets.ts";
import { captionBox, chatStackBox, dialogueBox, hookLabelBox, lineCount, logoBox, memeBox, textWidth, titleBox, type Box } from "./geometry.ts";
import { CANVAS, CAPTION_SAFE_WIDTH, UI_ZONES } from "./safeZones.ts";
import { buildEditList, isAltReplay, mapComposition, mapTime } from "./timeline.ts";
import { LABEL_H, povLabelSlots } from "./povLabels.ts";
import { calloutBox, introOutroBoxes } from "./introOutro.ts";
import { covers, hudZones, type SrcInfo } from "./hud.ts";
import { povCutProblems, povCutSegments, povOutputSpans } from "./pov.ts";
import type { Composition } from "./types.generated";

export type QaKind = "safe_zone" | "overlap" | "offscreen" | "caption_long" | "pov_gap" | "hud" | "pov_cut" | "pov_sync";
export interface QaWarning {
  kind: QaKind;
  /** output time (ms) where it first happens: the editor seeks there */
  atMs: number;
  message: string;
  /** what it's about: QA item ids (overlay ids, `cap:<segment id>`, "title", "logo", "pov") */
  ids?: string[];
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
  /** F4b: every other recording (preview payload `others` + its cleanup): POV cuts */
  others?: Record<string, OtherSrc> | null;
}
export interface OtherSrc extends SrcInfo { offsetMs: number; durationMs?: number | null; sync?: string | null }

interface Item { id: string; label: string; text: boolean; start: number; end: number; box: Box }

export { lineCount, textWidth } from "./geometry.ts"; // shared with the overlay components (E5)
const POV_GAP_MIN_MS = 100;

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
    return { id: `hook:${i}`, label: `"${short(p.label!, 16)}" label`, text: true, start: p.out_start_ms, end: p.out_end_ms,
      box: hookLabelBox(p.label!, replay) };
  });
}

/** A meme's width / height (unknown: square, video: 16:9). */
export function memeAspect(o: { asset_id?: string | null; path?: string | null }, inp: QaInput): number {
  const key = o.asset_id ?? o.path ?? "";
  return inp.aspect?.[key] ?? (inp.videoAssets?.has(key) ? 16 / 9 : 1);
}

/** Crosshair boxes on the canvas (the title slam keeps off them). */
export const crosshairs = (c: Composition, inp: { mainSrc?: SrcInfo | null; secondSrc?: SrcInfo | null; others?: Record<string, SrcInfo> | null }) => {
  // F4b: the POV on screen when the clip starts (the intro title is over it)
  const first = povCutSegments(cutsInput(c))[0]!.source_id;
  const src = first === c.clip.source_id ? inp.mainSrc : (inp.others?.[first] ?? null);
  return hudZones(c.layout, src, inp.secondSrc).filter((z) => z.name.endsWith("crosshair")).map((z) => z.box);
};
const cutsInput = (c: Composition) => ({ layoutType: c.layout.type, clipSourceId: c.clip.source_id, clipDurationMs: c.clip.out_ms - c.clip.in_ms, cuts: c.layout.pov_cuts ?? [] });

function items(c: Composition, inp: QaInput, durationMs: number, el?: ReturnType<typeof buildEditList>): Item[] {
  const out: Item[] = el ? hookLabels(el) : [];
  for (const b of introOutroBoxes(c, durationMs, crosshairs(c, inp))) out.push({ id: b.id, label: b.label, text: true, start: b.start, end: b.end, box: b.box });
  for (const o of c.overlays) if (o.type === "callout") out.push({ id: o.id, label: `callout “${o.text}”`, text: true, start: o.start_ms, end: o.end_ms, box: calloutBox(o.text, crosshairs(c, inp)) });
  // chat cards stack per position like a chat log: one item per (position, group of overlapping cards)
  const chats = c.overlays.filter((o) => o.type === "chat_card");
  for (const pos of ["top", "middle", "bottom"] as const) {
    const here = chats.filter((o) => o.position === pos).sort((a, b) => a.start_ms - b.start_ms);
    for (const o of here) {
      const live = here.filter((x) => x.start_ms <= o.start_ms && x.end_ms > o.start_ms);
      const end = Math.min(...live.map((x) => x.end_ms));
      out.push({ id: `chat:${pos}:${o.id}`, label: live.length > 1 ? `${live.length} chat cards (${pos})` : `chat card "${short(o.message)}"`,
        text: true, start: o.start_ms, end, box: chatStackBox(live, pos) });
    }
  }
  for (const o of c.overlays) {
    if (o.type === "player_dialogue") {
      out.push({ id: o.id, label: `dialogue "${short(o.text)}"`, text: true, start: o.start_ms, end: o.end_ms,
        box: dialogueBox(o.text, o.position) });
    } else if (o.type === "meme") {
      const asp = memeAspect(o, inp);
      out.push({ id: o.id, label: `meme ${short(o.asset_id ?? o.path?.split(/[\\/]/).pop() ?? o.id, 14)}`, text: false, start: o.start_ms, end: o.end_ms,
        box: memeBox(o, asp) });
    }
  }
  const end = Number.MAX_SAFE_INTEGER;
  if (c.title_bar.text) {
    out.push({ id: "title", label: "title bar", text: true, start: 0, end,
      box: titleBox(c.title_bar.text) });
  }
  const b = c.branding;
  if (b.logo_asset_id || b.logo_path || b.handle) {
    const hasLogo = !!(b.logo_asset_id || b.logo_path);
    out.push({ id: "logo", label: b.handle && !hasLogo ? "@handle" : "logo", text: !!b.handle, start: 0, end, box: logoBox(b, hasLogo)! });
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
      out.push({ id: `cap:${s.id}`, label: `caption "${short(s.text)}"`, text: true, start: s.start_ms, end: s.end_ms,
        box: captionBox(s.text, st) });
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
        out.push({ kind: "safe_zone", atMs: at(i), ids: [i.id], message: `${i.label} may be hidden under YouTube's ${z.name} (move it or make it smaller)` });
        break;
      }
    }
    const inside = area(inter(i.box, { x: 0, y: 0, w: CANVAS.w, h: CANVAS.h }));
    if (area(i.box) > 0 && inside < 0.75 * area(i.box)) {
      out.push({ kind: "offscreen", atMs: at(i), ids: [i.id], message: `${i.label} is partly off the screen` });
    }
    if (i.id.startsWith("cap:")) {
      const st = resolveCaptionStyle(c.captions.style_preset, c.captions.style_overrides);
      const seg = c.captions.segments.find((s) => `cap:${s.id}` === i.id)!;
      const n = lineCount(seg.text, st.fontPx, CAPTION_SAFE_WIDTH, st.fontFamily, st.uppercase);
      if (n > 2) out.push({ kind: "caption_long", atMs: i.start, ids: [i.id], message: `${i.label} may wrap onto ${n} lines (split it or use a smaller size)` });
    }
  }
  // HUD per POV piece (F4b): each recording's HUD lands where its own size + cleanup put it
  const segs = povCutSegments(cutsInput(comp));
  const cut = segs.length > 1 || segs[0]!.source_id !== comp.clip.source_id;
  const fps = comp.output.fps;
  const spans = cut ? povOutputSpans(el, segs, fps) : [{ source_id: comp.clip.source_id, start: 0, end: Number.MAX_SAFE_INTEGER }];
  const nameOf = (sid: string) => povName(comp, sid);
  const hudSeen = new Set<string>();
  for (const sp of spans) {
    const src = sp.source_id === comp.clip.source_id ? inp.mainSrc : inp.others?.[sp.source_id];
    if (cut && !src) continue; // unknown size: nothing to check
    const zones = hudZones(c.layout, src, cut ? null : inp.secondSrc);
    for (const i of its) {
      if (i.end <= sp.start || i.start >= sp.end) continue;
      for (const z of zones) {
        if (!covers(i.box, z.box)) continue;
        const key = `${i.id.startsWith("cap:") ? "captions" : i.id}|${z.name}`;
        if (hudSeen.has(key)) continue;
        hudSeen.add(key);
        const what = i.id.startsWith("cap:") ? "captions" : i.label;
        const where = cut ? ` on ${nameOf(sp.source_id)}` : "";
        out.push({ kind: "hud", atMs: Math.max(at(i), cut ? sp.start : 0), ids: [i.id], message: `${what} cover${what === "captions" ? "" : "s"} ${z.name}${where} (move ${what === "captions" ? "them" : "it"} so viewers can follow the play)` });
      }
    }
  }
  out.push(...povCutQa(comp, inp, el, segs, cut, nameOf));
  out.push(...altReplayQa(comp, inp, el, nameOf));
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
      out.push({ kind: "overlap", atMs: t0, ids: [A.id, B.id], message: `${kinds} overlap` });
    }
  }
  const sec = inp.second;
  if (c.layout.type === "dual_pov" && sec) {
    const lead = Math.max(0, -(c.clip.in_ms + sec.offsetMs));
    const tail = Math.max(0, c.clip.out_ms + sec.offsetMs - sec.durationMs);
    // under ~3 frames nobody sees it (files are rarely exactly the same length)
    if (lead >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: 0, ids: ["pov"], message: `the teammate's recording starts ${fmtMs(lead)} into the clip: their half is black until then` });
    if (tail >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: Math.max(0, el.duration_ms - tail), ids: ["pov"], message: `the teammate's recording ends ${fmtMs(tail)} before the clip: their half freezes on its last frame` });
  }
  return out.sort((x, y) => x.atMs - y.atMs);
}

/** F4b: the POV cuts themselves. Invalid cuts (the schema's rules), cuts a dual layout ignores,
 * pieces of a recording that isn't there or doesn't cover them (black / held frame), and
 * switches to a recording whose sync isn't verified. */
function povCutQa(comp: Composition, inp: QaInput, el: ReturnType<typeof buildEditList>, segs: ReturnType<typeof povCutSegments>,
  cut: boolean, nameOf: (sid: string) => string): QaWarning[] {
  const out: QaWarning[] = [];
  const cuts = comp.layout.pov_cuts ?? [];
  if (!cuts.length) return out;
  const dur = comp.clip.out_ms - comp.clip.in_ms;
  const atOut = (clipMs: number) => mapTime(el, clipMs);
  if (comp.layout.type === "dual_pov") {
    out.push({ kind: "pov_cut", atMs: 0, ids: ["pov"], message: `${cuts.length} POV cut${cuts.length > 1 ? "s are" : " is"} ignored: the dual layout shows both POVs (pick a single-POV layout to use them)` });
    return out;
  }
  for (const m of povCutProblems(cuts, comp.clip.source_id, comp.sources.map((x) => x.id), dur)) out.push({ kind: "pov_cut", atMs: 0, ids: ["pov"], message: m });
  if (!cut) return out;
  const warnedSync = new Set<string>();
  for (const sg of segs) {
    if (sg.source_id === comp.clip.source_id) continue;
    const t = atOut(sg.start_ms);
    const name = nameOf(sg.source_id);
    const o = inp.others?.[sg.source_id];
    if (!o) {
      out.push({ kind: "pov_cut", atMs: t, ids: ["pov"], message: `${name} has no video to show (${(sg.start_ms / 1000).toFixed(1)}–${(sg.end_ms / 1000).toFixed(1)} s): add or re-ingest its recording` });
      continue;
    }
    // file time = main time + offset; the clip starts at main time in_ms
    const lead = Math.max(0, -(comp.clip.in_ms + sg.start_ms + o.offsetMs));
    const len = sg.end_ms - sg.start_ms;
    if (lead >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: t, ids: ["pov"], message: `cut to ${name} at ${(sg.start_ms / 1000).toFixed(1)} s: its recording starts ${secs(Math.min(lead, len))} later, black until then` });
    if (o.durationMs != null) {
      const tail = Math.max(0, comp.clip.in_ms + sg.end_ms + o.offsetMs - o.durationMs);
      if (tail >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: atOut(Math.max(sg.start_ms, sg.end_ms - tail)), ids: ["pov"], message: `${name} ends ${secs(Math.min(tail, len))} before its piece does (${(sg.end_ms / 1000).toFixed(1)} s): it freezes on its last frame` });
    }
    if (o.sync && o.sync !== "sure" && !warnedSync.has(sg.source_id)) {
      warnedSync.add(sg.source_id);
      out.push({ kind: "pov_sync", atMs: t, ids: ["pov"], message: `${name}'s sync is not verified (${o.sync}): a cut to it can land off by a few frames (run Sync in the Layout step)` });
    }
  }
  return out;
}

/** G2: a replay from another POV: missing video, black / held frames inside it, unverified sync. */
function altReplayQa(comp: Composition, inp: QaInput, el: ReturnType<typeof buildEditList>, nameOf: (sid: string) => string): QaWarning[] {
  const out: QaWarning[] = [];
  for (const p of el.pieces) {
    if (!isAltReplay(p, comp.clip.source_id)) continue;
    const sid = p.source_id!, name = nameOf(sid), o = inp.others?.[sid];
    const at = p.out_start_ms, span = `${(p.src_start_ms / 1000).toFixed(1)}–${(p.src_end_ms / 1000).toFixed(1)} s`;
    if (!o) { out.push({ kind: "pov_cut", atMs: at, ids: ["replay"], message: `replay from ${name} (${span}): it has no video to show` }); continue; }
    const lead = Math.max(0, -(comp.clip.in_ms + p.src_start_ms + o.offsetMs));
    if (lead >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: at, ids: ["replay"], message: `replay from ${name}: its recording starts ${secs(Math.min(lead, p.src_end_ms - p.src_start_ms))} into the replay, black until then` });
    if (o.durationMs != null) {
      const tail = Math.max(0, comp.clip.in_ms + p.src_end_ms + o.offsetMs - o.durationMs);
      if (tail >= POV_GAP_MIN_MS) out.push({ kind: "pov_gap", atMs: at, ids: ["replay"], message: `replay from ${name}: its recording ends ${secs(tail)} early, it freezes on its last frame` });
    }
    if (o.sync && o.sync !== "sure") out.push({ kind: "pov_sync", atMs: at, ids: ["replay"], message: `replay from ${name}: sync not verified (${o.sync}), the other angle can be off by a few frames (run Sync in the Layout step)` });
  }
  return out;
}

/** "your POV" / "the teammate POV" / "teammate POV 2" (sources carry no names). */
export function povName(c: Composition, sid: string): string {
  if (sid === c.clip.source_id) return "your POV";
  const mates = c.sources.filter((x) => x.id !== c.clip.source_id);
  const i = mates.findIndex((x) => x.id === sid);
  return mates.length <= 1 ? "the teammate POV" : `teammate POV ${i + 1}`;
}
const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
