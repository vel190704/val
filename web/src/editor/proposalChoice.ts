// F7: a proposal's items applied together, in a safe order (pure; proposalChoice.test.ts):
// clip first (rebase), then hooks, layout, memes, audio, transition, title. Items timed on the
// proposal's clip need the clip item when the clip differs.
import type { Composition, Hooks, Meme } from "@studio/composition";
import { rebaseClip } from "@studio/composition/rebase";
import { applyAudio, type AudioSuggestion } from "./audioChoice.ts";
import { applyMemeSuggestion, type MemeSuggestion } from "./memeChoice.ts";
import { applyPovChoice, type PovRecommendation } from "./povChoice.ts";
import type { StoryPlan } from "./storyChoice.ts";

export interface ProposalItem {
  id: string; kind: string; title: string; reasons: string[]; data: Record<string, unknown>;
  evidence_ids: string[]; needs_clip: boolean; confidence: number | null; warnings: string[];
  /** ticked when the proposal opens (extra accents start unticked) */
  default_on?: boolean;
}
export interface Proposal {
  moment_key: string; title: string; summary: { text: string; evidence_ids: string[] }[];
  evidence: { id: string; type: string; kind: string; main_ms: number; confidence: number; note?: string; raw?: string[] }[];
  in_ms: number; out_ms: number; mood: string | null; event_confidence: number | null; entertainment: number | null;
  uncertainty: string[]; story: StoryPlan; items: ProposalItem[];
  captions: { state: string; lines: string[]; note: string };
}
export interface ProposalsResponse { proposals: Proposal[]; notes: string[] }

const ORDER = ["clip", "hooks", "pov", "meme", "callout", "zoom", "music", "align", "drop", "sfx", "level", "transition", "title"];
type Place = (c: Composition, m: Meme) => { x: number; y: number } | null;

export const clipDiffers = (p: Proposal, c: Composition) => p.in_ms !== c.clip.in_ms || p.out_ms !== c.clip.out_ms;

/** Why an item can't be taken with this selection (null = fine). */
export function blockedBy(p: Proposal, c: Composition, picked: Set<string>, it: ProposalItem): string | null {
  const clip = p.items.find((i) => i.kind === "clip");
  if (it.needs_clip && clip && clipDiffers(p, c) && !picked.has(clip.id)) return "timed for the proposal's clip: take the clip too";
  if (["drop", "align"].includes(it.kind)) {
    const music = p.items.find((i) => i.kind === "music");
    if (!c.audio.music && !(music && picked.has(music.id))) return "needs music";
  }
  return null;
}

/** `aim`: where the crosshair is on the canvas (0–1), for a punch-in "on the crosshair". */
export function applyProposal(c: Composition, p: Proposal, picked: Set<string>, place?: Place, aim?: { x: number; y: number } | null): { comp: Composition; notes: string[] } {
  const items = p.items.filter((i) => picked.has(i.id)).sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
  for (const it of items) {
    const why = blockedBy(p, c, picked, it);
    if (why) throw new Error(`${it.title}: ${why}`);
  }
  let out = structuredClone(c);
  const notes: string[] = [];
  for (const it of items) {
    const d = it.data;
    switch (it.kind) {
      case "clip": {
        const r = rebaseClip(out, d.in_ms as number, d.out_ms as number);
        out = r.composition;
        notes.push(`clip set (${r.notes.length} item${r.notes.length === 1 ? "" : "s"} moved or trimmed)`);
        break;
      }
      case "hooks":
        out.hooks = { ...(d.hooks as Hooks), flash_ms: out.hooks.flash_ms };
        notes.push("hooks replaced by the proposal's");
        break;
      case "pov": {
        const r = applyPovChoice(out, d.recommendation as PovRecommendation, true, (x, a, b) => rebaseClip(x, a, b));
        out = r.composition;
        notes.push(...r.notes);
        break;
      }
      case "meme":
        out = applyMemeSuggestion(out, d.suggestion as MemeSuggestion, true, place);
        break;
      case "music": case "align": case "drop": case "sfx": case "level":
        out = applyAudio(out, d.suggestion as AudioSuggestion, true);
        break;
      case "callout": case "zoom": {
        const o = { ...(d.overlay as Record<string, unknown>) };
        const ids = new Set(out.overlays.map((x) => x.id));
        let n = 1; while (ids.has(`ai_${it.kind}_${n}`)) n++;
        const clip = out.clip.out_ms - out.clip.in_ms;
        o.id = `ai_${it.kind}_${n}`;
        o.end_ms = Math.min(clip, o.end_ms as number);
        if (it.kind === "zoom") {
          delete o.center;
          o.center_x = aim?.x ?? 0.5;
          o.center_y = aim?.y ?? 0.5;
        }
        out.overlays.push(o as unknown as Composition["overlays"][number]);
        break;
      }
      case "transition":
        out.transition = { ...out.transition, style: d.style as Composition["transition"]["style"] };
        break;
      case "title":
        out.intro = { ...out.intro, style: d.style as Composition["intro"]["style"], text: d.text as string };
        break;
    }
  }
  return { comp: out, notes };
}
