import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { RunDetail, RunEvent } from "../types";

/** A run only carries a result once it completed; before that the API reports null or an empty object. */
export function resultOf<T extends object>(run: RunDetail | null): T | null {
  if (!run || run.status !== "completed" || !run.result) return null;
  return Object.keys(run.result).length > 0 ? (run.result as T) : null;
}

/** Loads a run and follows its event stream while it is queued or running. */
export function useRun(runId: string | null | undefined) {
  const [run, setRun] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const lastSeq = useRef(0);

  useEffect(() => {
    if (!runId) {
      setRun(null);
      setEvents([]);
      return;
    }
    let cancelled = false;
    let timer: number | undefined;
    lastSeq.current = 0;
    setRun(null);
    setEvents([]);
    setError(null);

    const schedule = (fn: () => void, delay: number) => {
      timer = window.setTimeout(() => {
        if (!cancelled) fn();
      }, delay);
    };

    const finish = async () => {
      try {
        const detail = await api.run(runId);
        if (!cancelled) {
          setRun(detail);
          setEvents(detail.events);
        }
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "加载失败");
      }
    };

    const poll = async () => {
      try {
        const update = await api.runEvents(runId, lastSeq.current);
        if (cancelled) return;
        if (update.events.length) {
          lastSeq.current = update.events[update.events.length - 1].seq;
          setEvents((list) => [...list, ...update.events]);
        }
        if (update.status === "queued" || update.status === "running") schedule(poll, 1500);
        else void finish();
      } catch (cause) {
        if (cancelled) return;
        setError(cause instanceof Error ? cause.message : "加载失败");
        schedule(poll, 4000);
      }
    };

    void (async () => {
      try {
        const detail = await api.run(runId);
        if (cancelled) return;
        setRun(detail);
        setEvents(detail.events);
        lastSeq.current = detail.events.length ? detail.events[detail.events.length - 1].seq : 0;
        if (detail.status === "queued" || detail.status === "running") schedule(poll, 1500);
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "加载失败");
      }
    })();

    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [runId, reloadKey]);

  const refresh = () => setReloadKey((key) => key + 1);

  return { run, events, error, refresh };
}
