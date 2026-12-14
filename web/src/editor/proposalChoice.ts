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
}
export interface Proposal {
  moment_key: string; title: string; summary: { text: string; evidence_ids: string[] }[];
  evidence: { id: string; type: string; kind: string; main_ms: number; confidence: number; note?: string; raw?: string[] }[];
  in_ms: number; out_ms: number; mood: string | null; event_confidence: number | null; entertainment: number | null;
  uncertainty: string[]; story: StoryPlan; items: ProposalItem[];
  captions: { state: string; lines: string[]; note: string };
}
export interface ProposalsResponse { proposals: Proposal[]; notes: string[] }

const ORDER = ["clip", "hooks", "pov", "meme", "music", "align", "drop", "sfx", "level", "transition", "title"];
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

export function applyProposal(c: Composition, p: Proposal, picked: Set<string>, place?: Place): { comp: Composition; notes: string[] } {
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
