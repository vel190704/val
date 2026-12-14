import { isProfane, type Composition } from "@studio/composition";
import { useState } from "react";

type Update = (fn: (c: Composition) => Composition) => void;
const words = (t: string) => t.match(/[A-Za-z][A-Za-z'’]*/g) ?? [];

/** Swear-word filter: masks on-screen text and/or silences the words in the voice tracks. */
export function ProfanitySection({ comp, update }: { comp: Composition; update: Update }) {
  const p = comp.profanity;
  const [extra, setExtra] = useState(p.extra_words.join(", "));
  const set = (patch: Partial<Composition["profanity"]>) => update((c) => ((c.profanity = { ...c.profanity, ...patch }), c));
  const ex = p.extra_words;
  let timed = 0, untimed = 0;
  for (const s of comp.captions.segments) {
    if (s.words.length) timed += s.words.filter((w) => words(w.w).some((t) => isProfane(t, ex))).length;
    else untimed += words(s.text).filter((t) => isProfane(t, ex)).length;
  }
  const inCards = comp.overlays.filter((o) => (o.type === "chat_card" && words(o.message).some((t) => isProfane(t, ex)))
    || (o.type === "player_dialogue" && words(o.text).some((t) => isProfane(t, ex)))).length;
  return (
    <div className="hook-card">
      <p className="small"><b>Swear words</b> <span className="muted">
        found: {timed + untimed} in captions{inCards ? `, ${inCards} card${inCards > 1 ? "s" : ""}` : ""}
        {" "}(strong words only; YouTube limits ads on Shorts with strong swearing early on)
      </span></p>
      <label><input type="checkbox" checked={p.mask_text} onChange={(e) => set({ mask_text: e.target.checked })} /> mask them on screen (f***): captions, cards, title</label>
      <label>In the audio{" "}
        <select value={p.bleep} onChange={(e) => set({ bleep: e.target.value as typeof p.bleep })}>
          <option value="off">leave as spoken</option>
          <option value="mute">silence the word</option>
          <option value="tone">bleep (tone)</option>
        </select>
      </label>
      {p.bleep !== "off" && (
        <p className="muted small">
          Uses each word's time from the transcript, on the transcribed voice tracks (game sound and music keep playing).
          The preview silences; the tone is added in the render.
          {untimed > 0 && <span className="warn"> {untimed} word{untimed > 1 ? "s are" : " is"} in lines without word times (typed or edited by hand) and can't be bleeped: transcribe again or cut that part.</span>}
        </p>
      )}
      <label>Also catch <span className="muted small">(comma-separated: names, slurs, anything you don't want shown)</span>
        <input value={extra} onChange={(e) => setExtra(e.target.value)}
          onBlur={() => set({ extra_words: extra.split(",").map((w) => w.trim()).filter(Boolean).slice(0, 200) })} />
      </label>
    </div>
  );
}
