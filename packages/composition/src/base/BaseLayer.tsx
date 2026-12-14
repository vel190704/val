import type React from "react";
import { AbsoluteFill, Audio, Freeze, interpolate, OffthreadVideo, Sequence, useCurrentFrame, Video, useVideoConfig } from "remotion";
import { blurFillPanel, centerCropRect, cleanupGeom, dualTopHeight, hudPanelGeom, isIdentityClean, pipInsetRect, type CleanGeom } from "../layout";
import { msToFrame, type OtherMedia, type PreviewAudio, type PreviewMedia } from "../props";

/** Voice tracks silenced in these output ranges (profanity bleep; the render adds the tone). */
/** silenced output ranges: `ranges` on the tracks in `ids` (profanity), `byId` per track (F6 music drops) */
export interface Mute { ids: Set<string>; ranges: [number, number][]; byId?: Record<string, [number, number][]> }
import { isAltReplay, replayKey, type EditList, type Piece } from "../timeline";
import { povCutSegments, povSegments, splitPieceByPov } from "../pov";
import type { Composition, Layout } from "../types.generated";

/** Renders one video element showing clip time `piece.src_start_ms` onwards (at piece.speed).
 * `which` = "second" for the teammate POV in dual_pov. */
type VideoFor = (style: React.CSSProperties, key: string, which?: "main" | "second") => React.ReactNode;

function FadeIn({ frames, children }: { frames: number; children: React.ReactNode }) {
  const f = useCurrentFrame();
  return <AbsoluteFill style={{ opacity: interpolate(f, [0, frames], [0, 1], { extrapolateRight: "clamp" }) }}>{children}</AbsoluteFill>;
}

/** Each edit-list piece as a Sequence on the output timeline. Freeze pieces hold one frame.
 * loopTailMs: cross-fade the first frame in over the last ms so the Short loops seamlessly. */
export function Pieces({ el, loopTailMs = 0, children }: { el: EditList; loopTailMs?: number; children: (p: Piece) => React.ReactNode }) {
  const { fps } = useVideoConfig();
  const first = el.pieces[0];
  const end = msToFrame(el.duration_ms, fps);
  const tail = Math.min(msToFrame(loopTailMs, fps), Math.floor(end / 3));
  return (
    <>
      {el.pieces.map((p, i) => {
        const from = msToFrame(p.out_start_ms, fps);
        const len = msToFrame(p.out_end_ms, fps) - from;
        if (len <= 0) return null;
        const body = children(p);
        return (
          <Sequence key={i} from={from} durationInFrames={len} layout="none">
            {p.speed === 0 ? <Freeze frame={0}>{body}</Freeze> : body}
          </Sequence>
        );
      })}
      {first && tail > 0 ? (
        <Sequence from={end - tail} durationInFrames={tail} layout="none">
          <FadeIn frames={tail}>
            <Freeze frame={0}>{children({ ...first, speed: first.speed || 1 })}</Freeze>
          </FadeIn>
        </Sequence>
      ) : null}
    </>
  );
}

/** Final render: the FFmpeg base video is laid out on the clip timeline (no edits applied). */
export function RenderBase({ src, el, loopTailMs, replayBases = null }: { src: string; el: EditList; loopTailMs: number; replayBases?: Record<string, string> | null }) {
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill>
      <Pieces el={el} loopTailMs={loopTailMs}>
        {(p) => {
          // G2: a replay from another POV has its own base video, starting at the replay's first frame
          const alt = p.kind === "replay" && p.source_id ? replayBases?.[replayKey(p)] : undefined;
          return (
            <OffthreadVideo
              src={alt ?? src}
              muted
              startFrom={alt ? 0 : msToFrame(p.src_start_ms, fps)}
              playbackRate={p.speed || 1}
              style={{ width: 1080, height: 1920 }}
            />
          );
        }}
      </Pieces>
    </AbsoluteFill>
  );
}

