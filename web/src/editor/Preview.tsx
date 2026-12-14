import { Player, type PlayerRef } from "@remotion/player";
import { durationInFrames, ShortComposition, type AssetSrc, type BeatGrid, type Composition, type PreviewMedia } from "@studio/composition";
import { forwardRef, useMemo } from "react";

export const Preview = forwardRef<
  PlayerRef,
  { comp: Composition; media: PreviewMedia | null; safeZone: boolean; assets: Record<string, AssetSrc>; logoSrc: string | null; portraits: Record<string, string>; beatGrid?: BeatGrid | null; transitionSfxSrc?: string | null }
>(function Preview({ comp, media, safeZone, assets, logoSrc, portraits, beatGrid = null, transitionSfxSrc = null }, ref) {
  const inputProps = useMemo(
    () => ({ composition: comp, mode: "preview" as const, preview: media, showSafeZone: safeZone, assets, logoSrc, portraits, beatGrid, transitionSfxSrc }),
    [comp, media, safeZone, assets, logoSrc, portraits, beatGrid, transitionSfxSrc],
  );
  return (
    <Player
      ref={ref}
      component={ShortComposition}
      inputProps={inputProps}
      durationInFrames={durationInFrames(comp)}
      fps={comp.output.fps}
      compositionWidth={1080}
      compositionHeight={1920}
      controls
      loop
      clickToPlay
      acknowledgeRemotionLicense
      style={{ width: "100%", aspectRatio: "9 / 16", maxHeight: "78vh", background: "#000" }}
    />
  );
});
