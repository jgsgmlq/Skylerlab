import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { focusSection, SectionHead } from "../components/Layout";
import { QuestionActions } from "../components/Leads";
import { PageHero } from "../components/PageHero";
import { Badge, Btn, Empty, Segmented } from "../components/ui";
import { relative } from "../format";
import { useReveal } from "../motion/useReveal";
import { navigate } from "../router";
import { useApp } from "../store";
import type { AgentQuestion } from "../types";

const DEPTHS: [string, string][] = [["quick", "快速"], ["standard", "标准"], ["deep", "深入"]];

/** The Agent Research Radar tracks technical questions rather than news categories. */
export function AgentRadar() {
  const { run, status, refreshStatus } = useApp();
  const scope = useRef<HTMLElement>(null);
  const [active, setActive] = useState<AgentQuestion[]>([]);
  const [proposed, setProposed] = useState<AgentQuestion[]>([]);
  const [question, setQuestion] = useState("");
  const [rationale, setRationale] = useState("");
  const [depth, setDepth] = useState("standard");

  const load = async () => {
    const data = await api.questions();
    setActive(data.active);
    setProposed(data.proposed);
  };

  useEffect(() => {
    void run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useReveal(scope, [active, proposed]);

  const dig = (entry: AgentQuestion) =>
    void run(async () => {
      const created = await api.dig(entry.id, { time_range: "month", depth });
      await load();
      navigate(`/radar?scope=agent&run=${created.id}`);
    });

  const add = () => {
    if (question.trim().length < 4) return;
    void run(async () => {
      await api.addQuestion({ question: question.trim(), rationale: rationale.trim() });
      setQuestion("");
      setRationale("");
      await load();
    }, "已加入跟踪列表");
  };

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="03"
        en="Agent Radar"
        title="Agent 研究雷达"
        subtitle="Agent Radar"
        kicker={active.length || proposed.length ? `${active.length} 个问题在跟踪` : undefined}
        line="持续跟踪具体的技术问题。「深挖」会围绕问题做多源检索、阅读全文并整理动态。"
        action={
          <Btn variant="primary" size="large" icon="plus" onClick={() => focusSection("agent-compose")}>
            添加跟踪问题
          </Btn>
        }
        scene="roots"
      />

      <div className="page-inner">
        <div className="toolbar" data-reveal>
          <span className="toolbar-note small muted">AI 也会提出新的值得跟踪的问题，采纳后进入跟踪列表。</span>
        </div>

        {proposed.length > 0 && (
          <section className="sec">
            <SectionHead idx="Q" title="AI 建议跟踪的新问题" hint="扫描和研究过程中提出的" />
            <div className="queue">
              {proposed.map((entry, index) => (
                <article key={entry.id} className="q-card proposed" data-reveal="scrub" data-glare>
                  <span className="q-idx mono">Q{String(index + 1).padStart(2, "0")}</span>
                  <h3 className="q-text">{entry.question}</h3>
                  {entry.rationale && <p className="q-why">{entry.rationale}</p>}
                  <QuestionActions
                    question={entry}
                    onChanged={() => {
                      void load();
                      void refreshStatus();
                    }}
                  />
                </article>
              ))}
            </div>
          </section>
        )}

        <section className="sec">
          <SectionHead
            idx="01"
            title="跟踪中的问题"
            hint="深挖深度"
            extra={
              <>
                <Segmented value={depth} options={DEPTHS.map(([value, label]) => ({ value, label }))} onChange={setDepth} />
                {status?.demo_mode && <span className="small muted">演示模式下深挖按固定策略检索，不做模型分析。</span>}
              </>
            }
          />
          {active.length === 0 ? (
            <Empty title="还没有跟踪的问题">在下方添加一个技术问题，或采纳 AI 的建议。</Empty>
          ) : (
            <div className="q-grid">
              {active.map((entry, index) => (
                <article key={entry.id} className={`q-card ${index % 3 === 1 ? "push" : ""}`} data-reveal="rise" data-glare>
                  <div className="q-top mono">
                    <span>Q{String(index + 1).padStart(2, "0")}</span>
                    {entry.status === "paused" && <Badge>已暂停</Badge>}
                  </div>
                  <h3 className="q-text">{entry.question}</h3>
                  {entry.rationale && <p className="q-why">{entry.rationale}</p>}
                  <div className="q-meta">
                    {entry.topic_name && (
                      <a className="chip static small" href={`#/library?topic=${entry.topic_id}`}>
                        {entry.topic_name}
                      </a>
                    )}
                    <Badge tone={entry.origin === "ai" ? "ai" : ""}>{entry.origin === "ai" ? "AI 提出" : entry.origin === "seed" ? "预置" : "我添加的"}</Badge>
                  </div>
                  <div className="q-foot">
                    <span className="mono small muted">
                      {entry.last_checked_at ? `上次深挖 ${relative(entry.last_checked_at)}` : "尚未深挖过"}
                      {entry.last_run ? ` · 收录 ${entry.last_run.items ?? 0} 条` : ""}
                    </span>
                    <div className="row">
                      {entry.last_run?.status === "completed" && (
                        <Btn size="small" variant="ghost" icon="doc" onClick={() => navigate(`/radar?scope=agent&run=${entry.last_run_id}`)}>
                          查看简报
                        </Btn>
                      )}
                      <Btn size="small" variant="primary" icon="radar" disabled={entry.status === "paused"} onClick={() => dig(entry)}>
                        深挖
                      </Btn>
                      <Btn size="small" onClick={() => void run(async () => { await api.patchQuestion(entry.id, { status: entry.status === "paused" ? "active" : "paused" }); await load(); })}>
                        {entry.status === "paused" ? "恢复" : "暂停"}
                      </Btn>
                      <Btn size="small" variant="ghost" icon="trash" onClick={() => void run(async () => { await api.deleteQuestion(entry.id); await load(); }, "已删除")} />
                    </div>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>

        <section className="sec">
          <form
            className="composer"
            id="agent-compose"
            data-reveal="scrub"
            onSubmit={(event) => {
              event.preventDefault();
              add();
            }}
          >
            <span className="composer-plus mono" aria-hidden="true">
              +
            </span>
            <div className="composer-fields">
              <input className="input bare lg" value={question} placeholder="添加一个要长期跟踪的技术问题…" aria-label="跟踪问题" onChange={(event) => setQuestion(event.target.value)} />
              <input className="input bare" value={rationale} placeholder="为什么值得跟踪（可选）" aria-label="跟踪理由" onChange={(event) => setRationale(event.target.value)} />
            </div>
            <Btn type="submit" variant="primary" icon="plus" disabled={question.trim().length < 4}>
              加入跟踪列表
            </Btn>
          </form>
        </section>
      </div>
    </main>
  );
}
