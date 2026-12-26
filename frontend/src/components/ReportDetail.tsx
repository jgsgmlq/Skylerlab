import { useMemo } from "react";
import { api } from "../api";
import { download, fmtDate, fmtNumber, fmtTokens, labels, tokenBreakdown } from "../format";
import { resultOf, useRun } from "../hooks/useRun";
import { useApp } from "../store";
import type { ResearchResult, SourceRef } from "../types";
import { ProposalList } from "./Leads";
import { Markdown } from "./Markdown";
import { ReadingLayer } from "./ReadingLayer";
import { Timeline } from "./Timeline";
import { Badge, Banner, Btn, Panel, Spinner, StatusBadge } from "./ui";

const DEPTH_LABEL: Record<string, string> = { snippet: "仅搜索摘要", kb: "知识库条目", fulltext: "已读全文" };

/** A research report, opened over the page it was reached from. `#/report/<id>` */
export function ReportDetail({ runId, onClose }: { runId: string; onClose: () => void }) {
  const { run: perform } = useApp();
  const { run, events, error, refresh } = useRun(runId);
  const running = run?.status === "queued" || run?.status === "running";
  const result = resultOf<ResearchResult>(run);

  const sources = useMemo(() => {
    const list: SourceRef[] = result?.sources ?? [];
    const cited = new Set<number>();
    for (const match of (run?.report_md ?? "").matchAll(/\[(\d{1,3})\]/g)) cited.add(Number(match[1]));
    return { cited: list.filter((source) => cited.has(source.n)), all: list };
  }, [result, run?.report_md]);

  const downloadReport = () => {
    if (!run) return;
    const name = `${run.question.slice(0, 40).replace(/[\\/:*?"<>|\s]+/g, "-")}-${fmtDate(run.created_at)}.md`;
    download(name, run.report_md);
  };

  return (
    <ReadingLayer
      onClose={onClose}
      resetKey={runId}
      title={run ? run.question : error ? "无法打开这份报告" : "加载中…"}
      tools={run && <Badge tone={run.mode === "demo" ? "warn" : "live"}>{run.mode === "demo" ? "演示模式" : "模型研究"}</Badge>}
      meta={
        run && (
          <>
            <span>{fmtDate(run.created_at, true)} 发起</span>
            <span>深度 {labels.depth[run.depth] ?? run.depth}</span>
            {run.status === "completed" && (
              <>
                <span>{fmtNumber(run.report_chars)} 字</span>
                {fmtTokens(run) && <span title={tokenBreakdown(run)}>{fmtTokens(run)}</span>}
                <span>{events.length} 条过程记录</span>
              </>
            )}
          </>
        )
      }
      actions={
        run && (
          <>
            <StatusBadge status={run.status} />
            {run.status === "completed" && (
              <Btn size="small" icon="download" onClick={downloadReport}>
                下载
              </Btn>
            )}
            {running && (
              <Btn size="small" onClick={() => void perform(() => api.cancelRun(run.id))}>
                取消
              </Btn>
            )}
          </>
        )
      }
    >
      {error && <Banner tone="danger">{error}</Banner>}
      {!run && !error && (
        <div className="sheet-loading">
          <Spinner large />
        </div>
      )}
      {run && run.status === "failed" && <Banner tone="danger">研究失败：{run.error}</Banner>}
      {run && run.status === "cancelled" && <Banner tone="warn">这次研究已取消。</Banner>}
      {run && running && (
        <div className="stack" style={{ gap: 14 }}>
          <div className="row running-line">
            <span className="spinner" /> AI 正在检索、阅读和整理… 这个过程可能需要几分钟。
          </div>
          <Timeline events={events} running={running} />
        </div>
      )}
      {run && run.status === "completed" && (
        <div className="sheet-cols">
          <div className="sheet-main">
            {run.mode === "demo" && <Banner tone="warn">演示模式：这是一份由程序整理的资料清单，不是分析报告。</Banner>}
            <Markdown text={run.report_md} sources={sources.all} />
            {sources.all.length > 0 && (
              <Panel
                className="sheet-sources"
                title={sources.cited.length ? "引用的资料" : "检索到的资料"}
                idx="来源"
                flush
                hint={
                  sources.cited.length
                    ? `${sources.cited.length} 条被引用 · 共检索到 ${sources.all.length} 条不重复资料`
                    : "报告没有引用任何资料；以下是本次检索到的全部资料"
                }
              >
                <div className="source-list">
                  {(sources.cited.length ? sources.cited : sources.all).map((source) => (
                    <div key={source.n} className="source-row" data-reveal>
                      <span className="source-n mono">[{source.n}]</span>
                      <div className="source-main">
                        <a className="source-title" href={source.url} target="_blank" rel="noreferrer">
                          {source.title}
                        </a>
                        <div className="row small muted source-meta mono" style={{ gap: 10 }}>
                          <span>{source.source_name || source.source_type}</span>
                          {source.published_at && <span>{fmtDate(source.published_at)}</span>}
                          <Badge tone={source.read_depth === "fulltext" ? "fact" : source.read_depth === "kb" ? "ai" : ""}>{DEPTH_LABEL[source.read_depth]}</Badge>
                          <a href={`#/item/${source.item_id}`}>知识库条目</a>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </Panel>
            )}
            <details className="process">
              <summary className="mono">研究过程（{events.length} 条记录）</summary>
              <div style={{ marginTop: 12 }}>
                <Timeline events={events} running={false} />
              </div>
            </details>
          </div>
          {result && (
            <aside className="sheet-side">
              <div className="sheet-side-in">
                <Panel title="可信度" hint="系统根据引用自动统计">
                  <div className="stack" style={{ gap: 10 }}>
                    <div className="cred">
                      <span className="display cred-num">{result.validation.cited}</span>
                      <span className="mono">条资料被引用</span>
                    </div>
                    <div className="row wrap" style={{ gap: 6 }}>
                      <Badge tone="fact">已读全文 {result.validation.fulltext}</Badge>
                      <Badge>仅摘要 {result.validation.snippet_only}</Badge>
                      <Badge tone="ai">知识库 {result.validation.cited - result.validation.fulltext - result.validation.snippet_only}</Badge>
                    </div>
                    {result.validation.unknown_citations.length > 0 && <div className="small danger-text">有 {result.validation.unknown_citations.length} 处引用对不上检索记录，已在文中标注。</div>}
                    {result.validation.unregistered_urls.length > 0 && <div className="small warn-text">文中有 {result.validation.unregistered_urls.length} 个链接不在本次检索记录里，请打开核对。</div>}
                  </div>
                </Panel>
                {result.insights.length > 0 && (
                  <Panel title="AI 记下的发现" flush>
                    <ul className="plain-list small secondary">
                      {result.insights.map((insight, index) => (
                        <li key={index}>{insight}</li>
                      ))}
                    </ul>
                  </Panel>
                )}
                {result.proposals.length > 0 && (
                  <Panel title="延伸方向" hint="由你决定是否立项" flush>
                    <ProposalList proposals={result.proposals} onChanged={() => void refresh()} />
                  </Panel>
                )}
              </div>
            </aside>
          )}
        </div>
      )}
    </ReadingLayer>
  );
}
