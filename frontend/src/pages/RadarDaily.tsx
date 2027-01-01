import { Fragment, useLayoutEffect, useRef, useState } from "react";
import { api } from "../api";
import { ItemList } from "../components/ItemCard";
import { ProposalList } from "../components/Leads";
import { Markdown } from "../components/Markdown";
import { PageHero } from "../components/PageHero";
import { Timeline } from "../components/Timeline";
import { Badge, Banner, Btn, Empty, Panel, Segmented, Skeleton, StatusBadge, statusLabel } from "../components/ui";
import { fmtClock, fmtDate, fmtDateLong, relative, tokenBreakdown } from "../format";
import { prefersReducedMotion } from "../lib/gsap";
import { useReveal } from "../motion/useReveal";
import { navigate } from "../router";
import { useApp } from "../store";
import type { BriefArticle, BriefLine, DailyBrief, Run, SourceRef } from "../types";
import { HISTORY_FOLD, HistoryRows, briefCounts, briefCountsShort, latestIssue, useRadarData } from "./radarShared";

// The lines of the tree, by what they are about, in the order the page lists them.
const GROUPS: [string, string][] = [
  ["card_new", "新卡"],
  ["case", "实践案例"],
  ["card_updated", "更新"],
  ["stale", "已过时"],
  ["doc", "成稿"],
];
// Chinese prose reads at about this many characters a minute; the head of the card says how long the issue takes.
const READING_SPEED = 420;

/** A chip for what a line is about: its card, its case or its 成稿. */
function Target({ line }: { line: BriefLine }) {
  if (line.doc) {
    return (
      <a className="daily-chip" href={`#/doc/${line.doc.id}`} title="打开成稿">
        {line.doc.title}
      </a>
    );
  }
  if (line.card) {
    return (
      <a className="daily-chip" href={`#/card/${line.card.id}`} title={line.card.path.join(" › ")}>
        {line.card.name}
      </a>
    );
  }
  if (line.case) return <a className="daily-chip" href={`#/case/${line.case.id}`}>{line.case.team || "案例"}</a>;
  return null;
}

/** The article inside the brief card: the day's title, its lead, the sections with the cards they draw from, and
 * the day's 背景 at the end. */
function Article({ article, lines, sources }: { article: BriefArticle; lines: Map<string, BriefLine>; sources: SourceRef[] }) {
  return (
    <div className="issue-body">
      {article.title && <h3 className="issue-title">{article.title}</h3>}
      {article.lead && (
        <div className="issue-dek">
          <Markdown text={article.lead} sources={sources} />
        </div>
      )}
      {(article.sections.length > 0 || article.closing) && (
        <div className="issue-parts">
          {article.sections.map((section, index) => {
            const drawn = section.lines
              .flatMap((id) => lines.get(id) ?? [])
              .filter((line) => line.card || line.case || line.doc);
            return (
              <section className="issue-part" key={index}>
                {section.title && <h4 className="issue-h">{section.title}</h4>}
                <Markdown text={section.text} sources={sources} />
                {drawn.length > 0 && (
                  <div className="issue-refs">
                    <span className="mono">文中讲到</span>
                    {drawn.map((line) => (
                      <Target key={line.id} line={line} />
                    ))}
                  </div>
                )}
              </section>
            );
          })}
          {article.closing && (
            <section className="issue-part issue-closing">
              <h4 className="issue-note mono">背景消息</h4>
              <Markdown text={article.closing} sources={sources} />
            </section>
          )}
        </div>
      )}
    </div>
  );
}

/** What the tree gained, one line per change, and the headlines of what came in as 背景. */
function TreeChanges({ brief, sources }: { brief: DailyBrief; sources: SourceRef[] }) {
  return (
    <div className="daily">
      {GROUPS.filter(([kind]) => brief.lines.some((line) => line.kind === kind)).map(([kind, label]) => (
        <div className="daily-group" key={kind}>
          <div className="daily-group-head mono">{label}</div>
          <ul className="daily-lines">
            {brief.lines
              .filter((line) => line.kind === kind)
              .map((line) => (
                <li className={`daily-line ${kind}`} key={line.id ?? `${line.card?.id ?? ""}${line.case?.id ?? ""}${line.point?.id ?? ""}${line.doc?.id ?? ""}`}>
                  <Markdown text={line.text} sources={sources} />
                  {(line.card || line.case || line.doc) && (
                    <div className="daily-by">
                      <Target line={line} />
                      {line.card && <span className="daily-where small muted">{line.card.path.slice(-2).join(" › ")}</span>}
                    </div>
                  )}
                </li>
              ))}
          </ul>
        </div>
      ))}
      {brief.background.length > 0 && (
        <div className="daily-group">
          <div className="daily-group-head mono">背景</div>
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
        </div>
      )}
    </div>
  );
}

