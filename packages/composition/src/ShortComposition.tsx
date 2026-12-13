import { useMemo } from "react";
import { AbsoluteFill } from "remotion";
import { PreviewBase, RenderBase } from "./base/BaseLayer";
import { CaptionLayer } from "./captions/CaptionLayer";
import { waitForFonts } from "./fonts";
import { resolveSpeaker } from "./identity";
import { BlurLayer } from "./overlays/BlurLayer";
import { ChatLayer } from "./overlays/ChatLayer";
import { DialogueLayer } from "./overlays/DialogueLayer";
import { HookOverlay } from "./overlays/HookOverlay";
import { Logo } from "./overlays/Logo";
import { MemeLayer } from "./overlays/MemeLayer";
import { SafeZoneGuide } from "./overlays/SafeZoneGuide";
import { TitleBar } from "./overlays/TitleBar";
import { ZoomPunchWrap } from "./overlays/ZoomPunch";
import type { ShortProps } from "./props";
import { buildEditList, mapComposition, mapTime } from "./timeline";
import type { BlurBox, ChatCard, Meme, PlayerDialogue, ZoomPunch } from "./types.generated";

/** The Short. Same component for the final render (CLI) and the web <Player> preview.
 * Everything is authored on the clip timeline; the edit list maps it to output time. */
export function ShortComposition(props: ShortProps) {
  waitForFonts();
  const raw = props.composition;
  const el = useMemo(() => buildEditList(raw.hooks, raw.clip.out_ms - raw.clip.in_ms), [raw.hooks, raw.clip]);
  const c = useMemo(() => mapComposition(raw, el), [raw, el]);
  const media = useMemo(
    () =>
      props.preview
        ? { ...props.preview, audio: props.preview.audio.map((a) => (a.source ? a : { ...a, startMs: mapTime(el, a.startMs) })) }
        : null,
    [props.preview, el],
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

  return (
    <AbsoluteFill style={{ backgroundColor: "black" }}>
      <ZoomPunchWrap zooms={zooms}>
        {render && props.baseVideoSrc ? (
          <RenderBase src={props.baseVideoSrc} el={el} loopTailMs={loopTail} />
        ) : media ? (
          <PreviewBase c={raw} media={media} el={el} loopTailMs={loopTail} raw={!!media.showOriginal} />
        ) : null}
        <BlurLayer boxes={blurs} />
      </ZoomPunchWrap>
      <MemeLayer memes={memes} assets={props.assets ?? {}} render={render} />
      <HookOverlay el={el} flashMs={raw.hooks.flash_ms} />
      <TitleBar bar={c.title_bar} />
      <DialogueLayer items={dialogue} speaker={speaker} />
      <ChatLayer cards={chats} sender={sender} />
      <CaptionLayer captions={c.captions} speaker={speaker} />
      <Logo branding={c.branding} src={props.logoSrc} />
      {props.showSafeZone ? <SafeZoneGuide /> : null}
    </AbsoluteFill>
  );
}
