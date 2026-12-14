// Where the dual-POV name tags go (phase B). Pure: the DualDecor overlay draws them and the
// pre-render QA checks them. Tags sit next to the seam (top/bottom) so they stay clear of
// YouTube's top bar and title area; in PiP the inset's tag goes under (or above) the inset.
import { dualTopHeight, pipInsetRect } from "./layout.ts";
import type { DualPov } from "./types.generated";

export const LABEL_H = 68;
const MARGIN = 24;

export interface LabelSlot { which: "main" | "second"; x: number; y: number }

/** `second`: the teammate POV's (cleaned) size, needed for the PiP inset's position. */
export function povLabelSlots(d: DualPov, second: { w: number; h: number } | null): LabelSlot[] {
  if (!d.labels?.enabled) return [];
  const [first, other]: ["main" | "second", "main" | "second"] = d.swap ? ["second", "main"] : ["main", "second"];
  if (d.arrangement === "top_bottom") {
    const top = dualTopHeight(d.split);
    const half = Math.ceil(d.separator_px / 2);
    return [
      { which: first, x: 40, y: top - half - MARGIN - LABEL_H },
      { which: other, x: 40, y: top + half + MARGIN },
    ];
  }
  const out: LabelSlot[] = [{ which: first, x: 40, y: 220 }];
  if (second) {
    const { rect } = pipInsetRect(d.pip, second.w, second.h);
    const below = rect.y + rect.h + 12;
    out.push({ which: other, x: rect.x, y: below + LABEL_H <= 1920 - 380 ? below : rect.y - 12 - LABEL_H });
  }
  return out;
}
