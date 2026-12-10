import { useCallback, useEffect, useRef, useState } from "react";
import type { Composition } from "@studio/composition";
import { api, ApiError } from "../api";

type SaveState = "idle" | "dirty" | "saving" | "saved" | "error";

/** Local editable copy of project.json with debounced validated saves (PUT). */
export function useComposition(projectId: string) {
  const [comp, setComp] = useState<Composition | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [state, setState] = useState<SaveState>("idle");
  const [errors, setErrors] = useState<string[]>([]);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef<Composition | null>(null);

  useEffect(() => {
    api
      .get<Composition>(`/projects/${projectId}/composition`)
      .then((c) => setComp(c))
      .catch(() => setComp(null))
      .finally(() => setLoaded(true));
  }, [projectId]);

  const save = useCallback(
    async (c: Composition) => {
      setState("saving");
      try {
        const saved = await api.put<Composition>(`/projects/${projectId}/composition`, c);
        if (latest.current === c) setComp(saved);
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

  /** Apply an edit; saves 600 ms after the last change. */
  const update = useCallback(
    (fn: (c: Composition) => Composition) => {
      setComp((prev) => {
        if (!prev) return prev;
        const next = fn(structuredClone(prev));
        latest.current = next;
        setState("dirty");
        if (timer.current) clearTimeout(timer.current);
        timer.current = setTimeout(() => save(next), 600);
        return next;
      });
    },
    [save],
  );

  const replace = (c: Composition) => {
    latest.current = c;
    setComp(c);
    setState("saved");
  };

  const flush = useCallback(async () => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
      if (latest.current) await save(latest.current);
    }
  }, [save]);

  return { comp, loaded, state, errors, update, replace, flush };
}
