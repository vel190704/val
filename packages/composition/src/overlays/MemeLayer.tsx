import { AbsoluteFill, Img, interpolate, OffthreadVideo, Sequence, spring, useCurrentFrame, useVideoConfig, Video } from "remotion";
import { msToFrame, type AssetSrc, type BeatGrid } from "../props";
import { memeMotion } from "../motion";
import type { Meme } from "../types.generated";

function MemeItem({ m, asset, render, beats }: { m: Meme; asset: AssetSrc; render: boolean; beats: BeatGrid | null }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const w = 1080 * m.scale;
  let scale = 1;
  let opacity = 1;
  let dy = 0;
  if (m.enter === "pop") scale = spring({ frame: f, fps, config: { damping: 10, stiffness: 200 } });
  if (m.enter === "fade") opacity = interpolate(f, [0, fps * 0.2], [0, 1], { extrapolateRight: "clamp" });
  if (m.enter === "slide_up") dy = interpolate(spring({ frame: f, fps, config: { damping: 14 } }), [0, 1], [400, 0]);
  if (m.enter === "bounce") dy = interpolate(spring({ frame: f, fps, config: { damping: 6, stiffness: 160, mass: 0.8 } }), [0, 1], [-500, 0]);
  const mo = memeMotion(m.motion, (f * 1000) / fps, m.start_ms, beats);
  const style = { width: w, display: "block" } as const;
  return (
    <div
      style={{
        position: "absolute",
        left: m.x * 1080 - w / 2,
        top: m.y * 1920,
        transform: `translate(${mo.dx}px, calc(-50% + ${dy + mo.dy}px)) scale(${scale * mo.scale}) rotate(${m.rotation_deg + mo.rot}deg)`,
        opacity,
      }}
    >
      {asset.video ? (
        render ? (
          <OffthreadVideo src={asset.src} muted style={style} />
        ) : (
          <Video src={asset.src} muted={m.muted} style={style} />
        )
      ) : (
        <Img src={asset.src} style={style} />
      )}
    </div>
  );
}

/** Meme overlays (already mapped to output time). Video memes' audio is mixed by FFmpeg on export. */
export function MemeLayer({ memes, assets, render, beats = null }: { memes: Meme[]; assets: Record<string, AssetSrc>; render: boolean; beats?: BeatGrid | null }) {
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      {memes.map((m) => {
        const asset = assets[m.asset_id ?? m.path ?? ""];
        const from = msToFrame(m.start_ms, fps);
        const len = msToFrame(m.end_ms, fps) - from;
        if (!asset || len <= 0) return null;
        return (
          <Sequence key={m.id} from={from} durationInFrames={len} layout="none">
            <MemeItem m={m} asset={asset} render={render} beats={beats} />
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
}
