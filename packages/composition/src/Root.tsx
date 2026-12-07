import { Composition } from "remotion";
import { durationInFrames, type ShortProps } from "./props";
import { SAMPLE } from "./sample";
import { ShortComposition } from "./ShortComposition";

export function Root() {
  return (
    <Composition
      id="Short"
      component={ShortComposition}
      width={1080}
      height={1920}
      fps={30}
      durationInFrames={120}
      defaultProps={{ composition: SAMPLE, mode: "render", baseVideoSrc: null, showSafeZone: false } as ShortProps}
      calculateMetadata={({ props }) => ({
        durationInFrames: durationInFrames(props.composition),
        fps: props.composition.output.fps,
        width: props.composition.output.width,
        height: props.composition.output.height,
      })}
    />
  );
}
