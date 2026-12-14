// Profanity filter (C). Mirrors backend/studio/profanity.py; profanity.cases.json pins both.
// Strong words only (YouTube's advertiser guidelines care about these, not "damn"/"hell"); the
// creator adds more (names, slurs, inside jokes) in extra_words.
import { pyRound, type EditList } from "./timeline.ts";
import type { Composition } from "./types.generated";

/** matched anywhere inside a word (motherfucker, bullshit) */
export const STEMS = ["fuck", "shit", "bitch", "cunt", "asshole", "bastard", "dickhead", "wanker", "bollocks", "motherf"];
/** whole words, with common endings (s, es, ed, ing, er, ers, y) */
export const WORDS = ["ass", "dick", "cock", "piss", "twat", "prick", "slut", "whore", "fck", "fk", "fuk", "sht", "wtf", "stfu", "bs"];
const ENDINGS = ["", "s", "es", "ed", "ing", "er", "ers", "y"];

const norm = (w: string) => w.toLowerCase().replace(/[^a-z]/g, "");
const squeeze = (w: string) => w.replace(/(.)\1{2,}/g, "$1"); // fuuuck -> fuck

export function isProfane(word: string, extra: string[] = []): boolean {
  const n = norm(word);
  if (!n) return false;
  for (const v of new Set([n, squeeze(n)])) {
    if (STEMS.some((s) => v.includes(s))) return true;
    for (const w of [...WORDS, ...extra.map(norm).filter(Boolean)]) {
      if (ENDINGS.some((e) => v === w + e)) return true;
    }
  }
  return false;
}

/** Keep the first letter, star the other letters: "fucking!" -> "f******!". */
export function maskWord(word: string): string {
  let seen = false;
  return word.replace(/[A-Za-z]/g, (ch) => {
    if (!seen) { seen = true; return ch; }
    return "*";
  });
}

export function maskText(text: string, extra: string[] = []): string {
  return text.replace(/[A-Za-z][A-Za-z'’]*/g, (w) => (isProfane(w, extra) ? maskWord(w) : w));
}

/** On-screen text with swear words masked (captions, dialogue, chat cards, title). */
export function maskComposition(c: Composition): Composition {
  const p = c.profanity;
  if (!p?.mask_text) return c;
  const ex = p.extra_words;
  const m = (t: string) => maskText(t, ex);
  return {
    ...c,
    title_bar: { ...c.title_bar, text: c.title_bar.text ? m(c.title_bar.text) : c.title_bar.text },
    ...(c.intro ? { intro: { ...c.intro, text: c.intro.text ? m(c.intro.text) : c.intro.text } } : {}),
    ...(c.outro ? { outro: { ...c.outro, text: m(c.outro.text) } } : {}),
    captions: {
      ...c.captions,
      segments: c.captions.segments.map((s) => ({ ...s, text: m(s.text), words: s.words.map((w) => ({ ...w, w: m(w.w) })) })),
    },
    overlays: c.overlays.map((o) =>
      o.type === "player_dialogue" ? { ...o, text: m(o.text) }
      : o.type === "chat_card" ? { ...o, message: m(o.message) }
      : o),
  };
}

const PAD_MS = 40;

/** Output-time ranges where swear words are spoken (mirrors profanity.py::bleep_ranges): every
 * time that clip range plays (teaser, replays). The preview mutes the voices there. */
export function bleepRanges(c: Composition, el: EditList): [number, number][] {
  const ex = c.profanity?.extra_words ?? [];
  const words = (t: string) => t.match(/[A-Za-z][A-Za-z'’]*/g) ?? [];
  const clip: [number, number][] = [];
  for (const seg of c.captions.segments) {
    for (const w of seg.words) if (words(w.w).some((t) => isProfane(t, ex))) clip.push([Math.max(0, w.s - PAD_MS), w.e + PAD_MS]);
  }
  const out: [number, number][] = [];
  for (const [a, b] of clip) {
    for (const p of el.pieces) {
      if (p.speed <= 0) continue;
      const lo = Math.max(a, p.src_start_ms), hi = Math.min(b, p.src_end_ms);
      if (hi > lo) out.push([p.out_start_ms + pyRound((lo - p.src_start_ms) / p.speed), p.out_start_ms + pyRound((hi - p.src_start_ms) / p.speed)]);
    }
  }
  out.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  const merged: [number, number][] = [];
  for (const r of out) {
    const last = merged[merged.length - 1];
    if (last && r[0] <= last[1]) last[1] = Math.max(last[1], r[1]);
    else merged.push([r[0], r[1]]);
  }
  return merged;
}

/** Tracks with people talking (mirrors profanity.py::voice_track_ids). */
export function voiceTrackIds(c: Composition): Set<string> {
  const ids = new Set(c.captions.transcript_track_ids);
  for (const t of c.audio.tracks) {
    if (t.kind === "speaker" || t.kind === "narration") ids.add(t.id);
    else if (!c.captions.transcript_track_ids.length && (t.label === "voice_chat" || t.label === "my_mic")) ids.add(t.id);
  }
  return ids;
}
