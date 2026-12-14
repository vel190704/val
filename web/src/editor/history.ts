// Undo/redo history for the editor (phase B). Pure, so it's tested without React.
// Edits closer together than MERGE_MS (one slider drag, typing in a field) are one step.

export const MERGE_MS = 700;
export const LIMIT = 100;

export interface History<T> {
  past: T[];
  future: T[];
  lastAt: number; // when the last merged edit happened; 0 = start a new step next time
}

export const empty = <T>(): History<T> => ({ past: [], future: [], lastAt: 0 });

/** `prev` is the state before an edit made at `now`. `merge: false` always starts a new step
 * (a button press, a server-side change). */
export function record<T>(h: History<T>, prev: T, now: number, merge = true): History<T> {
  if (merge && h.lastAt && now - h.lastAt < MERGE_MS && h.past.length) {
    return { past: h.past, future: [], lastAt: now };
  }
  return { past: [...h.past, prev].slice(-LIMIT), future: [], lastAt: merge ? now : 0 };
}

export function undo<T>(h: History<T>, current: T): { h: History<T>; state: T } | null {
  if (!h.past.length) return null;
  const state = h.past[h.past.length - 1]!;
  return { h: { past: h.past.slice(0, -1), future: [current, ...h.future], lastAt: 0 }, state };
}

export function redo<T>(h: History<T>, current: T): { h: History<T>; state: T } | null {
  if (!h.future.length) return null;
  const [state, ...rest] = h.future;
  return { h: { past: [...h.past, current].slice(-LIMIT), future: rest, lastAt: 0 }, state: state! };
}