/** CSS version of layout_ffmpeg.py: same geometry, applied to the source proxy. */
export function LaidOut({ L, W, H, video, second }: { L: Layout; W: number; H: number; video: VideoFor; second?: { w: number; h: number } | null }) {
  const crop = (key: string) => {
    const r = centerCropRect(W, H, L.crop);
    const k = 1920 / r.h;
    return video({ position: "absolute", width: W * k, height: H * k, left: -r.x * k, top: -r.y * k, maxWidth: "none" }, key);
  };
  /** centre crop of one POV into a band of the canvas */
  const band = (which: "main" | "second", sw: number, sh: number, c: Layout["crop"], top: number, h: number, key: string) => {
    const r = centerCropRect(sw, sh, c, 1080, h);
    const k = h / r.h;
    return (
      <div key={key} style={{ position: "absolute", left: 0, top, width: 1080, height: h, overflow: "hidden" }}>
        {video({ position: "absolute", width: sw * k, height: sh * k, left: -r.x * k, top: -r.y * k, maxWidth: "none" }, key, which)}
      </div>
    );
  };
  const blurred = (key: string) => {
    const { sw, sh, vis } = blurFillPanel(W, H, L.blur_fill);
    const cover = Math.max(1080 / W, 1920 / H);
    return (
      <>
        {video(
          {
            position: "absolute",
            width: W * cover,
            height: H * cover,
            left: (1080 - W * cover) / 2,
            top: (1920 - H * cover) / 2,
            filter: `blur(${L.blur_fill.blur}px) brightness(${1 - L.blur_fill.dim})`,
            transform: "scale(1.05)",
          },
          `${key}-bg`,
        )}
        <div style={{ position: "absolute", left: vis.x, top: vis.y, width: vis.w, height: vis.h, overflow: "hidden" }}>
          {video({ position: "absolute", width: sw, height: sh, left: (vis.w - sw) / 2, top: (vis.h - sh) / 2 }, `${key}-fg`)}
        </div>
      </>
    );
  };
  const background = (type: string, key: string) => (type === "blurred_fill" ? blurred(key) : crop(key));

  if (L.type === "dual_pov") {
    const d = L.dual;
    if (!second) return <>{crop("base")}</>;
    const A = { which: "main" as const, w: W, h: H, c: d.main_crop };
    const B = { which: "second" as const, w: second.w, h: second.h, c: d.second_crop };
    const [first, other] = d.swap ? [B, A] : [A, B];
    if (d.arrangement === "top_bottom") {
      const top = dualTopHeight(d.split);
      return (
        <>
          {band(first.which, first.w, first.h, first.c, 0, top, "dual-top")}
          {band(other.which, other.w, other.h, other.c, top, 1920 - top, "dual-bottom")}
        </>
      );
    }
    const { rect, border } = pipInsetRect(d.pip, other.w, other.h);
    return (
      <>
        {band(first.which, first.w, first.h, first.c, 0, 1920, "dual-full")}
        <div style={{ position: "absolute", left: rect.x, top: rect.y, width: rect.w, height: rect.h, boxSizing: "border-box", border: border ? `${border}px solid ${d.pip.border_color}` : undefined, background: d.pip.border_color, overflow: "hidden", borderRadius: Math.min(d.pip.radius_px, Math.floor(Math.min(rect.w, rect.h) / 2)) }}>
          {video({ position: "absolute", left: 0, top: 0, width: rect.w - 2 * border, height: rect.h - 2 * border, objectFit: "fill" }, "dual-inset", other.which)}
        </div>
      </>
    );
  }
  if (L.type !== "hud_remix") return <>{background(L.type, "base")}</>;
  return (
    <>
      {background(L.hud.background, "base")}
      {L.hud.panels
        .filter((p) => p.enabled)
        .map((p) => {
          const g = hudPanelGeom(W, H, p);
          const iw = g.dst.w - 2 * g.border;
          const ih = g.dst.h - 2 * g.border;
          const kx = iw / g.src.w;
          const ky = ih / g.src.h;
          return (
            <div
              key={p.id}
              style={{
                position: "absolute",
                left: g.dst.x,
                top: g.dst.y,
                width: g.dst.w,
                height: g.dst.h,
                boxSizing: "border-box",
                border: g.border ? `${g.border}px solid ${p.border_color}` : undefined,
                background: p.border_color,
                overflow: "hidden",
              }}
            >
              <div style={{ position: "absolute", left: 0, top: 0, width: iw, height: ih, overflow: "hidden" }}>
                {video(
                  { position: "absolute", width: W * kx, height: H * ky, left: -g.src.x * kx, top: -g.src.y * ky, maxWidth: "none" },
                  `hud-${p.id}`,
                )}
              </div>
            </div>
          );
        })}
    </>
  );
}

/** A cleaned recording (edges trimmed, a band cut out) drawn into `style`'s box: one clipped
 * copy of the video per kept row range, stacked. Mirrors cleanup_chain() in cleanup.py. */
