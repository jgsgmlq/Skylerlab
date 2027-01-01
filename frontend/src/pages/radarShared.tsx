import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { fmtDate, fmtTokens, relative, tokenBreakdown } from "../format";
import { resultOf, useRun } from "../hooks/useRun";
import { useSearchParam } from "../router";
import { useApp } from "../store";
import type { DailyBrief, Item, RadarResult, Run } from "../types";

export type RadarScope = "industry" | "agent";

// Scans shown in the list of issues until 全部 is opened.
export const HISTORY_FOLD = 8;

/** What the daily brief counted, as it reads in the head of the brief and on a row of the history. */
export function briefCounts(counts: DailyBrief["counts"]): string {
  const parts = [
    counts.card_new && `新增 ${counts.card_new} 张卡片`,
    counts.card_updated && `更新 ${counts.card_updated} 张卡片`,
    counts.case && `记下 ${counts.case} 个实践案例`,
    counts.stale && `${counts.stale} 条标为过时`,
    counts.doc && `读入 ${counts.doc} 篇成稿`,
  ].filter(Boolean);
  if (!parts.length) return counts.background ? `知识树没有变化，背景 ${counts.background} 条` : "知识树没有变化";
  return [...parts, counts.background && `背景 ${counts.background} 条`].filter(Boolean).join("，");
}

/** The same counts as they fit on a row of the history. */
export function briefCountsShort(counts: DailyBrief["counts"]): string {
  const parts = [
    counts.card_new && `${counts.card_new} 新卡`,
    counts.card_updated && `${counts.card_updated} 更新`,
    counts.case && `${counts.case} 案例`,
    counts.stale && `${counts.stale} 过时`,
    counts.doc && `${counts.doc} 成稿`,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "知识树无变化";
}

/** The most recent scan that finished; when none did, the most recent one, to say why it failed. */
export function latestIssue(runs: Run[]): Run {
  return runs.find((entry) => entry.status === "completed") ?? runs[0];
}

/** One row per scan, newest first. A daily issue is named by its day, a scan of a tracked question by the question. */
export function HistoryRows({ history, runId, onPick }: { history: Run[]; runId: string | null; onPick: (id: string) => void }) {
  return (
    <div className="run-list history-list">
      {history.map((entry) => (
        <button key={entry.id} type="button" className={`run-row ${entry.id === runId ? "active" : ""}`} onClick={() => onPick(entry.id)}>
          <span className={`run-dot ${entry.status}`} />
          {/* The day stays whole; a scan by hand keeps its question. */}
          <span className={`q ${entry.trigger === "scheduled" ? "date" : ""}`} title={entry.headline ?? entry.question}>
            {entry.trigger === "scheduled" ? fmtDate(entry.created_at) : entry.question}
          </span>
          {entry.status === "failed" && <span className="small muted run-tokens">未完成</span>}
          {entry.status === "completed" && entry.brief && (
            <span className="small muted run-counts" title={briefCounts(entry.brief)}>
              {briefCountsShort(entry.brief)}
            </span>
          )}
          {fmtTokens(entry) && (
            <span className="mono small muted run-tokens" title={tokenBreakdown(entry)}>
              {fmtTokens(entry)}
            </span>
          )}
          <span className="mono small muted">{relative(entry.created_at)}</span>
        </button>
      ))}
    </div>
  );
}

/** What both radar pages read: the scans of one scope, the open one with its events, and the items it collected. */
export function useRadarData(radar: RadarScope) {
  const { run, status } = useApp();
  const [runId, setRunId] = useSearchParam("run");
  const { run: detail, events, error, refresh } = useRun(runId);
  const [history, setHistory] = useState<Run[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [items, setItems] = useState<Item[]>([]);
  const [picks, setPicks] = useState<Item[]>([]); // the highlighted items, asked for by their own ids
  const [showProcess, setShowProcess] = useState(true);

  const result = resultOf<RadarResult>(detail);
  const daily = result?.brief ?? null;
  const running = detail?.status === "queued" || detail?.status === "running";

  useEffect(() => {
    setItems([]);
    setShowProcess(true);
    void (async () => {
      try {
        const runs = (await api.radarRuns(radar)).runs;
        setHistory(runs);
        // Opening the page shows the latest issue: a scan that failed left no brief to read.
        if (!runId && runs.length) setRunId(latestIssue(runs).id);
      } catch {
        /* the run panel reports connection problems on its own */
      }
    })();
    // Only a change of scope reloads the history; the run id is a navigation, not a reload.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [radar]);

  useEffect(() => {
    const collected = result?.sources.map((source) => source.item_id) ?? [];
    // A daily brief has no picks of its own: its lines are the tree's, and they link to the cards.
    const chosen = daily ? [] : (result?.highlights.map((highlight) => highlight.item_id) ?? []);
    if (!collected.length) return;
    // A scan stores more items than one page returns, so a highlight outside that page vanished from the list:
    // the highlights are asked for by their own ids. Both lists are set once both are in, because the page
    // reveals its cards when they appear, and two arrivals would show the first list at once.
    void Promise.allSettled([
      api.items({ ids: collected, page_size: 100 }),
      chosen.length ? api.items({ ids: chosen, page_size: 100 }) : null,
    ]).then(([page, highlights]) => {
      setItems(page.status === "fulfilled" ? page.value.items : []);
      setPicks(highlights.status === "fulfilled" ? (highlights.value?.items ?? []) : []);
    });
  }, [result, daily]);

  // Until 全部 is opened, the list shows the latest scans and keeps the open one among them, however old it is.
  const visibleHistory = useMemo(() => {
    if (showAll || !runId) return history;
    const latest = history.slice(0, HISTORY_FOLD);
    const open = history.find((entry) => entry.id === runId);
    return open && !latest.includes(open) ? [open, ...latest] : latest;
  }, [history, runId, showAll]);

  const pickChanged = (item: Item) => {
    setPicks((list) => list.map((entry) => (entry.id === item.id ? item : entry)));
    setItems((list) => list.map((entry) => (entry.id === item.id ? item : entry)));
  };

  return {
    status,
    run,
    runId,
    setRunId,
    detail,
    events,
    error,
    refresh,
    history,
    showAll,
    setShowAll,
    visibleHistory,
    items,
    setItems,
    picks,
    showProcess,
    setShowProcess,
    result,
    daily,
    running,
    cost: fmtTokens(detail),
    demo: status?.demo_mode ?? false,
    scheduled: detail?.trigger === "scheduled",
    pickChanged,
  };
}
