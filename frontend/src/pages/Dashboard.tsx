import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ItemList } from "../components/ItemCard";
import { IndexNav, Interlude, Numeral, SectionHead } from "../components/Layout";
import { FIGURES } from "../components/Stardust";
import { LeadActions, QuestionActions } from "../components/Leads";
import { PageHero } from "../components/PageHero";
import { skyBox, skyLights, type SkyData } from "../components/Scene";
import { SignificanceMap } from "../components/SignificanceMap";
import { Badge, Banner, Btn, Empty, Panel, Segmented, Skeleton } from "../components/ui";
import { api } from "../api";
import { fmtDate, labels, relative } from "../format";
import { prefersReducedMotion } from "../lib/gsap";
import { useReveal } from "../motion/useReveal";
import { navigate } from "../router";
import { useApp } from "../store";
import type { Dashboard as DashboardData, Item } from "../types";

const SECTIONS = [
  ["models", "基础模型"],
  ["coding", "AI Coding"],
  ["agents", "Agent"],
  ["papers", "论文"],
  ["repos", "开源项目"],
] as const;
type SectionKey = (typeof SECTIONS)[number][0];

const WEIGHT_LABEL: Record<string, string> = { technical: "技术意义", popularity: "社区关注", relevance: "相关程度", recency: "时效" };

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 5) return "夜深了";
  if (hour < 11) return "早上好";
  if (hour < 14) return "中午好";
  if (hour < 18) return "下午好";
  return "晚上好";
}

function dateLine(): string {
  const now = new Date();
  const week = ["日", "一", "二", "三", "四", "五", "六"][now.getDay()];
  return `${now.getMonth() + 1} 月 ${now.getDate()} 日 · 周${week}`;
}

