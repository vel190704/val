import type React from "react";
import { AbsoluteFill, Audio, Freeze, interpolate, OffthreadVideo, Sequence, useCurrentFrame, Video, useVideoConfig } from "remotion";
import { blurFillPanel, centerCropRect, hudPanelGeom } from "../layout";
import { msToFrame, type PreviewMedia } from "../props";
import type { EditList, Piece } from "../timeline";
import type { Composition, Layout } from "../types.generated";

/** Renders one video element showing clip time `piece.src_start_ms` onwards (at piece.speed). */
type VideoFor = (style: React.CSSProperties, key: string) => React.ReactNode;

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
export function RenderBase({ src, el, loopTailMs }: { src: string; el: EditList; loopTailMs: number }) {
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill>
      <Pieces el={el} loopTailMs={loopTailMs}>
        {(p) => (
          <OffthreadVideo
            src={src}
            muted
            startFrom={msToFrame(p.src_start_ms, fps)}
            playbackRate={p.speed || 1}
            style={{ width: 1080, height: 1920 }}
          />
        )}
      </Pieces>
    </AbsoluteFill>
  );
}

/** CSS version of layout_ffmpeg.py: same geometry, applied to the source proxy. */
export function LaidOut({ L, W, H, video }: { L: Layout; W: number; H: number; video: VideoFor }) {
  const crop = (key: string) => {
    const r = centerCropRect(W, H, L.crop);
    const k = 1920 / r.h;
    return video({ position: "absolute", width: W * k, height: H * k, left: -r.x * k, top: -r.y * k, maxWidth: "none" }, key);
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

/** Preview: the source proxy laid out with CSS, edited with the same pieces as the render. */
export function PreviewBase({ c, media, el, loopTailMs }: { c: Composition; media: PreviewMedia; el: EditList; loopTailMs: number }) {
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill style={{ backgroundColor: "black", overflow: "hidden" }}>
      <Pieces el={el} loopTailMs={loopTailMs}>
        {(p) => (
          <LaidOut
            L={c.layout}
            W={media.sourceWidth}
            H={media.sourceHeight}
            video={(style, key) => (
              <Video
                key={key}
                src={media.proxySrc}
                startFrom={msToFrame(c.clip.in_ms + p.src_start_ms, fps)}
                playbackRate={p.speed || 1}
                muted
                style={style}
              />
            )}
          />
        )}
      </Pieces>
      <PreviewAudioLayer media={media} el={el} />
    </AbsoluteFill>
  );
}

/** Source tracks follow the edit list (silent while frozen); asset tracks sit at mapped times. */
function PreviewAudioLayer({ media, el }: { media: PreviewMedia; el: EditList }) {
  const { fps } = useVideoConfig();
  const sources = media.audio.filter((a) => a.source);
  const assets = media.audio.filter((a) => !a.source);
  return (
    <>
      <Pieces el={el}>
        {(p) =>
          p.speed === 0
            ? null
            : sources.map((a) => (
                <Audio key={a.id} src={a.src} startFrom={msToFrame(a.seekMs + p.src_start_ms, fps)} playbackRate={p.speed} volume={a.volume} />
              ))
        }
      </Pieces>
      {assets.map((a) => (
        <Sequence key={a.id} from={msToFrame(a.startMs, fps)} layout="none">
          <Audio src={a.src} startFrom={msToFrame(a.seekMs, fps)} volume={a.volume} loop={a.loop} />
        </Sequence>
      ))}
    </>
  );
}