/** The other issues: the day and the title of each, in a narrow rail. */
function Rail({ history, runId, showAll, onToggle, onPick }: { history: Run[]; runId: string | null; showAll: boolean; onToggle: () => void; onPick: (id: string) => void }) {
  const stick = useRef<HTMLDivElement>(null);
  // The rail is sticky and is never clipped by an inner scrollbar. --col-h is its height: when it is taller than
  // the viewport, it sticks by its bottom edge instead.
  useLayoutEffect(() => {
    const node = stick.current;
    if (!node) return;
    const fit = () => node.style.setProperty("--col-h", `${node.offsetHeight}px`);
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return (
    <div className="sticky-col issue-stick" ref={stick}>
      <div className="rail-head mono">
        往期
        {history.length > HISTORY_FOLD && (
          <button type="button" className="rail-more" aria-expanded={showAll} onClick={onToggle}>
            {showAll ? "收起" : `全部 ${history.length} 期`}
          </button>
        )}
      </div>
      <ol className="rail-list">
        {history.map((entry) => (
          <li key={entry.id}>
            <button
              type="button"
              className={`rail-row ${entry.id === runId ? "active" : ""}`}
              onClick={() => onPick(entry.id)}
              title={[entry.headline ?? entry.question, entry.brief ? briefCounts(entry.brief) : "", relative(entry.created_at)].filter(Boolean).join("\n")}
            >
              <span className={`run-dot ${entry.status}`} />
              <span className="rail-date">{fmtDate(entry.created_at)}</span>
              <span className="rail-text">
                {entry.status !== "completed"
                  ? statusLabel(entry.status)
                  : (entry.headline ?? (entry.brief ? briefCountsShort(entry.brief) : ""))}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** Said in the brief card when there is no article to read. */
function quietNote(daily: DailyBrief | null, hasArticle: boolean, demo: boolean): string {
  if (!daily) return "这一期没有记下知识树上的变化。";
  if (!hasArticle && !daily.lines.length) return "这一期知识树没有变化：收进来的都不是一手文章在讲搭建或测评。";
  if (!hasArticle) return demo ? "演示模式不写正文，下面是树上的变化。" : "这一期的正文没有写成，下面是树上的变化。";
  return "";
}

/** The daily brief on the page: one card holds the article, a second the tree's changes, then the proposals and
 * the items. The other issues sit in a narrow rail at the right that folds away on a narrower window. */
export function DailyRadar() {
  const data = useRadarData("industry");
  const { run } = useApp();
  const scope = useRef<HTMLElement>(null);
  const [foldOpen, setFoldOpen] = useState(false);
  const { detail, events, error, history, showAll, setShowAll, runId, setRunId, result, daily, running, cost, demo } = data;
  // a finished issue and what its scan left: the article, the lists, the process
  const finished = detail?.status === "completed" ? result : null;
  useReveal(scope, [detail, history, data.items, data.picks]);
  // A pick from the folded list closes it: the reader is back at the brief.
  const pick = (id: string) => {
    setRunId(id);
    setFoldOpen(false);
  };

  const toLatest = () => {
    if (!runId && history.length) setRunId(latestIssue(history).id);
    document.getElementById("radar-brief")?.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  };

  const article = daily?.article ?? null;
  const lines = new Map((daily?.lines ?? []).filter((line): line is BriefLine & { id: string } => Boolean(line.id)).map((line) => [line.id, line]));
  const sources = result?.sources ?? [];
  const quiet = quietNote(daily, Boolean(article), demo);

  // The head of the card says the day, how long the issue takes and what the tree gained.
  const length = [article?.lead ?? "", article?.closing ?? "", ...(article?.sections.map((section) => section.text) ?? [])].join("").length;
  const facts = detail
    ? [
        fmtDateLong(detail.created_at),
        article ? `约 ${Math.max(1, Math.round(length / READING_SPEED))} 分钟读完` : "",
        detail.brief ? briefCounts(detail.brief) : "",
        detail.scheduled_for
          ? detail.late_minutes
            ? `原定 ${fmtClock(detail.scheduled_for)} 开始，${fmtClock(detail.started_at)} 才开始`
            : `${fmtClock(detail.scheduled_for)} 开始`
          : "",
        cost,
      ].filter(Boolean)
    : [];

  return (
    <main className="page-root daily-page" ref={scope}>
      <PageHero
        index="02"
        en="Radar"
        title="热点雷达"
        subtitle="Radar"
        // The line breaks between the two halves, never inside 一手文章.
        line={
          <>
            每天自动扫描一次：先把资料收进来，判断、分析，
            <br />
            一手文章里的知识点进知识树，再按树上的变化写成一篇简报。
          </>
        }
        action={
          <Btn variant="primary" size="large" icon="arrow" onClick={toLatest}>
            看最新一期
          </Btn>
        }
        scene="radar"
      />

      <div className="page-inner">
        <div className="toolbar" data-reveal>
          <Segmented value="industry" options={[{ value: "industry", label: "每日简报" }, { value: "agent", label: "Agent 深挖" }]} onChange={() => navigate("/radar?scope=agent")} />
          <span className="toolbar-note small muted">
            {data.status?.auto_scan
              ? `每天 ${data.status.daily_scan_by ?? "07:00"} 前跑完${demo ? "；演示模式下简报由程序按规则列出" : ""}。`
              : "每日扫描在偏好设置里是关着的。"}
          </span>
        </div>

        <div className="issue">
          <div className="issue-main">
            <details className="issue-fold" open={foldOpen} onToggle={(event) => setFoldOpen(event.currentTarget.open)}>
              <summary className="mono">往期 {history.length} 期</summary>
              <HistoryRows history={data.visibleHistory} runId={runId} onPick={pick} />
              {history.length > HISTORY_FOLD && (
                <button type="button" className="rail-more" aria-expanded={showAll} onClick={() => setShowAll((value) => !value)}>
                  {showAll ? "收起" : `全部 ${history.length} 期`}
                </button>
              )}
            </details>

            {!runId && history.length === 0 && (
              <Empty title="还没有简报">资料由每日扫描收进来，简报是一篇文章，讲知识树这一期多了什么。</Empty>
            )}
            {runId && !detail && !error && <Skeleton title lines={5} />}
            {error && <Banner tone="danger">{error}</Banner>}
            {detail && (
              <Panel
                title="今日简报"
                idx="01"
                id="radar-brief"
                className="issue-card"
                reveal
                // Each fact stays whole, and its separator stays at the end of the line it leaves: a line never opens
                // on a dot.
                hint={facts.map((fact, index) => (
                  <Fragment key={fact}>
                    <span title={fact === cost ? tokenBreakdown(detail) : undefined}>
                      {fact}
                      {index < facts.length - 1 && "\u00a0·"}
                    </span>
                  </Fragment>
                ))}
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
                  <div className="stack issue-waiting">
                    <div className="row running-line">
                      <span className="spinner" /> AI 正在收集、判断和分析…
                    </div>
                    <Timeline events={events} running={running} />
                  </div>
                )}
                {finished && (
                  <>
                    {article && <Article article={article} lines={lines} sources={sources} />}
                    {quiet && <p className="secondary issue-quiet">{quiet}</p>}
                    <footer className="issue-foot">
                      <div className="run-stats mono">
                        收录 {detail.stats.items as number} · 分析 {detail.stats.analyzed as number} · 搜索 {(detail.stats.searches as number) ?? 0} 次 · 阅读全文 {(detail.stats.fulltext_reads as number) ?? 0} 次
                        {typeof detail.stats.items === "number" && typeof detail.stats.analyzed === "number" && detail.stats.items > detail.stats.analyzed && " · 未分析的条目可以在知识库里按需分析"}
                      </div>
                      <details open={data.showProcess} onToggle={(event) => data.setShowProcess((event.target as HTMLDetailsElement).open)} className="process">
                        <summary className="mono">查看检索过程（{events.length} 条记录）</summary>
                        <div style={{ marginTop: 12 }}>
                          <Timeline events={events} running={false} />
                        </div>
                      </details>
                    </footer>
                  </>
                )}
              </Panel>
            )}

            {finished && daily && (daily.lines.length > 0 || daily.background.length > 0) && (
              <Panel title="树上的变化" idx="02" className="issue-card issue-changes" hint={briefCounts(daily.counts)} reveal>
                <TreeChanges brief={daily} sources={sources} />
              </Panel>
            )}

            {finished && finished.proposals.length > 0 && (
              <Panel title="AI 提出的建议" hint="只是建议，由你决定是否跟进" idx="03" reveal flush>
                <ProposalList proposals={finished.proposals} onChanged={() => void data.refresh()} />
              </Panel>
            )}
            {finished && data.items.length > 0 && (
              <Panel
                title="本次收录的条目"
                idx="04"
                reveal
                flush
                hint={
                  data.items.length < finished.sources.length
                    ? `共 ${finished.sources.length} 条已存入知识库，这里显示前 ${data.items.length} 条，其余可在知识库中查看`
                    : `${data.items.length} 条，已存入知识库`
                }
              >
                <ItemList items={data.items} onChanged={(item) => data.setItems((list) => list.map((entry) => (entry.id === item.id ? item : entry)))} />
              </Panel>
            )}
          </div>

          <aside className="issue-rail" aria-label="往期">
            {history.length > 0 ? (
              <Rail history={data.visibleHistory} runId={runId} showAll={showAll} onToggle={() => setShowAll((value) => !value)} onPick={setRunId} />
            ) : (
              <p className="small secondary">{data.status?.auto_scan ? "还没有往期。第一次每日扫描跑完后，这里列出每一期。" : "打开每日扫描后，这里列出每一期。"}</p>
            )}
          </aside>
        </div>
      </div>
    </main>
  );
}
