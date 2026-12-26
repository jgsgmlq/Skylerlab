import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { ItemList } from "../components/ItemCard";
import { ProposalList } from "../components/Leads";
import { Markdown } from "../components/Markdown";
import { PageHero } from "../components/PageHero";
import { Timeline } from "../components/Timeline";
import { Badge, Banner, Btn, Empty, Panel, Segmented, Skeleton, StatusBadge } from "../components/ui";
import { fmtClock, fmtDate, fmtTokens, labels, relative, tokenBreakdown } from "../format";
import { prefersReducedMotion } from "../lib/gsap";
import { useReveal } from "../motion/useReveal";
import { resultOf, useRun } from "../hooks/useRun";
import { navigate, usePageRoute, useSearchParam } from "../router";
import { useApp } from "../store";
import type { DailyBrief, Item, RadarResult, Run, SourceRef } from "../types";

// Scans shown in the history column until 全部 is opened.
const HISTORY_FOLD = 8;
// The lines of the daily brief, by what they are about, in the order the page lists them.
const GROUPS: [string, string][] = [
  ["card_new", "新卡"],
  ["case", "实践案例"],
  ["card_updated", "更新"],
  ["stale", "已过时"],
  ["doc", "成稿"],
];

/** What the daily brief counted, as it reads in the head of the brief and on a row of the history. */
function briefCounts(counts: DailyBrief["counts"]): string {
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
function briefCountsShort(counts: DailyBrief["counts"]): string {
  const parts = [
    counts.card_new && `${counts.card_new} 新卡`,
    counts.card_updated && `${counts.card_updated} 更新`,
    counts.case && `${counts.case} 案例`,
    counts.stale && `${counts.stale} 过时`,
    counts.doc && `${counts.doc} 成稿`,
  ].filter(Boolean);
  return parts.length ? parts.join(" · ") : "知识树无变化";
}

function DailyBriefView({ brief, sources }: { brief: DailyBrief; sources: SourceRef[] }) {
  return (
    <div className="daily">
      <section>
        <h3 className="daily-head">知识树</h3>
        {brief.lines.length === 0 ? (
          <p className="secondary daily-quiet">这一期知识树没有变化：收进来的都不是一手文章在讲搭建或测评。</p>
        ) : (
          GROUPS.filter(([kind]) => brief.lines.some((line) => line.kind === kind)).map(([kind, label]) => (
            <div className="daily-group" key={kind}>
              <div className="daily-group-head mono">{label}</div>
              <ul className="daily-lines">
                {brief.lines
                  .filter((line) => line.kind === kind)
                  .map((line) => (
                    <li className={`daily-line ${kind}`} key={`${line.card?.id ?? ""}${line.case?.id ?? ""}${line.point?.id ?? ""}${line.doc?.id ?? ""}`}>
                      <Markdown text={line.text} sources={sources} />
                      {/* The conclusion has the whole width; what it is about follows on a line of its own. */}
                      {(line.card || line.case || line.doc) && (
                        <div className="daily-by">
                          {line.doc && (
                            <a className="daily-chip" href={`#/doc/${line.doc.id}`}>
                              打开成稿
                            </a>
                          )}
                          {line.card && (
                            <a className="daily-chip" href={`#/card/${line.card.id}`} title={line.card.path.join(" › ")}>
                              {line.card.name}
                            </a>
                          )}
                          {line.case && <a className="daily-chip" href={`#/case/${line.case.id}`}>{line.case.team || "案例"}</a>}
                          <span className="daily-where small muted">
                            {line.case ? line.case.title : line.card?.path.slice(-2).join(" › ")}
                          </span>
                        </div>
                      )}
                    </li>
                  ))}
              </ul>
            </div>
          ))
        )}
      </section>
      {brief.background.length > 0 && (
        <section>
          <h3 className="daily-head">背景</h3>
          <ul className="daily-bg-list">
            {brief.background.map((item) => (
              <li key={item.id}>
                <a href={`#/item/${item.id}`}>{item.title}</a>
                <span className="mono small muted">
                  {[item.publisher_name ?? item.source_name, relative(item.published_at) || "日期不详"].filter(Boolean).join(" · ")}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** The most recent scan that finished; when none did, the most recent one, to say why it failed. */
function latestIssue(runs: Run[]): Run {
  return runs.find((entry) => entry.status === "completed") ?? runs[0];
}

export function Radar() {
  const { run, status } = useApp();
  const route = usePageRoute();
  const scope = useRef<HTMLElement>(null);
  const aside = useRef<HTMLDivElement>(null);
  const radar = route.query.get("scope") === "agent" ? "agent" : "industry";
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
  useReveal(scope, [detail, history, items, picks]);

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

  const toBrief = () => {
    if (!runId && history.length) setRunId(latestIssue(history).id);
    document.getElementById("radar-brief")?.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  };

  const pickChanged = (item: Item) => {
    setPicks((list) => list.map((entry) => (entry.id === item.id ? item : entry)));
    setItems((list) => list.map((entry) => (entry.id === item.id ? item : entry)));
  };

  // The history column is sticky and is never clipped by an inner scrollbar. --col-h is its height: when the
  // column is taller than the viewport, it sticks by its bottom edge instead.
  useLayoutEffect(() => {
    const node = aside.current;
    if (!node) return;
    const fit = () => node.style.setProperty("--col-h", `${node.offsetHeight}px`);
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  // Until 全部 is opened, the column shows the latest scans and keeps the open one among them, however old it is.
  const visibleHistory = useMemo(() => {
    if (showAll || !runId) return history;
    const latest = history.slice(0, HISTORY_FOLD);
    const open = history.find((entry) => entry.id === runId);
    return open && !latest.includes(open) ? [open, ...latest] : latest;
  }, [history, runId, showAll]);
  // What the scan's model calls used; empty until it has ended, and always in demo mode.
  const cost = fmtTokens(detail);
  const demo = status?.demo_mode ?? false;
  const scheduled = detail?.trigger === "scheduled";

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="02"
        en="Radar"
        title="热点雷达"
        subtitle="Radar"
        // The line breaks between the two halves, never inside 一手文章.
        line={
          radar === "industry" ? (
            <>
              每天自动扫描一次：先把资料收进来，判断、分析，
              <br />
              一手文章里的知识点进知识树，再按树上的变化写一份简报。
            </>
          ) : (
            "盯住几个技术问题，每深挖一次写一份带引用的要点。"
          )
        }
        action={
          radar === "industry" ? (
            <Btn variant="primary" size="large" icon="arrow" onClick={toBrief}>
              看最新一期
            </Btn>
          ) : (
            <Btn variant="primary" size="large" icon="agents" onClick={() => navigate("/agent")}>
              跟踪问题
            </Btn>
          )
        }
        scene="radar"
      />

      <div className="page-inner">
        <div className="toolbar" data-reveal>
          <Segmented value={radar} options={[{ value: "industry", label: "每日简报" }, { value: "agent", label: "Agent 深挖" }]} onChange={(next) => navigate(next === "agent" ? "/radar?scope=agent" : "/radar")} />
          {radar === "industry" ? (
            <span className="toolbar-note small muted">
              {status?.auto_scan
                ? `每天 ${status.daily_scan_by ?? "07:00"} 前跑完${demo ? "；演示模式下简报由程序按规则列出" : ""}。`
                : "每日扫描在偏好设置里是关着的。"}
            </span>
          ) : (
            <span className="toolbar-note small muted">在「Agent 研究雷达」里对跟踪问题点深挖。</span>
          )}
        </div>

        <div className="grid12 work">
          <div className="col-5 scan-rail">
            <div className="sticky-col scan-col" ref={aside}>
              <Panel
                title={radar === "industry" ? "每一期" : "深挖记录"}
                idx="A"
                reveal
                flush
                className="history"
                actions={
                  history.length > HISTORY_FOLD && (
                    <Btn size="small" variant="ghost" aria-expanded={showAll} onClick={() => setShowAll((value) => !value)}>
                      {showAll ? "收起" : `全部 ${history.length} 次`}
                    </Btn>
                  )
                }
              >
                {history.length === 0 ? (
                  <p className="small secondary" style={{ padding: "14px 30px 18px" }}>
                    {radar === "industry"
                      ? status?.auto_scan
                        ? "还没有扫描记录。第一次每日扫描跑完后，这里就是当天的简报。"
                        : "还没有扫描记录。打开每日扫描后，每天会在这里留下一份简报。"
                      : "还没有深挖记录。在「Agent 研究雷达」里对一个跟踪问题点深挖。"}
                  </p>
                ) : (
                  <div className="run-list history-list">
                    {visibleHistory.map((entry) => (
                      <button key={entry.id} type="button" className={`run-row ${entry.id === runId ? "active" : ""}`} onClick={() => setRunId(entry.id)}>
                        <span className={`run-dot ${entry.status}`} />
                        {/* A daily issue is named by its day, which stays whole; a scan by hand keeps its question. */}
                        <span className={`q ${entry.trigger === "scheduled" ? "date" : ""}`} title={entry.question}>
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
                )}
              </Panel>
            </div>
          </div>

          <div className="col-7 col-push stack-lg">
            {!runId && history.length === 0 && (
              <Empty title={radar === "industry" ? "还没有简报" : "还没有深挖记录"}>
                {radar === "industry" ? "资料由每日扫描收进来，简报写的是知识树这一期多了什么。" : "深挖从一个跟踪问题出发，读全文、核对说法，写成一份带引用的要点。"}
              </Empty>
            )}
            {runId && !detail && !error && <Skeleton title lines={4} />}
            {error && <Banner tone="danger">{error}</Banner>}
            {detail && (
              <>
                <Panel
                  title={scheduled ? `${fmtDate(detail.created_at)} 的简报` : detail.question}
                  idx="简报"
                  id="radar-brief"
                  hint={[
                    scheduled ? "" : `${fmtDate(detail.created_at, true)} 发起`,
                    scheduled ? "" : labels.timeRange[detail.time_range],
                    scheduled ? "" : `深度 ${labels.depth[detail.depth] ?? detail.depth}`,
                    detail.previous && !daily && detail.delta
                      ? `较 ${fmtDate(detail.previous.finished_at)} 那期新写 ${detail.delta.new} 条` +
                        (detail.delta.again ? `，延续 ${detail.delta.again} 条` : "")
                      : "",
                    daily && briefCounts(daily.counts),
                    scheduled && detail.scheduled_for
                      ? detail.late_minutes
                        ? `原定 ${fmtClock(detail.scheduled_for)} 开始，${fmtClock(detail.started_at)} 才开始`
                        : `${fmtClock(detail.scheduled_for)} 开始`
                      : "",
                    cost,
                  ]
                    .filter(Boolean)
                    // Each part stays whole, and its separator stays at the end of the line it leaves.
                    .map((part, index, parts) => (
                      <Fragment key={part}>
                        <span title={part === cost ? tokenBreakdown(detail) : undefined}>{part}</span>
                        {index < parts.length - 1 && " · "}
                      </Fragment>
                    ))}
                  reveal
                  actions={
                    <>
                      {detail.mode === "demo" && <Badge tone="warn">演示模式</Badge>}
                      <StatusBadge status={detail.status} />
                      {running && (
                        <Btn size="small" onClick={() => void run(() => api.cancelRun(detail.id))}>
                          取消
                        </Btn>
                      )}
                    </>
                  }
                >
                  {detail.status === "failed" && <Banner tone="danger">扫描失败：{detail.error}</Banner>}
                  {detail.status === "cancelled" && <Banner tone="warn">这次扫描已取消，已收录的资料保留在知识库中。</Banner>}
                  {running && (
                    <div className="stack" style={{ gap: 14 }}>
                      <div className="row running-line">
                        <span className="spinner" /> {daily || scheduled ? "AI 正在收集、判断和分析…" : "AI 正在检索和阅读…"}
                      </div>
                      <Timeline events={events} running={running} />
                    </div>
                  )}
                  {detail.status === "completed" && result && (
                    <div className="stack" style={{ gap: 18 }}>
                      {daily ? (
                        <DailyBriefView brief={daily} sources={result.sources} />
                      ) : (
                        <div className="brief">
                          <Markdown text={result.digest} sources={result.sources} />
                        </div>
                      )}
                      {result.gaps && (
                        <p className="small secondary gaps">
                          <strong>未覆盖或未验证：</strong>
                          {result.gaps}
                        </p>
                      )}
                      <div className="run-stats mono">
                        收录 {detail.stats.items as number} · 分析 {detail.stats.analyzed as number} · 搜索 {(detail.stats.searches as number) ?? 0} 次 · 阅读全文 {(detail.stats.fulltext_reads as number) ?? 0} 次
                        {typeof detail.stats.items === "number" && typeof detail.stats.analyzed === "number" && detail.stats.items > detail.stats.analyzed && " · 未分析的条目可以在知识库里按需分析"}
                      </div>
                      <details open={showProcess} onToggle={(event) => setShowProcess((event.target as HTMLDetailsElement).open)} className="process">
                        <summary className="mono">查看检索过程（{events.length} 条记录）</summary>
                        <div style={{ marginTop: 12 }}>
                          <Timeline events={events} running={false} />
                        </div>
                      </details>
                    </div>
                  )}
                </Panel>

                {detail.status === "completed" && result && !daily && result.highlights.length > 0 && (
                  <Panel title={result.mode === "demo" ? "值得先看的条目" : "AI 挑出的重点"} hint={result.mode === "demo" ? "演示模式下按来源类型选取" : "每条附一句入选理由"} idx="01" reveal flush>
                    <ItemList
                      items={result.highlights.map((highlight) => picks.find((item) => item.id === highlight.item_id)).filter((item): item is Item => Boolean(item))}
                      onChanged={pickChanged}
                      reasons={Object.fromEntries(result.highlights.map((highlight) => [highlight.item_id, highlight.why]))}
                    />
                  </Panel>
                )}

                {detail.status === "completed" && result && result.proposals.length > 0 && (
                  <Panel title="AI 提出的建议" hint="只是建议，由你决定是否跟进" idx="02" reveal flush>
                    <ProposalList proposals={result.proposals} onChanged={() => void refresh()} />
                  </Panel>
                )}

                {detail.status === "completed" && result && items.length > 0 && (
                  <Panel
                    title="本次收录的条目"
                    idx="03"
                    reveal
                    flush
                    hint={
                      items.length < result.sources.length
                        ? `共 ${result.sources.length} 条已存入知识库，这里显示前 ${items.length} 条，其余可在知识库中查看`
                        : `${items.length} 条，已存入知识库`
                    }
                  >
                    <ItemList items={items} onChanged={(item) => setItems((list) => list.map((entry) => (entry.id === item.id ? item : entry)))} />
                  </Panel>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </main>
  );
}
