// G1: a story plan applied to the composition (pure; storyChoice.test.ts). Parts can be taken
// one by one; the hooks are timed for the plan's clip, so without the clip they only apply when
// the clip is already that one.
import type { Composition, Hooks } from "@studio/composition";
import { rebaseClip, type RebaseNote } from "@studio/composition/rebase";

export interface StorySection { section: string; start_ms: number; end_ms: number; basis: string; reason: string; evidence_ids: string[] }
export interface StoryDecision { what: string; decision: string; reason: string; basis: string; evidence_ids: string[] }
export interface StoryPlan {
  moment_key: string; title: string; in_ms: number; out_ms: number; payoff_ms: number | null; mood: string | null;
  sections: StorySection[]; hooks: Hooks; decisions: StoryDecision[]; missing: string[];
  duration_ms: number; target_s: [number, number]; score: number;
}
export interface StoryResponse { plans: StoryPlan[]; notes: string[]; has_hooks: boolean }

export type StoryPart = "clip" | "cold_open" | "freeze" | "replay" | "speed" | "loop";
export const PART_LABEL: Record<StoryPart, string> = {
  clip: "clip", cold_open: "teaser", freeze: "freeze", replay: "replay", speed: "speed changes", loop: "loop ending",
};

/** The parts this plan has (something to apply). */
export function partsOf(p: StoryPlan, c: Composition): StoryPart[] {
  const out: StoryPart[] = [];
  if (p.in_ms !== c.clip.in_ms || p.out_ms !== c.clip.out_ms) out.push("clip");
  if (p.hooks.cold_open) out.push("cold_open");
  if (p.hooks.freeze_frames.length) out.push("freeze");
  if (p.hooks.replays.length) out.push("replay");
  if (p.hooks.speed_ramps.length) out.push("speed");
  if (p.hooks.loop_ending.enabled !== c.hooks.loop_ending.enabled) out.push("loop");
  return out;
}

export const hooksNeedClip = (p: StoryPlan, c: Composition, parts: Set<StoryPart>) =>
  !parts.has("clip") && (p.in_ms !== c.clip.in_ms || p.out_ms !== c.clip.out_ms) && [...parts].some((x) => x !== "clip");

/** Applied parts replace that kind of hook (story ids); the rest of the creator's hooks stay. */
export function applyStory(c: Composition, p: StoryPlan, parts: Set<StoryPart>): { comp: Composition; notes: RebaseNote[] } {
  if (hooksNeedClip(p, c, parts)) throw new Error("these hooks are timed for the suggested clip: take the clip too");
  let comp = structuredClone(c);
  let notes: RebaseNote[] = [];
  if (parts.has("clip") && (p.in_ms !== c.clip.in_ms || p.out_ms !== c.clip.out_ms)) {
    const r = rebaseClip(comp, p.in_ms, p.out_ms);
    comp = r.composition;
    notes = r.notes;
  }
  const h = comp.hooks;
  if (parts.has("cold_open")) h.cold_open = p.hooks.cold_open;
  if (parts.has("freeze")) h.freeze_frames = p.hooks.freeze_frames;
  if (parts.has("replay")) h.replays = p.hooks.replays;
  if (parts.has("speed")) h.speed_ramps = p.hooks.speed_ramps;
  if (parts.has("loop")) h.loop_ending = { ...h.loop_ending, enabled: p.hooks.loop_ending.enabled };
  return { comp, notes };
}
