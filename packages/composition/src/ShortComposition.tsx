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
import { buildEditList, mapComposition, mapTime, musicDropRanges, switchTimes } from "./timeline";
import { Callouts, IntroOutro } from "./overlays/IntroOutro";
import { TransitionOverlay, TransitionWrap } from "./overlays/TransitionLayer";
import { transitionSfx } from "./transitions";
import { cleanupGeom } from "./layout";
import { crosshairs } from "./qa";
import { bleepRanges, maskComposition, voiceTrackIds } from "./profanity";
import type { BlurBox, Callout, ChatCard, Meme, PlayerDialogue, ZoomPunch } from "./types.generated";

/** The Short. Same component for the final render (CLI) and the web <Player> preview.
 * Everything is authored on the clip timeline; the edit list maps it to output time. */
export function ShortComposition(props: ShortProps) {
  waitForFonts();
  const raw = props.composition;
  const el = useMemo(() => buildEditList(raw.hooks, raw.clip.out_ms - raw.clip.in_ms), [raw.hooks, raw.clip]);
  const c = useMemo(() => maskComposition(mapComposition(raw, el)), [raw, el]);
  const switches = useMemo(() => switchTimes(el), [el]);
  const tr = raw.transition ?? { style: "cut" as const, duration_ms: 260, sfx_asset_id: null, sfx_gain_db: -6 };
  const media = useMemo(() => {
    if (!props.preview) return null;
    // asset audio on the clip timeline -> output time; an end bounds it like the render's mix
    const audio = props.preview.audio.map((a) => (a.source || a.outputTime ? a : {
      ...a, startMs: mapTime(el, a.startMs),
      lengthMs: a.endMs != null ? Math.max(1, mapTime(el, a.endMs, "end") - mapTime(el, a.startMs)) : a.lengthMs,
    }));
    if (props.transitionSfxSrc) {
      transitionSfx(switches, tr.duration_ms).forEach(([startMs, lengthMs], i) => audio.push({ id: `transition${i}`, src: props.transitionSfxSrc!,
        volume: 10 ** (tr.sfx_gain_db / 20), seekMs: 0, startMs, lengthMs, source: false, outputTime: true }));
    }
    return { ...props.preview, audio };
  }, [props.preview, props.transitionSfxSrc, el, switches, tr.sfx_gain_db, tr.duration_ms]);
  const mute = useMemo(
    () => {
      if (!props.preview) return null;
      const bleep = raw.profanity?.bleep && raw.profanity.bleep !== "off";
      const drops = musicDropRanges(raw, el);
      if (!bleep && !drops.length) return null;
      return { ids: bleep ? voiceTrackIds(raw) : new Set<string>(), ranges: bleep ? bleepRanges(raw, el) : [], byId: { music: drops } };
    },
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

  // crosshairs on the canvas (the intro title keeps off them): cleaned sizes from the renderer, or the preview media
  const aim = useMemo(() => {
    if (props.povDims?.main) {
      const [w, h] = props.povDims.main;
      return crosshairs(raw, { mainSrc: { w, h }, secondSrc: secondDims });
    }
    const m = props.preview;
    if (!m) return [];
    const cl = raw.sources.find((s) => s.id === raw.clip.source_id)?.cleanup;
    return crosshairs(raw, { mainSrc: { w: m.sourceWidth, h: m.sourceHeight, cleanup: cl }, secondSrc: secondDims });
  }, [props.povDims, props.preview, raw, secondDims]);

  return (
    <AbsoluteFill style={{ backgroundColor: "black" }}>
      <TransitionWrap tr={tr} switches={switches}>
      <ZoomPunchWrap zooms={zooms}>
        {render && props.baseVideoSrc ? (
          <RenderBase src={props.baseVideoSrc} el={el} loopTailMs={loopTail} replayBases={props.replayBases ?? null} />
        ) : media ? (
          <PreviewBase c={raw} media={media} el={el} loopTailMs={loopTail} raw={!!media.showOriginal} mute={mute} />
        ) : null}
        <DualSeparator c={raw} />
        <BlurLayer boxes={blurs} />
      </ZoomPunchWrap>
      </TransitionWrap>
      <MemeLayer memes={memes} assets={props.assets ?? {}} render={render} beats={props.beatGrid ?? null} />
      <HookOverlay el={el} flashMs={raw.hooks.flash_ms} />
      <TransitionOverlay tr={tr} switches={switches} />
      <DualLabels c={raw} second={secondDims} speaker={speaker} />
      <TitleBar bar={c.title_bar} />
      <Callouts items={c.overlays.filter((o): o is Callout => o.type === "callout")} avoid={aim} />
      <IntroOutro c={c} durationMs={el.duration_ms} speaker={speaker} logoSrc={props.logoSrc} avoid={aim} />
      <DialogueLayer items={dialogue} speaker={speaker} />
      <ChatLayer cards={chats} sender={sender} />
      <CaptionLayer captions={c.captions} speaker={speaker} />
      <Logo branding={c.branding} src={props.logoSrc} />
      {props.showSafeZone ? <SafeZoneGuide /> : null}
    </AbsoluteFill>
  );
}