function cleaned(style: React.CSSProperties, key: string, g: CleanGeom, srcW: number, srcH: number,
  draw: (style: React.CSSProperties, key: string) => React.ReactNode): React.ReactNode {
  if (isIdentityClean(srcW, srcH, g)) return draw(style, key);
  const { objectFit: _f, maxWidth: _m, ...box } = style;
  const sx = Number(style.width) / g.w;
  const sy = Number(style.height) / g.h;
  let top = 0;
  return (
    <div key={key} style={{ ...box, overflow: "hidden" }}>
      {g.parts.map(([y, h], i) => {
        const part = (
          <div key={i} style={{ position: "absolute", left: 0, top: top * sy, width: g.w * sx, height: h * sy, overflow: "hidden" }}>
            {draw({ position: "absolute", left: -g.x * sx, top: -y * sy, width: srcW * sx, height: srcH * sy, maxWidth: "none" }, `${key}-${i}`)}
          </div>
        );
        top += h;
        return part;
      })}
    </div>
  );
}

/** Preview: the source proxy laid out with CSS, edited with the same pieces as the render.
 * `raw` shows the recordings without cleanup (before/after). F4b: with POV cuts each piece is
 * split where the POV changes (in frames, like the render) and each part is laid out from its
 * own recording. */
export function PreviewBase({ c, media, el, loopTailMs, raw = false, mute = null }: { c: Composition; media: PreviewMedia; el: EditList; loopTailMs: number; raw?: boolean; mute?: Mute | null }) {
  const { fps } = useVideoConfig();
  const cleanupOf = (id: string | null | undefined) => (raw ? null : c.sources.find((s) => s.id === id)?.cleanup);
  const g1 = cleanupGeom(media.sourceWidth, media.sourceHeight, cleanupOf(c.clip.source_id));
  const secondId = c.layout.type === "dual_pov" ? c.layout.dual.second_source_id : null;
  const g2 = media.second ? cleanupGeom(media.second.sourceWidth, media.second.sourceHeight, cleanupOf(secondId)) : null;
  const segs = povCutSegments({ layoutType: c.layout.type, clipSourceId: c.clip.source_id, clipDurationMs: c.clip.out_ms - c.clip.in_ms, cuts: c.layout.pov_cuts ?? [] });
  const cut = segs.length > 1 || segs[0]!.source_id !== c.clip.source_id;

  const drawMain = (p: Piece) => (style: React.CSSProperties, key: string) => {
    const draw = (st: React.CSSProperties, k: string) => (
      <Video key={k} src={media.proxySrc} startFrom={msToFrame(c.clip.in_ms + p.src_start_ms, fps)} playbackRate={p.speed || 1} muted style={st} />
    );
    return cleaned(style, key, g1, media.sourceWidth, media.sourceHeight, draw);
  };
  // E3: another recording as the render shows it: black before it starts, its last frame
  // held after it ends (pov.ts mirrors pipeline.sync_source)
  const drawOther = (p: Piece, sec: OtherMedia, g: CleanGeom) => (style: React.CSSProperties, key: string) => {
    const parts = povSegments(p, c.clip.in_ms, sec.offsetMs, sec.durationMs ?? null);
    const draw = (st: React.CSSProperties, k: string) => (
      <>
        {parts.map((sg, j) => {
          if (sg.kind === "black") return null;
          const from = msToFrame(sg.fromMs, fps);
          const v = <Video src={sec.proxySrc} startFrom={msToFrame(sg.fileMs, fps)} playbackRate={p.speed || 1} muted style={st} />;
          return (
            <Sequence key={`${k}-${j}`} from={from} durationInFrames={Math.max(1, msToFrame(sg.toMs, fps) - from)} layout="none">
              {sg.kind === "last" ? <Freeze frame={0}>{v}</Freeze> : v}
            </Sequence>
          );
        })}
      </>
    );
    return cleaned(style, key, g, sec.sourceWidth, sec.sourceHeight, draw);
  };

  const other = (sid: string): { m: OtherMedia; g: CleanGeom } | null => {
    const m = media.others?.[sid] ?? (sid === secondId ? media.second : null);
    return m ? { m, g: cleanupGeom(m.sourceWidth, m.sourceHeight, cleanupOf(sid)) } : null;
  };
  // G2: a replay from another POV: that recording alone (dual becomes a centre crop, like the render)
  const single: Layout = { ...c.layout, type: c.layout.type === "dual_pov" ? "center_crop" : c.layout.type, pov_cuts: [] };
  const altReplay = (p: Piece) => {
    if (!isAltReplay(p, c.clip.source_id)) return null;
    const o = other(p.source_id!);
    return o ? <LaidOut L={single} W={o.g.w} H={o.g.h} video={(style, key) => drawOther(p, o.m, o.g)(style, key)} /> : <AbsoluteFill />;
  };

  if (!cut) {
    return (
      <AbsoluteFill style={{ backgroundColor: "black", overflow: "hidden" }}>
        <Pieces el={el} loopTailMs={loopTailMs}>
          {(p) => altReplay(p) ?? (
            <LaidOut
              L={c.layout}
              W={g1.w}
              H={g1.h}
              second={g2 ? { w: g2.w, h: g2.h } : null}
              video={(style, key, which) => (which === "second" && media.second ? drawOther(p, media.second, g2!) : drawMain(p))(style, key)}
            />
          )}
        </Pieces>
        <PreviewAudioLayer media={media} el={el} mute={mute} />
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill style={{ backgroundColor: "black", overflow: "hidden" }}>
      <Pieces el={el} loopTailMs={loopTailMs}>
        {(p) => altReplay(p) ?? (
          <>
            {splitPieceByPov(p, segs, fps).map((part, i) => {
              const o = part.source_id === c.clip.source_id ? null : other(part.source_id);
              const body = o
                ? <LaidOut L={c.layout} W={o.g.w} H={o.g.h} video={(style, key) => drawOther(part.piece, o.m, o.g)(style, key)} />
                : part.source_id === c.clip.source_id
                  ? <LaidOut L={c.layout} W={g1.w} H={g1.h} video={(style, key) => drawMain(part.piece)(style, key)} />
                  : null; // a recording without a proxy: black, like a missing source
              return (
                <Sequence key={`pov-${i}`} from={part.fromFrame} durationInFrames={Math.max(1, part.toFrame - part.fromFrame)} layout="none">
                  {body}
                </Sequence>
              );
            })}
          </>
        )}
      </Pieces>
      <PreviewAudioLayer media={media} el={el} mute={mute} />
    </AbsoluteFill>
  );
}

/** Source tracks follow the edit list (silent while frozen); asset tracks sit at mapped times. */
function PreviewAudioLayer({ media, el, mute }: { media: PreviewMedia; el: EditList; mute?: Mute | null }) {
  const { fps } = useVideoConfig();
  /** volume at a frame of a track that starts at output ms `t0` (0 inside a bleep) */
  const vol = (a: PreviewAudio, t0: number) => {
    const rs = [...(mute && mute.ids.has(a.id) ? mute.ranges : []), ...(mute?.byId?.[a.id] ?? [])];
    return rs.length
      ? (f: number) => { const t = t0 + (f * 1000) / fps; return rs.some(([x, y]) => t >= x && t < y) ? 0 : a.volume; }
      : a.volume;
  };
  const sources = media.audio.filter((a) => a.source);
  const assets = media.audio.filter((a) => !a.source);
  return (
    <>
      <Pieces el={el}>
        {(p) =>
          p.speed === 0
            ? null
            : sources.map((a) =>
                // E3: a recording that starts after the clip (teammate POV / voice file with an
                // offset) stays silent until it starts, like the render's mix
                povSegments(p, a.seekMs, 0, null).map((sg, j) =>
                  sg.kind !== "video" ? null : (
                    <Sequence key={`${a.id}-${j}`} from={msToFrame(sg.fromMs, fps)} layout="none">
                      <Audio src={a.src} startFrom={msToFrame(sg.fileMs, fps)} playbackRate={p.speed} volume={vol(a, p.out_start_ms + sg.fromMs)} />
                    </Sequence>
                  ),
                ),
              )
        }
      </Pieces>
      {assets.map((a) => (
        <Sequence key={a.id} from={msToFrame(a.startMs, fps)} durationInFrames={a.lengthMs ? Math.max(1, msToFrame(a.lengthMs, fps)) : undefined} layout="none">
          <Audio src={a.src} startFrom={msToFrame(a.seekMs, fps)} volume={vol(a, a.startMs)} loop={a.loop} />
        </Sequence>
      ))}
    </>
  );
}
