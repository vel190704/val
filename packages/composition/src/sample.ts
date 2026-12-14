import type { Composition } from "./types.generated";

/** Default props for Remotion Studio and stills: captions over a black background. */
export const SAMPLE: Composition = {
  schema_version: 1,
  project: { id: "sample", title: "sample" },
  output: { width: 1080, height: 1920, fps: 30, codec: "h264", crf_or_cq: 20, audio_bitrate_kbps: 256 },
  sources: [{ id: "src", media_id: null, path: "clip.mkv", role: "my_pov", sync_offset_ms: 0, audio_tracks: [], cleanup: { trim: { left: 0, top: 0, right: 0, bottom: 0 }, cut_band: null } }],
  clip: { source_id: "src", in_ms: 0, out_ms: 4000 },
  layout: {
    type: "center_crop",
    crop: { center_x: 0.5, center_y: 0.5, zoom: 1 },
    blur_fill: { blur: 30, panel_scale: 1, panel_y: 0.5, dim: 0.25 },
    hud: {
      background: "center_crop",
      panels: [{ id: "killfeed", name: "Killfeed", src_x: 0.7, src_y: 0.08, src_w: 0.29, src_h: 0.22, dst_x: 0.5, dst_y: 0.17, dst_w: 0.86, border_px: 4, border_color: "#FFFFFF", enabled: true }],
    },
    dual: {
      arrangement: "top_bottom", second_source_id: null, swap: false, split: 0.5,
      main_crop: { center_x: 0.5, center_y: 0.5, zoom: 1 }, second_crop: { center_x: 0.5, center_y: 0.5, zoom: 1 },
      pip: { x: 0.72, y: 0.24, w: 0.42, border_px: 6, border_color: "#FFFFFF", radius_px: 0 },
      separator_px: 0, separator_color: "#FFFFFF",
      labels: { enabled: false, main_player_id: null, second_player_id: null, main_text: null, second_text: null },
    },
  },
  audio: {
    tracks: [],
    music: null,
    ducking: { enabled: true, duck_under: ["narration", "voice_chat"], music_gain_ducked: 0.15, music_gain_normal: 0.45, attack_ms: 20, release_ms: 400 },
    loudness: { enabled: true, target_lufs: -14, true_peak_db: -1 },
    master_fade_in_ms: 0,
    master_fade_out_ms: 250,
  },
  captions: {
    enabled: true,
    source: "manual",
    style_preset: "gold_omen_clean",
    style_overrides: {
      size: null, font_px: null, fill: null, outline: null, outline_px: null, shadow: null,
      position: null, y_offset_px: null, animation: null, highlight_color: null, uppercase: null,
    },
    segments: [
      {
        id: "c1", start_ms: 0, end_ms: 2000, text: "BRO WHAT ARE YOU DOING",
        words: [
          { w: "BRO", s: 0, e: 300, emph: true, p: null },
          { w: "WHAT", s: 350, e: 600, emph: false, p: null },
          { w: "ARE", s: 650, e: 800, emph: false, p: null },
          { w: "YOU", s: 850, e: 1000, emph: false, p: null },
          { w: "DOING", s: 1050, e: 1500, emph: false, p: null },
        ],
        speaker_player_id: null, uncertain: false,
      },
      { id: "c2", start_ms: 2000, end_ms: 4000, text: "he's one shot push him", words: [], speaker_player_id: null, uncertain: false },
    ],
    transcript_track_ids: [],
    language: null,
    speaker_labels: true,
  },
  narration: null,
  roster: { match_id: null, players: [] },
  privacy: { hide_non_friends: false, mode: "rename" },
  overlays: [],
  hooks: { cold_open: null, freeze_frames: [], replays: [], speed_ramps: [], loop_ending: { enabled: false, crossfade_ms: 400 }, flash_ms: 120 },
  variants: [],
  title_bar: { text: null, style: "default" },
  branding: { logo_asset_id: null, logo_path: null, position: "top_right", opacity: 0.8, size_px: 140, handle: null },
  profanity: { mask_text: false, bleep: "off", extra_words: [] },
  publish: { title: null, description: null, tags: null, cover_ms: null },
  transition: { style: "cut", duration_ms: 260, sfx_asset_id: null, sfx_gain_db: -6 },
  meme_defaults: { enter: "pop", motion: "none", scale: 0.6 },
  intro: { style: "none", duration_ms: 1800, text: null },
  outro: { style: "none", duration_ms: 2000, text: "Follow for more" },
};
