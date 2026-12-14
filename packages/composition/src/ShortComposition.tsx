import { useMemo } from "react";
import { AbsoluteFill } from "remotion";
import { PreviewBase, RenderBase } from "./base/BaseLayer";
import { CaptionLayer } from "./captions/CaptionLayer";
import { waitForFonts } from "./fonts";
import { resolveSpeaker } from "./identity";
import { BlurLayer } from "./overlays/BlurLayer";
import { ChatLayer } from "./overlays/ChatLayer";
import { DialogueLayer } from "./overlays/DialogueLayer";
import { DualLabels, DualSeparator } from "./overlays/DualDecor";
import { HookOverlay } from "./overlays/HookOverlay";
import { Logo } from "./overlays/Logo";
import { MemeLayer } from "./overlays/MemeLayer";
import { SafeZoneGuide } from "./overlays/SafeZoneGuide";
import { TitleBar } from "./overlays/TitleBar";
import { ZoomPunchWrap } from "./overlays/ZoomPunch";
import type { ShortProps } from "./props";
import { buildEditList, mapComposition, mapTime } from "./timeline";
import { cleanupGeom } from "./layout";
import { bleepRanges, maskComposition, voiceTrackIds } from "./profanity";
import type { BlurBox, ChatCard, Meme, PlayerDialogue, ZoomPunch } from "./types.generated";

/** The Short. Same component for the final render (CLI) and the web <Player> preview.
 * Everything is authored on the clip timeline; the edit list maps it to output time. */
export function ShortComposition(props: ShortProps) {
  waitForFonts();
  const raw = props.composition;
  const el = useMemo(() => buildEditList(raw.hooks, raw.clip.out_ms - raw.clip.in_ms), [raw.hooks, raw.clip]);
  const c = useMemo(() => maskComposition(mapComposition(raw, el)), [raw, el]);
  const media = useMemo(
    () =>
      props.preview
        ? { ...props.preview, audio: props.preview.audio.map((a) => (a.source ? a : { ...a, startMs: mapTime(el, a.startMs) })) }
        : null,
    [props.preview, el],
  );
  const mute = useMemo(
    () => (props.preview && raw.profanity?.bleep && raw.profanity.bleep !== "off" ? { ids: voiceTrackIds(raw), ranges: bleepRanges(raw, el) } : null),
    [props.preview, raw, el],
  );
  const zooms = c.overlays.filter((o): o is ZoomPunch => o.type === "zoom_punch");
  const memes = c.overlays.filter((o): o is Meme => o.type === "meme");
  const dialogue = c.overlays.filter((o): o is PlayerDialogue => o.type === "player_dialogue");
  const chats = c.overlays.filter((o): o is ChatCard => o.type === "chat_card");
  const blurs = c.overlays.filter((o): o is BlurBox => o.type === "blur_box");
  const speaker = (pid: string) => resolveSpeaker(raw, props.portraits, pid);
  const sender = (m: ChatCard) => resolveSpeaker(raw, props.portraits, m.sender_player_id, m.sender_username, m.channel)!;
  const loopTail = raw.hooks.loop_ending.enabled ? raw.hooks.loop_ending.crossfade_ms : 0;
  const render = props.mode === "render";
  // the teammate POV's cleaned size (PiP tag position): from the preview media, or the renderer
  const secondDims = useMemo(() => {
    if (props.povDims?.second) return { w: props.povDims.second[0], h: props.povDims.second[1] };
    const m = props.preview?.second;
    if (!m || raw.layout.type !== "dual_pov") return null;
    const g = cleanupGeom(m.sourceWidth, m.sourceHeight, raw.sources.find((s) => s.id === raw.layout.dual.second_source_id)?.cleanup);
    return { w: g.w, h: g.h };
  }, [props.povDims, props.preview, raw]);

  return (
    <AbsoluteFill style={{ backgroundColor: "black" }}>
      <ZoomPunchWrap zooms={zooms}>
        {render && props.baseVideoSrc ? (
          <RenderBase src={props.baseVideoSrc} el={el} loopTailMs={loopTail} />
        ) : media ? (
          <PreviewBase c={raw} media={media} el={el} loopTailMs={loopTail} raw={!!media.showOriginal} mute={mute} />
        ) : null}
        <DualSeparator c={raw} />
        <BlurLayer boxes={blurs} />
      </ZoomPunchWrap>
      <MemeLayer memes={memes} assets={props.assets ?? {}} render={render} beats={props.beatGrid ?? null} />
      <HookOverlay el={el} flashMs={raw.hooks.flash_ms} />
      <DualLabels c={raw} second={secondDims} speaker={speaker} />
      <TitleBar bar={c.title_bar} />
      <DialogueLayer items={dialogue} speaker={speaker} />
      <ChatLayer cards={chats} sender={sender} />
      <CaptionLayer captions={c.captions} speaker={speaker} />
      <Logo branding={c.branding} src={props.logoSrc} />
      {props.showSafeZone ? <SafeZoneGuide /> : null}
    </AbsoluteFill>
  );
}
