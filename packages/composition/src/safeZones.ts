// YouTube Shorts UI overlaps (approximate, 1080x1920 canvas). Captions stay inside CAPTION_SAFE.
export const CANVAS = { w: 1080, h: 1920 };

/** Areas covered by the Shorts player UI. */
export const UI_ZONES = [
  { name: "top bar", x: 0, y: 0, w: 1080, h: 200 },
  { name: "buttons", x: 1080 - 160, y: 760, w: 160, h: 1920 - 760 - 380 },
  { name: "title / channel / music", x: 0, y: 1920 - 380, w: 1080, h: 380 },
];

/** Where captions may be placed. */
export const CAPTION_SAFE = { left: 60, right: 180, top: 260, bottom: 1920 - 440 };
export const CAPTION_SAFE_WIDTH = CANVAS.w - CAPTION_SAFE.left - CAPTION_SAFE.right; // 840
