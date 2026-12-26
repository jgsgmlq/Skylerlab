import { useEffect, useRef } from "react";
import { relative } from "../format";
import type { RunEvent } from "../types";

interface ProviderState {
  ok: boolean;
  count?: number;
  error?: string;
}

function providerChips(event: RunEvent): [string, ProviderState][] | null {
  const providers = event.data?.providers;
  if (!providers || typeof providers !== "object") return null;
  return Object.entries(providers as Record<string, ProviderState>);
}

/** What the run did, in order: searches, pages read, findings, warnings. */
export function Timeline({ events, running }: { events: RunEvent[]; running: boolean }) {
  const end = useRef<HTMLDivElement | null>(null);
  const follow = useRef({ on: false, y: 0, height: 0 });

  // The newest event is followed only from the end of the log, never from wherever the page was opened:
  // a reader who came for the form or the scan history stays where they are. Following ends as soon as
  // the reader scrolls up, away from the end.
  useEffect(() => {
    const state = follow.current;
    const last = end.current;
    if (!running || last === null) {
      state.on = false;
      state.height = 0;
      return;
    }
    const box = last.getBoundingClientRect();
    const height = last.parentElement?.scrollHeight ?? 0;
    const grew = Math.max(0, height - state.height); // what the new events added below the end
    const before = box.top - grew; // where the end was before they arrived
    const wentUp = window.scrollY < state.y - 4;
    if (state.on && (wentUp || box.bottom < 0 || box.top > window.innerHeight + grew + 40)) state.on = false;
    // Not on the first batch: a log that arrives with the page is read from where the reader is.
    if (!state.on && state.height > 0 && !wentUp && before < window.innerHeight && before > 0) state.on = true;
    if (state.on) last.scrollIntoView({ block: "nearest" });
    state.y = window.scrollY;
    state.height = height;
  }, [events.length, running]);

  if (!events.length) return <p className="small muted timeline-empty">还没有活动记录。</p>;

  return (
    <div className={`timeline ${running ? "running" : ""}`}>
      {events.map((event) => {
        const chips = event.kind === "search" ? providerChips(event) : null;
        return (
          <div key={event.seq} className={`timeline-event ${event.kind}`}>
            <i className="tl-node" />
            <div>
              <span className="tl-msg">{event.message}</span>
              <span className="when mono">{relative(event.created_at)}</span>
              {chips && chips.length > 0 && (
                <div className="row small muted" style={{ gap: 6, marginTop: 4 }}>
                  {chips.map(([name, state]) => (
                    <span key={name} className={`badge ${state.ok ? "" : "warn"}`} title={state.error}>
                      {name}
                      {state.ok ? ` ${state.count ?? 0}` : " 失败"}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>
        );
      })}
      <div ref={end} />
    </div>
  );
}
