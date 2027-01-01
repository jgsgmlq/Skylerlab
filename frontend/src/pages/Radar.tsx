import { Fragment, useLayoutEffect, useRef } from "react";
import { api } from "../api";
import { ItemList } from "../components/ItemCard";
import { ProposalList } from "../components/Leads";
import { Markdown } from "../components/Markdown";
import { PageHero } from "../components/PageHero";
import { Timeline } from "../components/Timeline";
import { Badge, Banner, Btn, Empty, Panel, Segmented, Skeleton, StatusBadge } from "../components/ui";
import { fmtClock, fmtDate, labels, tokenBreakdown } from "../format";
import { useReveal } from "../motion/useReveal";
import { navigate, usePageRoute } from "../router";
import { useApp } from "../store";
import { DailyRadar } from "./RadarDaily";
import type { Item } from "../types";
import { HISTORY_FOLD, HistoryRows, briefCounts, useRadarData } from "./radarShared";

/** 热点雷达: the daily brief as an article, or the scans of the tracked questions with their digests. */
export function Radar() {
  const route = usePageRoute();
  return route.query.get("scope") === "agent" ? <DigRadar /> : <DailyRadar />;
}

/** Agent 深挖: the scans on the left, the open one's digest on the right. The digest carries on from the scan before. */
function DigRadar() {
  const { run } = useApp();
  const data = useRadarData("agent");
  const { runId, setRunId, detail, events, error, history, showAll, setShowAll, visibleHistory, items, showProcess, setShowProcess, result, daily, running, cost } = data;
  const scope = useRef<HTMLElement>(null);
  const aside = useRef<HTMLDivElement>(null);
  useReveal(scope, [detail, history, items, data.picks]);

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

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="02"
        en="Radar"
        title="热点雷达"
        subtitle="Radar"
        line="盯住几个技术问题，每深挖一次写一份带引用的要点。"
        action={
          <Btn variant="primary" size="large" icon="agents" onClick={() => navigate("/agent")}>
            跟踪问题
          </Btn>
        }
        scene="radar"
      />

      <div className="page-inner">
        <div className="toolbar" data-reveal>
          <Segmented value="agent" options={[{ value: "industry", label: "每日简报" }, { value: "agent", label: "Agent 深挖" }]} onChange={() => navigate("/radar")} />
          <span className="toolbar-note small muted">在「Agent 研究雷达」里对跟踪问题点深挖。</span>
        </div>

        <div className="grid12 work">
          <div className="col-5 scan-rail">
            <div className="sticky-col scan-col" ref={aside}>
              <Panel
                title="深挖记录"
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
                    还没有深挖记录。在「Agent 研究雷达」里对一个跟踪问题点深挖。
                  </p>
                ) : (
                  <HistoryRows history={visibleHistory} runId={runId} onPick={setRunId} />
                )}
              </Panel>
            </div>
          </div>

          <div className="col-7 col-push stack-lg">
            {!runId && history.length === 0 && (
              <Empty title="还没有深挖记录">深挖从一个跟踪问题出发，读全文、核对说法，写成一份带引用的要点。</Empty>
            )}
            {runId && !detail && !error && <Skeleton title lines={4} />}
            {error && <Banner tone="danger">{error}</Banner>}
            {detail && (
              <>
                <Panel
                  title={detail.trigger === "scheduled" ? `${fmtDate(detail.created_at)} 的简报` : detail.question}
                  idx="简报"
                  id="radar-brief"
                  hint={[
                    detail.trigger === "scheduled" ? "" : `${fmtDate(detail.created_at, true)} 发起`,
                    detail.trigger === "scheduled" ? "" : labels.timeRange[detail.time_range],
                    detail.trigger === "scheduled" ? "" : `深度 ${labels.depth[detail.depth] ?? detail.depth}`,
                    detail.previous && !daily && detail.delta
                      ? `较 ${fmtDate(detail.previous.finished_at)} 那期新写 ${detail.delta.new} 条` +
                        (detail.delta.again ? `，延续 ${detail.delta.again} 条` : "")
                      : "",
                    daily && briefCounts(daily.counts),
                    detail.trigger === "scheduled" && detail.scheduled_for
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
                        <span className="spinner" /> {daily || detail.trigger === "scheduled" ? "AI 正在收集、判断和分析…" : "AI 正在检索和阅读…"}
                      </div>
                      <Timeline events={events} running={running} />
                    </div>
                  )}
                  {detail.status === "completed" && result && (
                    <div className="stack" style={{ gap: 18 }}>
                      <div className="brief">
                        <Markdown text={result.digest} sources={result.sources} />
                      </div>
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

                {detail.status === "completed" && result && result.highlights.length > 0 && (
                  <Panel title={result.mode === "demo" ? "值得先看的条目" : "AI 挑出的重点"} hint={result.mode === "demo" ? "演示模式下按来源类型选取" : "每条附一句入选理由"} idx="01" reveal flush>
                    <ItemList
                      items={result.highlights
                        .map((highlight) => data.picks.find((item) => item.id === highlight.item_id))
                        .filter((item): item is Item => Boolean(item))}
                      onChanged={data.pickChanged}
                      reasons={Object.fromEntries(result.highlights.map((highlight) => [highlight.item_id, highlight.why]))}
                    />
                  </Panel>
                )}

                {detail.status === "completed" && result && result.proposals.length > 0 && (
                  <Panel title="AI 提出的建议" hint="只是建议，由你决定是否跟进" idx="02" reveal flush>
                    <ProposalList proposals={result.proposals} onChanged={() => void data.refresh()} />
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
                    <ItemList items={items} onChanged={data.pickChanged} />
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
