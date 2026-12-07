import { AbsoluteFill, Audio, OffthreadVideo, Sequence, Video, useVideoConfig } from "remotion";
import { blurFillPanel, centerCropRect } from "../layout";
import { msToFrame, type PreviewMedia } from "../props";
import type { Composition } from "../types.generated";

/** Final render: the FFmpeg base video is already laid out and trimmed to the clip. */
export function RenderBase({ src }: { src: string }) {
  return (
    <AbsoluteFill>
      <OffthreadVideo src={src} muted style={{ width: 1080, height: 1920 }} />
    </AbsoluteFill>
  );
}

/** Preview: the source proxy, laid out with CSS using the same geometry as FFmpeg. */
export function PreviewBase({ c, media }: { c: Composition; media: PreviewMedia }) {
  const { fps } = useVideoConfig();
  const startFrom = msToFrame(c.clip.in_ms, fps);
  const { sourceWidth: W, sourceHeight: H } = media;
  const L = c.layout;

  let content: React.ReactNode;
  if (L.type === "blurred_fill") {
    const { sw, sh, vis } = blurFillPanel(W, H, L.blur_fill);
    const cover = Math.max(1080 / W, 1920 / H);
    content = (
      <>
        <Video
          src={media.proxySrc}
          startFrom={startFrom}
          muted
          style={{
            position: "absolute",
            width: W * cover,
            height: H * cover,
            left: (1080 - W * cover) / 2,
            top: (1920 - H * cover) / 2,
            filter: `blur(${L.blur_fill.blur}px) brightness(${1 - L.blur_fill.dim})`,
            transform: "scale(1.05)",
          }}
        />
        <div
          style={{
            position: "absolute",
            left: vis.x,
            top: vis.y,
            width: vis.w,
            height: vis.h,
            overflow: "hidden",
          }}
        >
          <Video
            src={media.proxySrc}
            startFrom={startFrom}
            muted
            style={{ position: "absolute", width: sw, height: sh, left: (vis.w - sw) / 2, top: (vis.h - sh) / 2 }}
          />
        </div>
      </>
    );
  } else {
    const r = centerCropRect(W, H, L.crop);
    const k = 1920 / r.h;
    content = (
      <Video
        src={media.proxySrc}
        startFrom={startFrom}
        muted
        style={{
          position: "absolute",
          width: W * k,
          height: H * k,
          left: -r.x * k,
          top: -r.y * k,
          maxWidth: "none",
        }}
      />
    );
  }

  return (
    <AbsoluteFill style={{ backgroundColor: "black", overflow: "hidden" }}>
      {content}
      {media.audio.map((a) => (
        <Sequence key={a.id} from={msToFrame(a.startMs, fps)} layout="none">
          <Audio src={a.src} startFrom={msToFrame(a.seekMs, fps)} volume={a.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
}
