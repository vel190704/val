import "@fontsource/montserrat/800.css";
import "@fontsource/montserrat/900.css";
import "@fontsource/anton/400.css";
import { continueRender, delayRender } from "remotion";

let ready: Promise<void> | null = null;

/** Make sure caption fonts are loaded before any frame is captured. */
export function waitForFonts(): void {
  if (typeof document === "undefined") return;
  if (!ready) {
    const handle = delayRender("loading caption fonts");
    ready = Promise.all([
      document.fonts.load('800 72px "Montserrat"'),
      document.fonts.load('900 72px "Montserrat"'),
      document.fonts.load('400 90px "Anton"'),
    ])
      .then(() => undefined)
      .catch(() => undefined)
      .finally(() => continueRender(handle));
  }
}