export function Dashboard() {
  const { run, toast, status, refreshStatus, openItem, ingestVersion } = useApp();
  const [days, setDays] = useState<7 | 30>(7);
  // What the lists of what to read show: what was not opened yet, or everything in the window.
  const [view, setView] = useState<"unopened" | "all">("unopened");
  const [data, setData] = useState<DashboardData | null>(null);
  const [section, setSection] = useState<SectionKey>("models");
  const [loading, setLoading] = useState(true);
  const scope = useRef<HTMLElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.dashboard(days, view === "unopened"));
    } catch (cause) {
      toast(cause instanceof Error ? cause.message : "加载失败", "error");
    } finally {
      setLoading(false);
    }
  }, [days, view, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  // Opening the Hub may have brought in new items: reload without a loading state, so nothing on the page blinks.
  const latestRefresh = useRef<() => Promise<void>>(async () => undefined);
  latestRefresh.current = async () => {
    try {
      setData(await api.dashboard(days, view === "unopened"));
    } catch {
      // The page keeps what it has; the next opening tries again.
    }
  };
  useEffect(() => {
    if (ingestVersion > 0) void latestRefresh.current();
  }, [ingestVersion]);

  useReveal(scope, [data, loading]);

  const mapItems = useMemo(() => {
    const seen = new Map<string, Item>();
    for (const item of [...(data?.focus ?? []), ...(data?.hidden_gems ?? []), ...Object.values(data?.sections ?? {}).flat()]) {
      if (!seen.has(item.id)) seen.set(item.id, item);
    }
    return [...seen.values()];
  }, [data]);

  const demo = status?.demo_mode ?? false;
  const empty = status ? status.counts.items === 0 : false;
  const focusCount = data?.focus.length ?? 0;
  const since = data?.since ?? null;

  // The sky: a light for each of the first items worth reading, dust for the rest of what arrived since the
  // last visit. The scene is rebuilt only when those items change, not on every reload of the page.
  const skyItems = (data?.focus ?? []).slice(0, 9);
  const latestItems = useRef(skyItems);
  latestItems.current = skyItems;
  const skyKey = skyItems.map((item) => `${item.id}:${item.attention_score.toFixed(3)}`).join("|");
  const dust = Math.max(0, (since?.new_items ?? 0) - skyItems.length);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const sky = useMemo<SkyData>(() => ({ lights: skyLights(latestItems.current), dust }), [skyKey, dust]);
  const [hovered, setHovered] = useState<number | null>(null);
  const [point, setPoint] = useState<{ x: number; y: number } | null>(null);

  // Where the light under the pointer sits on the stage, so that its card can be placed above it.
  const hoverLight = (index: number | null) => {
    setHovered(index);
    setPoint(null);
    if (index === null) return;
    const canvas = document.getElementById("overview-hero")?.querySelector("canvas");
    const light = sky.lights[index];
    if (!canvas || !light) return;
    const rect = canvas.getBoundingClientRect();
    const stage = canvas.closest(".phero-stage")?.getBoundingClientRect() ?? rect;
    const box = skyBox(rect.width);
    const x = rect.left - stage.left + (box.u0 + light.x * (box.u1 - box.u0)) * rect.width;
    // The card is centred on its light and may be as wide as its longest title: keep that width on the stage.
    const half = Math.min(320, stage.width * 0.46) / 2 + 8;
    setPoint({
      x: Math.min(stage.width - half, Math.max(half, x)),
      y: rect.top - stage.top + (box.v0 + light.y * (box.v1 - box.v0)) * rect.height,
    });
  };
  const hoveredItem = hovered !== null ? skyItems[hovered] : undefined;
  const overlay =
    hoveredItem && point ? (
      <div key={hoveredItem.id} className={`sky-tip ${point.y < 210 ? "below" : ""}`} style={{ left: point.x, top: point.y }}>
        <span className="sky-tip-meta mono">
          {labels.source[hoveredItem.source_type] ?? hoveredItem.source_type} · {relative(hoveredItem.published_at) || "发布时间未知"}
        </span>
        <span className="sky-tip-title display">{hoveredItem.title}</span>
        <span className="sky-tip-hint mono">点击打开</span>
      </div>
    ) : null;

  // Scans are started by the scheduler alone (ADR 0009); what there is to see is the daily brief.
  const toBrief = () => navigate("/radar");

  const toNew = () => {
    document.getElementById("overview-focus")?.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "start" });
  };

  const loadSamples = () =>
    void run(async () => {
      const result = await api.loadDemoData();
      toast(`已载入 ${result.found} 篇经典 Agent 论文作为示例条目（已标注为示例数据）`, "ok");
      await load();
      void refreshStatus();
    }, undefined);

  const line = !status
    ? "正在整理今天值得先看的内容。"
    : empty
      ? "知识库还是空的，等第一次每日扫描。"
    : !data
        ? "正在整理今天值得先看的内容。"
        : since
          ? since.new_items > 0
            ? <>
                自你上次打开以来，新收录 <Numeral value={since.new_items} className="num" /> 条
                {since.briefs > 0 && (
                  <>
                    ，来了 <Numeral value={since.briefs} className="num" /> 份简报
                  </>
                )}
                {since.reports > 0 && (
                  <>
                    和 <Numeral value={since.reports} className="num" /> 份研究报告
                  </>
                )}
                。
              </>
            : "自你上次打开以来没有新收录。"
          : focusCount
            ? <>
                今天有 <Numeral value={focusCount} className="num" /> 条值得先看，<Numeral value={data.hidden_gems.length} className="num" /> 条少有人注意。
              </>
            : "这个时间段还没有新内容。";

  const stats = [
    { label: "收录条目", value: status?.counts.items ?? 0, note: "知识库全部" },
    { label: "近 7 天新增", value: status?.counts.items_7d ?? 0, note: "扫描与研究收录" },
    { label: "看过", value: status?.counts.opened ?? 0, note: "打开过的资料" },
    { label: "研究报告", value: status?.counts.reports ?? 0, note: "带引用的中文报告" },
  ];

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        id="overview-hero"
        index="01"
        en="Overview"
        title={`${greeting()}。`}
        subtitle="概览"
        scene="sky"
        sceneData={sky}
        overlay={overlay}
        onSceneHover={hoverLight}
        onScenePick={(index) => {
          const item = skyItems[index];
          if (item) openItem(item.id);
        }}
        kicker={
          // the line breaks between the pieces, never inside one: each dot stays at the end of its piece
          <>
            {[
              dateLine(),
              since
                ? `上次打开 ${relative(since.at)}`
                : data?.last_scan
                  ? `上次扫描 ${relative(data.last_scan.finished_at)}`
                  : "",
              data?.has_focus ? "已收窄研究方向" : "全域扫描",
            ]
              .filter(Boolean)
              .map((part, index, all) => (
                <span key={index}>
                  {part}
                  {index < all.length - 1 && <i className="phero-kicker-dot">·</i>}
                </span>
              ))}
          </>
        }
        line={line}
        action={
          <div className="row" style={{ gap: 14 }}>
            {focusCount > 0 && (
              <Btn variant="primary" size="large" icon="arrow" onClick={toNew}>
                看新的
              </Btn>
            )}
            <Btn size="large" variant={focusCount > 0 ? "ghost" : "primary"} icon="radar" onClick={toBrief}>
              看今日简报
            </Btn>
          </div>
        }
        tall
      />

      <div className="page-inner">
        {demo && (
          <Banner tone="warn">
            当前是<strong>演示模式</strong>：未配置模型 API Key，条目分析、简报和研究报告由规则整理，没有经过模型判断。<a href="#/preferences">查看如何配置</a>
          </Banner>
        )}

        {loading && !data && <Skeleton title lines={5} />}

        {!loading && empty && (
          <Empty
            title="知识库还是空的"
            actions={
              <Btn variant="primary" onClick={loadSamples}>
                载入示例条目
              </Btn>
            }
          >
            每日扫描会把当天的资料收进来
            {status?.auto_scan ? `，${status.daily_scan_by ?? "07:00"} 前跑完` : "（每日扫描现在在偏好设置里是关着的）"}
            ；打开页面时也会拉取订阅的博客。想先看看样子，可以载入示例条目。
          </Empty>
        )}

        {data && !empty && (
          <>
            <section className="stats" aria-label="今日概况">
              {stats.map((stat) => (
                <div className="stat" key={stat.label} data-reveal="rise">
                  <span className="stat-label mono">{stat.label}</span>
                  <Numeral value={stat.value} className="stat-value display" />
                  <span className="stat-note mono">{stat.note}</span>
                </div>
              ))}
            </section>

            <div className="toolbar" data-reveal>
              <Segmented<7 | 30> value={days} options={[{ value: 7, label: "近 7 天" }, { value: 30, label: "近 30 天" }]} onChange={setDays} />
              <Segmented<"unopened" | "all">
                value={view}
                options={[
                  { value: "unopened", label: `没看过${data.unopened_total ? ` ${data.unopened_total}` : ""}`, title: "只列还没有打开过的" },
                  { value: "all", label: "全部", title: "这段时间收录的全部资料" },
                ]}
                onChange={setView}
              />
              <p className="toolbar-note small">
                {data.has_focus ? "关注范围内的内容优先展示，并保留一部分范围外的探索。" : "尚未收窄研究方向，全部领域都会进入视野。"}
              </p>
              <div className="weights mono">
                {Object.entries(data.weights).map(([key, value]) => (
                  <span key={key} title="排序权重，可在偏好设置中调整">
                    {WEIGHT_LABEL[key] ?? key} <b>{Math.round(value)}</b>
                  </span>
                ))}
                <a href="#/preferences">调整权重</a>
              </div>
            </div>

            <section className="sec" id="overview-focus" style={{ scrollMarginTop: 72 }}>
              <div className="grid12">
                <div className="col-7">
                  <SectionHead idx="01" title="值得关注" hint={`${days === 7 ? "最近 7 天" : "最近 30 天"}收录${view === "unopened" ? " · 只列没看过的" : ""}`} />
                  {data.focus.length ? (
                    <ItemList items={data.focus} onChanged={() => void load()} featured />
                  ) : view === "unopened" ? (
                    <Empty title="没有要看的新内容" actions={<Btn onClick={() => setView("all")}>看全部</Btn>}>
                      这段时间收录的资料都打开过了，或者还没有新收录。
                    </Empty>
                  ) : (
                    <Empty title="这个时间段还没有内容">进行一次扫描，或者把时间范围切换到近 30 天。</Empty>
                  )}
                </div>
                <div className="col-5 col-push">
                  <div className="sticky-col">
                    <Panel title="技术意义 × 社区关注" hint="左上角：重要但少有人注意" idx="图" tilt reveal>
                      <SignificanceMap items={mapItems} />
                    </Panel>
                    <Panel title="低热度 · 高技术价值" hint="技术意义 ≥ 4 且社区关注 ≤ 2" idx="宝" reveal>
                      {data.hidden_gems.length ? (
                        <ItemList items={data.hidden_gems} onChanged={() => void load()} />
                      ) : (
                        <p className="small muted">暂无。评估为「技术意义 ≥ 4 且社区关注 ≤ 2」的条目会出现在这里。</p>
                      )}
                    </Panel>
                  </div>
                </div>
              </div>
            </section>

            <Interlude
              figure={FIGURES.home}
              note={
                <>
                  左上角是<span>值得专门找出来看的部分</span>：<span>重要</span>，但<span>少有人注意</span>。
                </>
              }
            />

            <section className="sec">
              <SectionHead idx="02" title="领域动态" hint="按领域查看最近收录" />
              <div className="grid12">
                <div className="col-9">
                  {data.sections[section].length ? (
                    <ItemList items={data.sections[section]} onChanged={() => void load()} />
                  ) : (
                    <Empty title="这个领域暂时没有新内容">可以到热点雷达里针对这个方向做一次定向扫描。</Empty>
                  )}
                </div>
                <aside className="col-3 col-push">
                  <div className="sticky-col">
                    <IndexNav
                      label="领域"
                      value={section}
                      options={SECTIONS.map(([key, label]) => ({ value: key, label, count: data.sections[key].length }))}
                      onChange={(next) => setSection(next as SectionKey)}
                    />
                  </div>
                </aside>
              </div>
            </section>

            <section className="sec stagger">
              <div className="grid12">
                <div className="col-6">
                  <SectionHead idx="03" title="AI 发现的研究方向" hint="扫描和分析中提出的建议，由你决定是否跟进" />
                  {data.leads.length ? (
                    data.leads.map((lead, index) => (
                      <div key={lead.id} className="lead" data-reveal>
                        <span className="lead-idx mono">{String(index + 1).padStart(2, "0")}</span>
                        <div className="lead-body">
                          <div className="lead-title">
                            <Badge tone={lead.origin === "ai" ? "ai" : ""}>{lead.origin === "ai" ? "AI 提出" : "我记录的"}</Badge>
                            <span>{lead.title}</span>
                          </div>
                          {lead.reason && <div className="lead-reason">{lead.reason}</div>}
                          <LeadActions lead={lead} onChanged={() => void load()} />
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="small muted">暂无。扫描中发现的延伸方向会出现在这里。</p>
                  )}
                </div>
                <div className="col-6 push-down">
                  <SectionHead idx="04" title="建议跟踪的技术问题" hint="来自 Agent 研究雷达" />
                  {data.proposed_questions.length ? (
                    data.proposed_questions.map((question, index) => (
                      <div key={question.id} className="lead" data-reveal>
                        <span className="lead-idx mono">Q{String(index + 1).padStart(2, "0")}</span>
                        <div className="lead-body">
                          <div className="lead-title">{question.question}</div>
                          {question.rationale && <div className="lead-reason">{question.rationale}</div>}
                          <QuestionActions question={question} onChanged={() => void load()} />
                        </div>
                      </div>
                    ))
                  ) : (
                    <p className="small muted">暂无待确认的问题。</p>
                  )}
                </div>
              </div>
            </section>

            <section className="sec">
              <div className="grid12">
                <div className="col-5">
                  <SectionHead
                    idx="05"
                    title="最近的研究报告"
                    extra={
                      <Btn size="small" variant="ghost" icon="arrow" onClick={() => navigate("/research")}>
                        全部
                      </Btn>
                    }
                  />
                  {data.reports.length ? (
                    <div className="mini-list">
                      {data.reports.map((report, index) => (
                        <a key={report.id} href={`#/report/${report.id}`} className="mini-row" data-reveal>
                          <span className="mini-idx mono">{String(index + 1).padStart(2, "0")}</span>
                          <span className="mini-main">
                            <span className="mini-title">{report.question}</span>
                            <span className="mini-meta mono">
                              {fmtDate(report.finished_at)} · 引用 {report.cited ?? 0}
                            </span>
                          </span>
                        </a>
                      ))}
                    </div>
                  ) : (
                    <p className="small muted">还没有研究报告。</p>
                  )}
                </div>
                <div className="col-7 col-push">
                  <SectionHead
                    idx="06"
                    title="收藏与待读"
                    extra={
                      <Btn size="small" variant="ghost" icon="arrow" onClick={() => navigate("/library?unread=1")}>
                        知识库
                      </Btn>
                    }
                  />
                  {data.reading_list.length ? (
                    <ItemList items={data.reading_list} onChanged={() => void load()} />
                  ) : (
                    <p className="small muted">收藏条目或把状态标为「待读」后，会出现在这里。</p>
                  )}
                </div>
              </div>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
