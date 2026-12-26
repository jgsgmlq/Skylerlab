import { useEffect, useRef, useState } from "react";
import { motion } from "motion/react";
import { api } from "../api";
import { IndexNav, Interlude } from "../components/Layout";
import { FIGURES } from "../components/Stardust";
import { PageHero } from "../components/PageHero";
import { Badge, Btn, Field, Panel, Spinner, Switch, TagsInput } from "../components/ui";
import { relative } from "../format";
import { EASE } from "../motion/tokens";
import { useReveal } from "../motion/useReveal";
import { navigate } from "../router";
import { useApp } from "../store";
import type { CheckResult, Feed, Preferences as PreferencesData, PreferencesMeta, Provider } from "../types";

const WEIGHTS: [keyof PreferencesData["weights"], string, string][] = [
  ["technical", "技术意义", "提出新方法、解决重要问题的程度"],
  ["popularity", "社区关注", "讨论热度、Star、多来源转载"],
  ["relevance", "相关程度", "与你研究方向的关系，含根据反馈学到的兴趣"],
  ["recency", "时效", "越新越靠前，按半衰期衰减"],
];

const KIND_LABEL: Record<string, string> = { web: "网页搜索", papers: "论文", code: "代码", models: "模型", community: "社区", feed: "订阅源" };

// What a repository needs in stars, and a paper in citations, to be taken into the knowledge tree
const STARS = [0, 100, 300, 500, 1000, 5000];
const CITATIONS = [0, 10, 30, 50, 100, 500];

/** The choices offered, with the one set now among them when it is not. */
function withCurrent(options: number[], current: number | undefined): number[] {
  return current !== undefined && !options.includes(current) ? [...options, current].sort((a, b) => a - b) : options;
}

const CHAPTERS = [
  { value: "pref-focus", label: "研究方向" },
  { value: "pref-rank", label: "排序偏好" },
  { value: "pref-sources", label: "信息源" },
  { value: "pref-model", label: "模型与接口" },
  { value: "pref-learned", label: "学到的兴趣" },
  { value: "pref-demo", label: "示例数据" },
];

