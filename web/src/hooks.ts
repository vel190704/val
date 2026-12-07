import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Job } from "./api";

/** Poll a job until it finishes. */
export function useJob(jobId: string | null | undefined, onDone?: (j: Job) => void) {
  const [job, setJob] = useState<Job | null>(null);
  const done = useRef(onDone);
  done.current = onDone;
  useEffect(() => {
    if (!jobId) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const j = await api.job(jobId);
        if (!alive) return;
        setJob(j);
        if (j.status === "succeeded" || j.status === "failed" || j.status === "cancelled") {
          done.current?.(j);
          return;
        }
      } catch {
        /* transient; keep polling */
      }
      timer = setTimeout(tick, 700);
    };
    tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [jobId]);
  return job;
}

/** Load async data with a reload() handle. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [n, setN] = useState(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const f = useCallback(fn, deps);
  useEffect(() => {
    let alive = true;
    f().then(
      (d) => alive && (setData(d), setError(null)),
      (e: Error) => alive && setError(e.message),
    );
    return () => {
      alive = false;
    };
  }, [f, n]);
  return { data, error, reload: () => setN((x) => x + 1), setData };
}
