// Public surface shared by the Remotion renderer (entry.ts) and the web preview.
export type * from "./types.generated";
export { ShortComposition } from "./ShortComposition";
export { durationInFrames, frameToMs, msToFrame } from "./props";
export type { AssetSrc, PreviewAudio, PreviewMedia, ShortProps } from "./props";
export { buildEditList, mapTime, unmapTime, type EditList, type Piece } from "./timeline";
export { PRESETS, resolveCaptionStyle } from "./captions/presets";
export { blurFillPanel, centerCropRect, cleanupGeom, dualTopHeight, hudPanelGeom, pipInsetRect } from "./layout";
export { CAPTION_SAFE, UI_ZONES } from "./safeZones";
export { AGENTS, agentById, type Agent } from "./agents";
export { anonName, findRosterPlayer, resolveSpeaker, type Speaker } from "./identity";
export { CHANNEL } from "./overlays/ChatLayer";
export { compositionQa, fmtMs, type QaInput, type QaKind, type QaWarning } from "./qa.ts";
