import { AbsoluteFill, Img, interpolate, Sequence, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { calloutBox, CARD, FOLLOW, type Rect, SLAM, slamLines, slamText, slamY } from "../introOutro";
import { msToFrame } from "../props";
import type { Composition } from "../types.generated";
import { agentOf, nameStyle, Portrait, type Speaker } from "./SpeakerTag";

const fadeOut = (f: number, len: number, fps: number) => interpolate(f, [len - fps * 0.3, len], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

function PlayerCards({ c, speaker, len }: { c: Composition; speaker: (pid: string) => Speaker | null; len: number }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const out = fadeOut(f, len, fps);
  return (
    <AbsoluteFill style={{ pointerEvents: "none", opacity: out }}>
      {c.roster.players.slice(0, CARD.max).map((p, i) => {
        const s = speaker(p.player_id);
        if (!s) return null;
        const a = agentOf(s);
        const k = spring({ frame: f - msToFrame(i * CARD.stagger_ms, fps), fps, config: { damping: 14, stiffness: 170 } });
        return (
          <div key={p.player_id} style={{
            position: "absolute", left: CARD.x, top: CARD.y + i * (CARD.h + CARD.gap), width: CARD.w, height: CARD.h,
            transform: `translateX(${(1 - k) * -720}px)`, display: "flex", alignItems: "center", gap: 14, boxSizing: "border-box",
            padding: "6px 18px 6px 6px", borderRadius: 14, background: "rgba(10,10,18,0.82)", borderLeft: `8px solid ${a.color}`,
          }}>
            <Portrait s={s} size={CARD.h - 12} />
            <span style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 34, color: "white", flex: 1, overflow: "hidden", whiteSpace: "nowrap", textOverflow: "ellipsis", ...nameStyle(s) }}>{s.username}</span>
            {a.name ? <span style={{ fontFamily: "Anton", fontSize: 32, color: a.color, textTransform: "uppercase", letterSpacing: 1 }}>{a.name}</span> : null}
          </div>
        );
      })}
    </AbsoluteFill>
  );
}

export function TitleSlam({ text, len, top }: { text: string; len: number; top: number }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const k = spring({ frame: f, fps, config: { damping: 9, stiffness: 260, mass: 0.7 } });
  const hit = Math.max(0, 1 - Math.abs(f - fps * 0.12) / (fps * 0.25)); // a short shake on impact
  const sx = Math.sin(f * 2.7) * 10 * hit, sy = Math.cos(f * 3.1) * 8 * hit;
  return (
    <AbsoluteFill style={{ pointerEvents: "none", opacity: fadeOut(f, len, fps) }}>
      <div style={{
        position: "absolute", left: SLAM.x, top, width: SLAM.w, textAlign: "center",
        transform: `translate(${sx}px, ${sy}px) scale(${interpolate(k, [0, 1], [2.4, 1])}) rotate(-3deg)`, opacity: Math.min(1, k * 2),
        fontFamily: "Anton", fontSize: SLAM.font, lineHeight: 1.05, color: "#FFD60A", textTransform: "uppercase",
        WebkitTextStroke: "6px black", paintOrder: "stroke fill", textShadow: "0 8px 0 rgba(0,0,0,0.6)",
      }}>{text}</div>
    </AbsoluteFill>
  );
}

function FollowCard({ c, logoSrc }: { c: Composition; logoSrc?: string | null }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const k = spring({ frame: f, fps, config: { damping: 13, stiffness: 150 } });
  const pulse = 1 + 0.04 * Math.sin((f / fps) * Math.PI * 3);
  const handle = c.branding.handle;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div style={{
        position: "absolute", left: (1080 - FOLLOW.w) / 2, top: FOLLOW.y, width: FOLLOW.w, height: FOLLOW.h, boxSizing: "border-box",
        transform: `translateY(${(1 - k) * 500}px)`, display: "flex", alignItems: "center", gap: 28, padding: "0 36px",
        borderRadius: 28, background: "rgba(10,10,18,0.88)", border: "4px solid #7B2CBF",
      }}>
        {logoSrc ? <Img src={logoSrc} style={{ width: 150, height: 150, objectFit: "contain", borderRadius: 20 }} /> : null}
        <div style={{ display: "flex", flexDirection: "column", gap: 10, flex: 1 }}>
          <span style={{ fontFamily: "Anton", fontSize: 64, color: "white", textTransform: "uppercase", transform: `scale(${pulse})`, transformOrigin: "left center" }}>{c.outro.text}</span>
          {handle ? <span style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 40, color: "#C77DFF" }}>{handle}</span> : null}
        </div>
      </div>
    </AbsoluteFill>
  );
}

/** Intro over the first moments, outro over the last (output time). */
/** G3: callouts (overlays already on output time), each a title slam at its moment. */
export function Callouts({ items, avoid }: { items: { id: string; text: string; start_ms: number; end_ms: number }[]; avoid?: Rect[] }) {
  const { fps } = useVideoConfig();
  return (
    <>
      {items.map((o) => {
        const len = Math.max(1, msToFrame(o.end_ms, fps) - msToFrame(o.start_ms, fps));
        return (
          <Sequence key={o.id} from={msToFrame(o.start_ms, fps)} durationInFrames={len} layout="none">
            <TitleSlam text={o.text} len={len} top={calloutBox(o.text, avoid).y} />
          </Sequence>
        );
      })}
    </>
  );
}

export function IntroOutro({ c, durationMs, speaker, logoSrc, avoid }: {
  c: Composition; durationMs: number; speaker: (pid: string) => Speaker | null; logoSrc?: string | null; avoid?: Rect[];
}) {
  const { fps } = useVideoConfig();
  const it = c.intro, o = c.outro;
  const introLen = it ? Math.min(msToFrame(it.duration_ms, fps), msToFrame(durationMs, fps)) : 0;
  const outLen = o ? Math.min(msToFrame(o.duration_ms, fps), msToFrame(durationMs, fps)) : 0;
  return (
    <>
      {it?.style === "player_cards" && c.roster.players.length > 0 && (
        <Sequence from={0} durationInFrames={introLen} layout="none"><PlayerCards c={c} speaker={speaker} len={introLen} /></Sequence>
      )}
      {it?.style === "title_slam" && slamText(c) && (
        <Sequence from={0} durationInFrames={introLen} layout="none"><TitleSlam text={slamText(c)} len={introLen} top={slamY(slamLines(slamText(c)) * SLAM.font * 1.05, avoid)} /></Sequence>
      )}
      {o?.style === "follow_card" && (
        <Sequence from={msToFrame(durationMs, fps) - outLen} durationInFrames={outLen} layout="none"><FollowCard c={c} logoSrc={logoSrc} /></Sequence>
      )}
    </>
  );
}
