import type { Composition } from "./types.generated";

/** One audio stream for the in-browser preview (the final render uses the FFmpeg mix). */
export interface PreviewAudio {
  id: string;
  src: string;
  /** linear gain (0..4) */
  volume: number;
  /** ms into the file where playback starts (source tracks: clip.in_ms) */
  seekMs: number;
  /** timeline position (asset tracks) */
  startMs: number;
}

export interface PreviewMedia {
  /** proxy video of the clip's source (source timeline) */
  proxySrc: string;
  /** original source dimensions: layout math must use these, not the proxy's */
  sourceWidth: number;
  sourceHeight: number;
  audio: PreviewAudio[];
}

export interface ShortProps {
  composition: Composition;
  mode: "render" | "preview";
  /** render mode: the FFmpeg base layer (already 1080x1920, laid out, clip-trimmed) */
  baseVideoSrc?: string | null;
  /** preview mode: proxy + per-track audio */
  preview?: PreviewMedia | null;
  showSafeZone?: boolean;
  /** resolved logo URL, if any */
  logoSrc?: string | null;
  [key: string]: unknown;
}

export const msToFrame = (ms: number, fps: number) => Math.round((ms / 1000) * fps);
export const frameToMs = (frame: number, fps: number) => (frame / fps) * 1000;

export function durationInFrames(c: Composition): number {
  return Math.max(1, Math.ceil(((c.clip.out_ms - c.clip.in_ms) / 1000) * c.output.fps));
}
