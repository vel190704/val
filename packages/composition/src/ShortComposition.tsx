import { AbsoluteFill } from "remotion";
import { PreviewBase, RenderBase } from "./base/BaseLayer";
import { CaptionLayer } from "./captions/CaptionLayer";
import { waitForFonts } from "./fonts";
import { Logo } from "./overlays/Logo";
import { SafeZoneGuide } from "./overlays/SafeZoneGuide";
import { TitleBar } from "./overlays/TitleBar";
import type { ShortProps } from "./props";

/** The Short. Same component for the final render (CLI) and the web <Player> preview. */
export function ShortComposition(props: ShortProps) {
  waitForFonts();
  const c = props.composition;
  return (
    <AbsoluteFill style={{ backgroundColor: "black" }}>
      {props.mode === "render" && props.baseVideoSrc ? (
        <RenderBase src={props.baseVideoSrc} />
      ) : props.preview ? (
        <PreviewBase c={c} media={props.preview} />
      ) : null}
      <TitleBar bar={c.title_bar} />
      <CaptionLayer captions={c.captions} />
      <Logo branding={c.branding} src={props.logoSrc} />
      {props.showSafeZone ? <SafeZoneGuide /> : null}
    </AbsoluteFill>
  );
}
