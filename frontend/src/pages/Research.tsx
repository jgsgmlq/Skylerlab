import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { focusSection, Interlude } from "../components/Layout";
import { FIGURES } from "../components/Stardust";
import { PageHero } from "../components/PageHero";
import { Timeline } from "../components/Timeline";
import { Badge, Banner, Btn, Empty, Icon, Panel, Segmented, Skeleton, StatusBadge } from "../components/ui";
import { fmtDate, fmtNumber, fmtTokens, labels, relative, tokenBreakdown } from "../format";
import { resultOf, useRun } from "../hooks/useRun";
import { useReveal } from "../motion/useReveal";
import { navigate, usePageRoute, useSearchParam } from "../router";
import { useApp } from "../store";
import type { ResearchResult, Run } from "../types";

const DEPTHS: [string, string, string][] = [
  ["quick", "快速", "约 6 次工具调用"],
  ["standard", "标准", "约 14 次工具调用"],
  ["deep", "深入", "约 26 次工具调用"],
];

/** The first line of a report that reads like prose, without markup, for the card that leads into it. */
function leadOf(markdown: string): string {
  let code = false;
  for (const raw of markdown.replace(/<!--[\s\S]*?-->/g, "").split("\n")) {
    if (raw.trim().startsWith("```")) {
      code = !code;
      continue;
    }
    // tables, headings, rules, reference entries and the lines of labels at the top
    if (code || /^\s*(\||#|---|\d+\.\s)/.test(raw) || /^\*\*[^*]+\*\*：/.test(raw)) continue;
    const text = raw
      .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/[*_`>]/g, "")
      .replace(/\s+/g, " ")
      .trim();
    if (text.length < 50) continue;
    const end = text.slice(60, 200).search(/[。！？]/);
    return end === -1 ? text.slice(0, 160) : text.slice(0, 60 + end + 1);
  }
  return "";
}

export function Research() {
  const { run, status } = useApp();
  const route = usePageRoute();
  const scope = useRef<HTMLElement>(null);
  const [runId, setRunId] = useSearchParam("run");
  const { run: detail, events, error } = useRun(runId);
  const [history, setHistory] = useState<Run[]>([]);
  const [question, setQuestion] = useState("");
  const [hints, setHints] = useState("");
  const [depth, setDepth] = useState("standard");
  // the status a run had last time it was looked at, and the report waiting for the page to show its run
  const seen = useRef<{ id: string; status: string } | null>(null);
  const opening = useRef<string | null>(null);

  const running = detail?.status === "queued" || detail?.status === "running";
  const result = resultOf<ResearchResult>(detail);

  useReveal(scope, [detail, history]);

  useEffect(() => {
    void (async () => {
      try {
        const runs = (await api.runs("research")).runs;
        setHistory(runs);
        if (!runId && runs.length) setRunId(runs[0].id);
      } catch {
        /* the report panel reports connection problems on its own */
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A research that finishes while this page is open opens as a report, the way it does when it is reached
  // from elsewhere. One that was already finished when the page loaded stays on its card until it is asked for.
  useEffect(() => {
    const previous = seen.current;
    seen.current = detail ? { id: detail.id, status: detail.status } : null;
    if (detail && previous?.id === detail.id && previous.status !== "completed" && detail.status === "completed") navigate(`/report/${detail.id}`);
  }, [detail]);

  // A report opened from the history goes in two steps, so that closing it comes back here with that research selected.
  useEffect(() => {
    if (opening.current && route.query.get("run") === opening.current) {
      navigate(`/report/${opening.current}`);
      opening.current = null;
    }
  }, [route]);

  const pick = (entry: Run) => {
    if (entry.status === "completed") opening.current = entry.id;
    setRunId(entry.id);
  };

  const start = () =>
    void run(async () => {
      const created = await api.research({ question: question.trim(), depth, hints: hints.trim() });
      setQuestion("");
      setHints("");
      setRunId(created.id);
      setHistory((await api.runs("research")).runs);
    });

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="04"
        en="Research"
        title="深度研究"
        subtitle="Research"
        line="给出研究目标，AI 自行拆解问题、决定检索与阅读的深度、交叉验证重要结论，最后写成带引用的中文报告。"
        action={
          <Btn variant="primary" size="large" icon="research" onClick={() => focusSection("research-compose")}>
            开始研究
          </Btn>
        }
        scene="threads"
      />

      <div className="page-inner">
        <div className="grid12 work">
          <div className="col-4">
            <div className="sticky-col">
              <Panel title="发起研究" idx="A" id="research-compose" reveal>
                <div className="stack" style={{ gap: 16 }}>
                  <textarea
                    className="textarea lg"
                    style={{ minHeight: 130 }}
                    value={question}
                    placeholder={"例如：研究 2026 年 Agent 自进化机制的最新发展。\n或者：分析大模型泛 Coding 能力对 Coding Agent 架构的影响。"}
                    onChange={(event) => setQuestion(event.target.value)}
                  />
                  <input className="input" value={hints} placeholder="补充要求（可选）：关注的角度、要比较的方案…" onChange={(event) => setHints(event.target.value)} />
                  <div className="field">
                    <span className="field-label mono">深度</span>
                    <Segmented value={depth} options={DEPTHS.map(([value, label, hint]) => ({ value, label, title: hint }))} onChange={setDepth} />
                  </div>
                  <Btn variant="primary" icon="research" block disabled={question.trim().length < 4} onClick={start}>
                    开始研究
                  </Btn>
                  {status?.demo_mode && <p className="small muted">演示模式只列出检索到和阅读过的资料，不包含模型综合分析。</p>}
                </div>
              </Panel>

              <Panel title="研究历史" idx="B" reveal flush>
                {history.length === 0 ? (
                  <p className="small muted pad">还没有研究报告。</p>
                ) : (
                  <div className="run-list">
                    {history.map((entry) => (
                      <button key={entry.id} type="button" className={`run-row ${entry.id === runId ? "active" : ""}`} onClick={() => pick(entry)}>
                        <span className={`run-dot ${entry.status}`} />
                        <span className="q">{entry.question}</span>
                        <span className="mono small muted">{relative(entry.created_at)}</span>
                      </button>
                    ))}
                  </div>
                )}
              </Panel>
            </div>
          </div>

          <div className="col-8 col-push stack-lg">
            {!runId && <Empty title="写下想弄清楚的问题">研究可能需要几分钟。过程中可以在这里看到 AI 检索了什么、读了哪些全文。</Empty>}
            {runId && !detail && !error && <Skeleton title lines={4} />}
            {error && <Banner tone="danger">{error}</Banner>}
            {detail && running && (
              <Panel
                title={detail.question}
                idx="进行中"
                hint={`${fmtDate(detail.created_at, true)} 发起 · 深度 ${labels.depth[detail.depth] ?? detail.depth} · ${detail.mode === "demo" ? "演示模式" : "模型研究"}`}
                reveal
                actions={
                  <>
                    <StatusBadge status={detail.status} />
                    <Btn size="small" onClick={() => void run(() => api.cancelRun(detail.id))}>
                      取消
                    </Btn>
                  </>
                }
              >
                <div className="stack" style={{ gap: 14 }}>
                  <div className="row running-line">
                    <span className="spinner" /> AI 正在检索、阅读和整理… 这个过程可能需要几分钟。
                  </div>
                  <Timeline events={events} running={running} />
                </div>
              </Panel>
            )}
            {detail && !running && detail.status !== "completed" && (
              <Panel
                title={detail.question}
                idx="未完成"
                // The column of this history is too narrow for the cost on the row, and a run that failed has no report card.
                hint={
                  <>
                    {fmtDate(detail.created_at, true)} 发起
                    {fmtTokens(detail) && (
                      <>
                        {" · "}
                        <span title={tokenBreakdown(detail)}>{fmtTokens(detail)}</span>
                      </>
                    )}
                  </>
                }
                reveal
                actions={<StatusBadge status={detail.status} />}
              >
                {detail.status === "failed" && <Banner tone="danger">研究失败：{detail.error}</Banner>}
                {detail.status === "cancelled" && <Banner tone="warn">这次研究已取消。</Banner>}
              </Panel>
            )}
            {detail && detail.status === "completed" && result && (
              <Panel
                title={detail.question}
                idx="报告"
                hint={`${fmtDate(detail.created_at, true)} 发起 · 深度 ${labels.depth[detail.depth] ?? detail.depth}`}
                reveal
                actions={
                  <>
                    {detail.mode === "demo" && <Badge tone="warn">演示模式</Badge>}
                    <StatusBadge status={detail.status} />
                  </>
                }
              >
                <button type="button" className="report-card" onClick={() => navigate(`/report/${detail.id}`)} aria-label="展开阅读这份报告">
                  <span className="report-card-lead display">{leadOf(detail.report_md)}</span>
                  <span className="report-card-foot">
                    <span className="row wrap report-card-facts mono">
                      <span>{result.validation.cited} 条资料被引用</span>
                      <span>{result.sources.length} 条不重复资料</span>
                      <span>{fmtNumber(detail.report_chars)} 字</span>
                      {fmtTokens(detail) && <span title={tokenBreakdown(detail)}>{fmtTokens(detail)}</span>}
                    </span>
                    <span className="btn primary">
                      <Icon name="arrow" />
                      展开阅读
                    </span>
                  </span>
                </button>
              </Panel>
            )}
          </div>
        </div>

        <Interlude figure={FIGURES.research} note="可信度一栏由系统根据引用自动统计。" />
      </div>
    </main>
  );
}
