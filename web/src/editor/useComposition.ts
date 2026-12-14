import { useCallback, useEffect, useRef, useState } from "react";
import type { Composition } from "@studio/composition";
import { api, ApiError } from "../api";
import { empty, record, redo as redoH, undo as undoH, type History } from "./history";

type SaveState = "idle" | "dirty" | "saving" | "saved" | "error";

/** Local editable copy of project.json with debounced validated saves (PUT). */
export function useComposition(projectId: string) {
  const [comp, setComp] = useState<Composition | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [state, setState] = useState<SaveState>("idle");
  const [errors, setErrors] = useState<string[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef<Composition | null>(null);
  const hist = useRef<History<Composition>>(empty());
  const [histLen, setHistLen] = useState({ undo: 0, redo: 0 });
  const syncHist = () => setHistLen({ undo: hist.current.past.length, redo: hist.current.future.length });

  useEffect(() => {
    hist.current = empty();
    syncHist();
    api
      .get<Composition>(`/projects/${projectId}/composition`)
      .then((c) => {
        latest.current = c;
        setComp(c);
      })
      .catch(() => setComp(null))
      .finally(() => setLoaded(true));
  }, [projectId]);

  const save = useCallback(
    async (c: Composition) => {
      setState("saving");
      try {
        const saved = await api.put<Composition>(`/projects/${projectId}/composition`, c);
        if (latest.current === c) {
          latest.current = saved;
          setComp(saved);
        }
        setErrors([]);
        setState("saved");
      } catch (e) {
        setState("error");
        if (e instanceof ApiError) {
          try {
            const detail = JSON.parse(e.message) as { loc: unknown[]; msg: string }[];
            setErrors(detail.map((d) => `${d.loc.join(".")}: ${d.msg}`));
          } catch {
            setErrors([e.message]);
          }
        }
      }
    },
    [projectId],
  );

  const schedule = useCallback((next: Composition) => {
    latest.current = next;
    setComp(next);
    setState("dirty");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => save(next), 600);
  }, [save]);

  /** Apply an edit (undoable; quick successive edits are one step); saves 600 ms after the last
   * change. History is recorded here, not in a setState updater (StrictMode runs those twice). */
  const update = useCallback(
    (fn: (c: Composition) => Composition) => {
      const prev = latest.current;
      if (!prev) return;
      const next = fn(structuredClone(prev));
      hist.current = record(hist.current, prev, Date.now());
      syncHist();
      schedule(next);
    },
    [schedule],
  );

  /** A server-made composition (AI edit accepted, brand kit, new clip): already saved; undoable. */
  const replace = (c: Composition) => {
    if (latest.current) {
      hist.current = record(hist.current, latest.current, Date.now(), false);
      syncHist();
    }
    latest.current = c;
    setComp(c);
    setState("saved");
  };

  const step = (fn: typeof undoH) => {
    if (!latest.current) return;
    const r = fn(hist.current, latest.current);
    if (!r) return;
    hist.current = r.h;
    syncHist();
    schedule(r.state);
  };
  const undo = () => step(undoH);
  const redo = () => step(redoH);

  const flush = useCallback(async () => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
      if (latest.current) await save(latest.current);
    }
  }, [save]);

  return { comp, loaded, state, errors, update, replace, flush, undo, redo, canUndo: histLen.undo > 0, canRedo: histLen.redo > 0 };
}