export function Preferences() {
  const { run, toast, status, refreshStatus } = useApp();
  const scope = useRef<HTMLElement>(null);
  const [prefs, setPrefs] = useState<PreferencesData | null>(null);
  const [meta, setMeta] = useState<PreferencesMeta | null>(null);
  const [check, setCheck] = useState<CheckResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [feeds, setFeeds] = useState<Feed[]>([]);
  const [feedUrl, setFeedUrl] = useState("");
  const [feedName, setFeedName] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [chapter, setChapter] = useState(CHAPTERS[0].value);

  const load = async () => {
    const data = await api.preferences();
    setPrefs(data.preferences);
    setMeta(data.meta);
    setFeeds((await api.feeds()).feeds);
  };

  useEffect(() => {
    void run(load);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useReveal(scope, [prefs, meta, check]);

  // The chapter index on the right follows the scroll.
  useEffect(() => {
    if (!prefs) return;
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) if (entry.isIntersecting) setChapter(entry.target.id);
      },
      { rootMargin: "-25% 0px -65% 0px" },
    );
    for (const section of CHAPTERS) {
      const el = document.getElementById(section.value);
      if (el) observer.observe(el);
    }
    return () => observer.disconnect();
  }, [prefs]);

  const save = (patch: Record<string, unknown>, message?: string) =>
    void run(async () => {
      const data = await api.savePreferences(patch);
      setPrefs(data.preferences);
      setMeta(data.meta);
      // A threshold that moved says what it did to the tree; nothing else to save says anything
      const moved = (data.settled?.cards ?? 0) + (data.settled?.back ?? 0) + (data.settled?.cases ?? 0);
      if (message) toast(message, "ok");
      else if (data.settled && moved) {
        const parts = [
          data.settled.cards ? `请出 ${data.settled.cards} 张卡` : "",
          data.settled.back ? `回来 ${data.settled.back} 张` : "",
          data.settled.cases ? `请出 ${data.settled.cases} 个案例` : "",
        ].filter(Boolean);
        toast(`已按新门槛调整：${parts.join("，")}`, "ok");
      }
    });

  const hero = (
    <PageHero
      index="09"
      en="Preferences"
      title="偏好设置"
      subtitle="Preferences"
      line="研究方向、关注的信息源、排序偏好，以及模型和搜索接口的配置状态。"
      scene="dial"
    />
  );

  if (!prefs || !meta) {
    return (
      <main className="page-root">
        {hero}
        <div className="page-inner">
          <div className="page-loading">
            <Spinner large />
          </div>
        </div>
      </main>
    );
  }

  const toggleFocus = (id: string) =>
    save({ focus_topic_ids: prefs.focus_topic_ids.includes(id) ? prefs.focus_topic_ids.filter((entry) => entry !== id) : [...prefs.focus_topic_ids, id] });

  // An empty list means "every configured source"; turning one off starts an explicit list.
  const toggleProvider = (name: string) => {
    const all = meta.providers.filter((provider) => provider.configured).map((provider) => provider.name);
    const current = prefs.enabled_providers.length ? prefs.enabled_providers : all;
    const next = current.includes(name) ? current.filter((entry) => entry !== name) : [...current, name];
    save({ enabled_providers: next.length === all.length ? [] : next });
  };

  const runCheck = () =>
    void (async () => {
      setChecking(true);
      setCheck(null);
      try {
        setCheck(await api.check());
        setModels((await api.models()).models);
        void refreshStatus();
      } catch (cause) {
        toast(cause instanceof Error ? cause.message : "检测失败", "error");
      } finally {
        setChecking(false);
      }
    })();

  const jump = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

  return (
    <main className="page-root" ref={scope}>
      {hero}

      <div className="page-inner">
        <div className="grid12 work">
          <div className="col-8 stack-lg pref-flow">
            <Panel id="pref-focus" title="重点研究方向" hint="不选则不收窄范围；收窄后仍会保留一部分范围外的探索" idx="01" reveal>
              <div className="stack" style={{ gap: 16 }}>
                <div className="check-list">
                  {meta.topics
                    .filter((topic) => !topic.parent_id)
                    .map((root) => (
                      <div key={root.id} className="check-group">
                        <label>
                          <input type="checkbox" checked={prefs.focus_topic_ids.includes(root.id)} onChange={() => toggleFocus(root.id)} />
                          <span className="check-box" aria-hidden="true" />
                          <strong>
                            {root.name} <span className="en mono">{root.name_en}</span>
                          </strong>
                        </label>
                        {meta.topics
                          .filter((topic) => topic.parent_id === root.id)
                          .map((child) => (
                            <label key={child.id} className="child">
                              <input type="checkbox" checked={prefs.focus_topic_ids.includes(child.id)} onChange={() => toggleFocus(child.id)} />
                              <span className="check-box" aria-hidden="true" />
                              {child.name} <span className="en mono">{child.name_en}</span>
                            </label>
                          ))}
                      </div>
                    ))}
                </div>
                <Field label="重点追踪的模型、公司和项目" help="分析时会结合这份清单判断与你的相关程度">
                  <TagsInput values={prefs.tracked_entities} onChange={(next) => save({ tracked_entities: next })} placeholder="例如：GLM、Claude Code、LangGraph" />
                </Field>
              </div>
            </Panel>

            <Panel id="pref-rank" title="推荐偏好" hint="决定首页如何排序。技术意义和社区关注始终分开呈现，这里只调整它们在排序中的比重" idx="02" reveal>
              <div className="stack" style={{ gap: 14 }}>
                {WEIGHTS.map(([key, label, hint]) => (
                  <div key={key} className="weight-row" title={hint}>
                    <span className="weight-label">{label}</span>
                    <input
                      type="range"
                      className="range"
                      aria-label={label}
                      min={0}
                      max={100}
                      step={5}
                      value={prefs.weights[key]}
                      onChange={(event) => setPrefs({ ...prefs, weights: { ...prefs.weights, [key]: Number(event.target.value) } })}
                      onMouseUp={() => save({ weights: { [key]: prefs.weights[key] } })}
                      onTouchEnd={() => save({ weights: { [key]: prefs.weights[key] } })}
                    />
                    <output className="mono">{prefs.weights[key]}</output>
                  </div>
                ))}
                <div className="weight-row">
                  <span className="weight-label">时效半衰期</span>
                  <input
                    type="range"
                    className="range"
                    aria-label="时效半衰期"
                    min={1}
                    max={60}
                    value={prefs.half_life_days}
                    onChange={(event) => setPrefs({ ...prefs, half_life_days: Number(event.target.value) })}
                    onMouseUp={() => save({ half_life_days: prefs.half_life_days })}
                  />
                  <output className="mono">{prefs.half_life_days} 天</output>
                </div>
                <div className="weight-row">
                  <span className="weight-label">探索比例</span>
                  <input
                    type="range"
                    className="range"
                    aria-label="探索比例"
                    min={0}
                    max={100}
                    step={10}
                    value={Math.round(prefs.exploration_ratio * 100)}
                    onChange={(event) => setPrefs({ ...prefs, exploration_ratio: Number(event.target.value) / 100 })}
                    onMouseUp={() => save({ exploration_ratio: prefs.exploration_ratio })}
                  />
                  <output className="mono">{Math.round(prefs.exploration_ratio * 100)}%</output>
                </div>
                <p className="small muted">探索比例：收窄研究方向后，首页保留给范围外内容的比例，避免视野越来越窄。</p>
                <div className="row wrap">
                  <label className="field-label mono">
                    默认时间范围
                    <select className="select" value={prefs.default_time_range ?? ""} onChange={(event) => save({ default_time_range: event.target.value || null })}>
                      <option value="day">最近 24 小时</option>
                      <option value="week">最近一周</option>
                      <option value="month">最近一个月</option>
                      <option value="year">最近一年</option>
                      <option value="">不限时间</option>
                    </select>
                  </label>
                  <label className="field-label mono">
                    单次扫描最多分析
                    <select className="select" value={prefs.max_items_per_scan} onChange={(event) => save({ max_items_per_scan: Number(event.target.value) })}>
                      {[10, 15, 25, 40, 60].map((value) => (
                        <option key={value} value={value}>
                          {value} 条
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="row between">
                  <div>
                    <div className="field-label mono">每日自动扫描</div>
                    <div className="small muted">
                      每天{" "}
                      <input
                        className="input inline"
                        type="time"
                        aria-label="每日扫描几点前跑完"
                        disabled={!prefs.auto_scan}
                        value={prefs.daily_scan_by}
                        onChange={(event) => /^\d{2}:\d{2}$/.test(event.target.value) && save({ daily_scan_by: event.target.value })}
                      />{" "}
                      前跑完：提前 {meta.scan_lead_minutes} 分钟开始，扫一次行业热点。到点时 Mac 在睡眠，醒来后补跑。
                    </div>
                  </div>
                  <Switch on={prefs.auto_scan} onChange={(next) => save({ auto_scan: next })} label="每日自动扫描" />
                </div>
                <div>
                  <div className="field-label mono">论文和仓库的门槛</div>
                  <div className="small muted">
                    仓库 star 不到{" "}
                    <select
                      className="select inline"
                      aria-label="仓库至少多少 star"
                      value={prefs.repo_min_stars ?? 500}
                      onChange={(event) => save({ repo_min_stars: Number(event.target.value) })}
                    >
                      {withCurrent(STARS, prefs.repo_min_stars).map((value) => (
                        <option key={value} value={value}>
                          {value ? `${value}` : "不限"}
                        </option>
                      ))}
                    </select>
                    ，论文引用不到{" "}
                    <select
                      className="select inline"
                      aria-label="论文至少多少引用"
                      value={prefs.paper_min_citations ?? 30}
                      onChange={(event) => save({ paper_min_citations: Number(event.target.value) })}
                    >
                      {withCurrent(CITATIONS, prefs.paper_min_citations).map((value) => (
                        <option key={value} value={value}>
                          {value ? `${value}` : "不限"}
                        </option>
                      ))}
                    </select>{" "}
                    的，留在资料库里，不分析，也不进知识树。大公司技术团队出的，和被顶会顶刊接收的论文，不受这个限。树里只留半年以内的内容。调低门槛，请出去的会自己回来。
                  </div>
                </div>
              </div>
            </Panel>

            <Panel
              id="pref-sources"
              title="信息源"
              hint={meta.demo_mode ? "未配置网页搜索 API Key；其余数据源免 Key 可用" : undefined}
              idx="03"
              reveal
              actions={
                <Btn size="small" onClick={runCheck} disabled={checking}>
                  {checking ? <Spinner /> : null}检测连接
                </Btn>
              }
            >
              <div className="stack" style={{ gap: 12 }}>
                <div className="provider-list">
                  {meta.providers.map((provider) => (
                    <ProviderRow
                      key={provider.name}
                      provider={provider}
                      enabled={!prefs.enabled_providers.length || prefs.enabled_providers.includes(provider.name)}
                      onToggle={() => toggleProvider(provider.name)}
                      result={check?.search.find((row) => row.name === provider.name)}
                    />
                  ))}
                </div>
                <p className="small muted">{prefs.enabled_providers.length ? "未勾选的信息源不会被检索。" : "当前使用全部已配置的信息源。取消勾选任意一项后，改为只使用勾选的项。"}</p>
                <div>
                  <div className="field-label mono" style={{ marginBottom: 8 }}>
                    官方博客与发布页（每次扫描都会巡检）
                  </div>
                  <div className="feed-list">
                    {feeds.map((feed) => (
                      <div key={feed.id} className="feed-row small">
                        <span className="feed-name">
                          <a href={feed.url} target="_blank" rel="noreferrer">
                            {feed.name || feed.url}
                          </a>
                          {feed.last_status === "error" && (
                            <Badge tone="warn" title={feed.last_error}>
                              不可达
                            </Badge>
                          )}
                          {feed.origin === "seed" && <span className="muted mono"> · 预置</span>}
                        </span>
                        <span className="row" style={{ gap: 6 }}>
                          {feed.last_fetched_at && <span className="muted mono">{relative(feed.last_fetched_at)}</span>}
                          <Switch
                            on={feed.enabled}
                            label={`启用 ${feed.name}`}
                            onChange={(next) =>
                              void run(async () => {
                                await api.patchFeed(feed.id, { enabled: next });
                                setFeeds((await api.feeds()).feeds);
                              })
                            }
                          />
                          <Btn size="small" variant="ghost" icon="trash" onClick={() => void run(async () => { await api.deleteFeed(feed.id); setFeeds((await api.feeds()).feeds); }, "已移除")} />
                        </span>
                      </div>
                    ))}
                  </div>
                  <form
                    className="row"
                    style={{ marginTop: 10 }}
                    onSubmit={(event) => {
                      event.preventDefault();
                      if (!feedUrl.trim()) return;
                      void run(async () => {
                        await api.addFeed({ url: feedUrl.trim(), name: feedName.trim() });
                        setFeedUrl("");
                        setFeedName("");
                        setFeeds((await api.feeds()).feeds);
                      }, "已添加订阅源");
                    }}
                  >
                    <input className="input" placeholder="RSS / Atom 地址" aria-label="RSS 或 Atom 地址" value={feedUrl} onChange={(event) => setFeedUrl(event.target.value)} />
                    <input className="input" style={{ width: 180 }} placeholder="名称（可选）" aria-label="订阅源名称" value={feedName} onChange={(event) => setFeedName(event.target.value)} />
                    <Btn type="submit" disabled={!feedUrl.trim()}>
                      添加
                    </Btn>
                  </form>
                  <p className="small muted" style={{ marginTop: 8 }}>
                    Reddit、X、知乎没有可用的公开接口，需要通过网页搜索定向域名覆盖；当前网络不可达的站点会如实标注。
                  </p>
                </div>
              </div>
            </Panel>

            <Panel id="pref-model" title="模型与接口" hint="密钥只从服务端环境变量或 .env 读取，不会发送到浏览器" idx="04" reveal>
              <div className="stack" style={{ gap: 14 }}>
                <dl className="kv">
                  <dt className="mono">运行模式</dt>
                  <dd>{meta.demo_mode ? <Badge tone="warn">演示模式 · 未配置模型</Badge> : <Badge tone="live">模型已配置</Badge>}</dd>
                  <dt className="mono">模型</dt>
                  <dd className="mono">{meta.llm.model ?? "—"}</dd>
                  {meta.llm.analysis_model && (
                    <>
                      <dt className="mono">条目分析模型</dt>
                      <dd className="mono">{meta.llm.analysis_model}</dd>
                    </>
                  )}
                  <dt className="mono">接口地址</dt>
                  <dd className="mono">{meta.llm.base_url ?? "—"}</dd>
                  <dt className="mono">网页搜索</dt>
                  <dd>{status?.groups.web?.length ? status.groups.web.map((name) => meta.provider_labels[name] ?? name).join("、") : "未配置（Tavily / 智谱 Web Search）"}</dd>
                </dl>
                {meta.demo_mode && (
                  <div>
                    <div className="field-label mono" style={{ marginBottom: 8 }}>
                      启用真实模式
                    </div>
                    <pre className="code">{`# 在项目根目录创建 .env（参考 .env.example）
LLM_PROVIDER=glm
LLM_API_KEY=你的智谱 API Key
LLM_MODEL=glm-5.4

# 可选：网页搜索
TAVILY_API_KEY=...
ZHIPU_SEARCH_API_KEY=...

# 修改后重启服务`}</pre>
                  </div>
                )}
                {check && (
                  <div className="stack" style={{ gap: 8 }}>
                    <div className="field-label mono">检测结果</div>
                    {check.llm && (
                      <div className="small">{check.llm.ok ? <Badge tone="live">模型可用 · {check.llm.latency_ms} ms</Badge> : <Badge tone="danger">{check.llm.error}</Badge>}</div>
                    )}
                    {check.search.map((row) => (
                      <div key={row.name} className="small">
                        {row.ok ? <Badge tone="live">{meta.provider_labels[row.name] ?? row.name} 可用</Badge> : <Badge tone="warn">{meta.provider_labels[row.name] ?? row.name}：{row.error}</Badge>}
                      </div>
                    ))}
                    {models.length > 0 && <div className="small muted">该接口可用的模型：{models.slice(0, 30).join("、")}</div>}
                  </div>
                )}
              </div>
            </Panel>

            <Panel id="pref-learned" title="根据反馈学到的兴趣" hint="来自你的收藏、忽略和「有用 / 无关」标记。影响有限，不会隐藏任何内容" idx="05" reveal>
              {meta.learned_interest.length === 0 ? (
                <p className="small muted">还没有学到任何倾向。在条目上收藏、标记有用或无关后会逐步形成。</p>
              ) : (
                <div className="stack" style={{ gap: 8 }}>
                  {meta.learned_interest.map((row) => (
                    <div key={row.topic_id} className="score-row small">
                      <span className="score-topic">{row.topic}</span>
                      <span className="score-track">
                        <motion.span
                          className="score-bar"
                          initial={{ scaleX: 0 }}
                          whileInView={{ scaleX: 1 }}
                          viewport={{ once: true, margin: "-40px" }}
                          transition={{ duration: 1, ease: EASE }}
                          style={{ width: `${Math.min(Math.abs(row.score) * 6, 100)}%`, background: row.score >= 0 ? "var(--tech)" : "var(--danger)" }}
                        />
                      </span>
                      <span className="mono muted score-value">
                        {row.score > 0 ? "+" : ""}
                        {row.score}
                      </span>
                    </div>
                  ))}
                  <div className="row">
                    <Btn size="small" onClick={() => void run(() => api.resetLearning().then((data) => { setPrefs(data.preferences); setMeta(data.meta); }), "已清除")}>
                      清除学到的兴趣
                    </Btn>
                  </div>
                </div>
              )}
            </Panel>

            <Panel id="pref-demo" title="示例数据" hint="经典 Agent 论文，元数据从 arXiv 实时获取，并明确标注为示例条目" idx="06" reveal>
              <div className="row">
                <Btn onClick={() => void run(async () => { const result = await api.loadDemoData(); toast(`已载入 ${result.found} 篇示例论文`, "ok"); void refreshStatus(); navigate("/library?demo=1"); })}>载入示例条目</Btn>
                <Btn variant="danger" onClick={() => void run(async () => { const result = await api.clearDemoData(); toast(`已删除 ${result.deleted} 条示例条目`); void refreshStatus(); }, "已清除")}>
                  清除示例条目
                </Btn>
              </div>
              <p className="small muted" style={{ marginTop: 10 }}>
                示例数据用于在没有任何检索结果时查看界面和流程，不代表近期动态。
              </p>
            </Panel>
          </div>

          <aside className="col-3 col-push">
            <div className="sticky-col">
              <IndexNav label="章节" options={CHAPTERS} value={chapter} onChange={jump} />
            </div>
          </aside>
        </div>

        <Interlude figure={FIGURES.preferences} note="密钥只从服务端的环境变量或 .env 读取，不会发送到浏览器。" />
      </div>
    </main>
  );
}

function ProviderRow({ provider, enabled, onToggle, result }: { provider: Provider; enabled: boolean; onToggle: () => void; result?: { ok: boolean; count?: number; error?: string } }) {
  return (
    <div className="provider-row">
      <span className="provider-name">
        {provider.label}
        <span className="muted mono"> · {KIND_LABEL[provider.kind] ?? provider.kind}</span>
        {provider.requires_key && !provider.configured && (
          <Badge tone="warn" title={provider.notes}>
            未配置 Key
          </Badge>
        )}
        {provider.configured && provider.health.last_error && (
          <Badge tone="warn" title={provider.health.last_error}>
            最近一次出错
          </Badge>
        )}
        {result && (result.ok ? <Badge tone="live">可用</Badge> : <Badge tone="warn">{result.error}</Badge>)}
      </span>
      <Switch on={provider.configured && enabled} disabled={!provider.configured} title={provider.configured ? undefined : "需要先配置 API Key"} onChange={onToggle} label={`使用 ${provider.label}`} />
    </div>
  );
}
