import type React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { transitionAt } from "../transitions";
import type { Transition } from "../types.generated";

/** Moves / zooms / blurs the gameplay around each switch (zoom, whip). */
export function TransitionWrap({ tr, switches, children }: { tr: Transition; switches: number[]; children: React.ReactNode }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const fx = transitionAt((f * 1000) / fps, switches, tr);
  if (fx.scale === 1 && fx.dx === 0 && fx.blur === 0) return <>{children}</>;
  return (
    <AbsoluteFill style={{ transform: `translateX(${fx.dx}px) scale(${fx.scale})`, filter: fx.blur ? `blur(${fx.blur}px)` : undefined }}>
      {children}
    </AbsoluteFill>
  );
}

/** The white (flash) / black (dip) part, over the gameplay and under the captions. */
export function TransitionOverlay({ tr, switches }: { tr: Transition; switches: number[] }) {
  const f = useCurrentFrame();
  const { fps } = useVideoConfig();
  const fx = transitionAt((f * 1000) / fps, switches, tr);
  if (!fx.white && !fx.black) return null;
  return <AbsoluteFill style={{ background: fx.white ? "white" : "black", opacity: fx.white || fx.black, pointerEvents: "none" }} />;
}
