"""Gameplay understanding (phase F): observations with evidence and confidence, never claims.

- `hud_text`: pure parsers for VALORANT's on-screen text (round banners, spike, defusing /
  planting, killfeed rows, minimap callouts, health) as read by OCR.
- `events`: readings over time -> observations (merge, confidence); scene cuts.
- `scan`: one streamed decode of a recording; each HUD region is OCR'd only when its pixels
  changed (event-driven sampling).
"""
