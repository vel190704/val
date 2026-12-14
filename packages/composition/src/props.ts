import { buildEditList } from "./timeline";
import type { Composition } from "./types.generated";

/** One audio stream for the in-browser preview (the final render uses the FFmpeg mix). */
export interface PreviewAudio {
  id: string;
  src: string;
  /** linear gain (0..4) */
  volume: number;
  /** ms into the file where playback starts (source tracks: clip.in_ms) */
  seekMs: number;
  /** clip-timeline position (asset tracks); mapped to output time by the composition */
  startMs: number;
  /** a stream of the clip's source: follows the edit list (teaser, replays, speed ramps) */
  source: boolean;
  loop?: boolean;
  /** startMs is already output time (transition whooshes) */
  outputTime?: boolean;
  /** play at most this long (output ms), as the render's mix does (sfx, whooshes) */
  lengthMs?: number | null;
  /** clip-timeline end (sfx overlays, meme video audio): the composition turns it into lengthMs */
  endMs?: number | null;
}

/** A file an overlay references (meme image/GIF/video), keyed by asset_id or path. */
export interface AssetSrc {
  src: string;
  video: boolean;
}

/** Another recording lined up with the clip; offsetMs = its time - main time. */
export interface OtherMedia { proxySrc: string; sourceWidth: number; sourceHeight: number; offsetMs: number; durationMs?: number | null; /** F4b: sync certainty (main | sure | unsure | manual | never), for QA */ sync?: string | null }

export interface PreviewMedia {
  /** proxy video of the clip's source (source timeline) */
  proxySrc: string;
  /** original source dimensions: layout math must use these, not the proxy's */
  sourceWidth: number;
  sourceHeight: number;
  audio: PreviewAudio[];
  /** dual_pov: the teammate POV's proxy; offsetMs = its time - main time */
  second?: OtherMedia | null;
  /** F4b: every other recording by source id (POV cuts can show any of them) */
  others?: Record<string, OtherMedia> | null;
  /** before/after: show the recordings without their cleanup (trim / cut band) */
  showOriginal?: boolean;
}

export interface BeatGrid {
  periodMs: number;
  phaseMs: number;
}

export interface ShortProps {
  composition: Composition;
  mode: "render" | "preview";
  /** render mode: the FFmpeg base layer (already 1080x1920, laid out, clip-trimmed) */
  baseVideoSrc?: string | null;
  /** G2: render only: base videos of replays from another POV, by timeline.replayKey */
  replayBases?: Record<string, string> | null;
  /** preview mode: proxy + per-track audio */
  preview?: PreviewMedia | null;
  showSafeZone?: boolean;
  /** the music's beats on the output timeline (beat = phaseMs + k * periodMs); memes can pulse on them */
  beatGrid?: BeatGrid | null;
  /** preview: the transition sound (library sfx) played at every switch */
  transitionSfxSrc?: string | null;
  /** resolved logo URL, if any */
  logoSrc?: string | null;
  /** overlay assets (memes) by asset_id or path */
  assets?: Record<string, AssetSrc>;
  /** render mode: the POVs' sizes after cleanup [w, h] (the preview derives them from media) */
  povDims?: { main?: [number, number]; second?: [number, number] | null; others?: Record<string, [number, number]> | null } | null;
  /** agent portraits by agent id (from the library); missing = coloured badge */
  portraits?: Record<string, string>;
  [key: string]: unknown;
}

export const msToFrame = (ms: number, fps: number) => Math.round((ms / 1000) * fps);
export const frameToMs = (frame: number, fps: number) => (frame / fps) * 1000;

/** Output length: the edit list's duration (cold open, freezes, replays, speed ramps). */
export function durationInFrames(c: Composition): number {
  const el = buildEditList(c.hooks, c.clip.out_ms - c.clip.in_ms);
  return Math.max(1, Math.ceil((el.duration_ms / 1000) * c.output.fps));
}
