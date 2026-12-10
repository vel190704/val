import { Player, type PlayerRef } from "@remotion/player";
import { durationInFrames, ShortComposition, type Composition, type PreviewMedia } from "@studio/composition";
import { forwardRef, useMemo } from "react";

export const Preview = forwardRef<
  PlayerRef,
  { comp: Composition; media: PreviewMedia | null; safeZone: boolean }
>(function Preview({ comp, media, safeZone }, ref) {
  const inputProps = useMemo(
    () => ({ composition: comp, mode: "preview" as const, preview: media, showSafeZone: safeZone }),
    [comp, media, safeZone],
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
