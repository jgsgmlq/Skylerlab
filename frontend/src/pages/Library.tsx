import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { ItemList } from "../components/ItemCard";
import { focusSection, Interlude } from "../components/Layout";
import { FIGURES } from "../components/Stardust";
import { Modal } from "../components/Modal";
import { PageHero } from "../components/PageHero";
import { Badge, Banner, Btn, Empty, Icon, Panel, Skeleton } from "../components/ui";
import { useReveal } from "../motion/useReveal";
import { usePageRoute } from "../router";
import { useApp } from "../store";
import type { Item, Topic } from "../types";

const SORTS: [string, string][] = [["attention", "综合排序"], ["newest", "最新发布"], ["tech", "技术意义"], ["mentions", "多来源收录"], ["created", "最近收录"]];
const SOURCES: [string, string][] = [["", "全部类型"], ["paper", "论文"], ["repo", "开源项目"], ["model", "模型"], ["blog", "博客"], ["news", "新闻"], ["community", "社区"], ["web", "网页"]];
const STATUSES: [string, string][] = [["", "全部状态"], ["inbox", "待读"], ["reading", "在读"], ["read", "已读"], ["ignored", "已忽略"]];
const PAGE_SIZE = 20;

interface TopicData {
  tree: Topic[];
  proposed: Topic[];
  archived: Topic[];
  all: Topic[];
}

export function Library() {
  const route = usePageRoute();
  const { run, status, refreshStatus } = useApp();
  const scope = useRef<HTMLElement>(null);
  const [q, setQ] = useState(route.query.get("q") ?? "");
  const [debounced, setDebounced] = useState(q);
  const [topicId, setTopicId] = useState(route.query.get("topic") ?? "");
  const [sourceType, setSourceType] = useState("");
  // "" everyone, "*" any followed company, otherwise one publisher's key
  const [publisher, setPublisher] = useState(route.query.get("publisher") ?? "");
  const [statusFilter, setStatusFilter] = useState("");
  const [starred, setStarred] = useState(route.query.get("starred") === "1");
  const [notesOnly, setNotesOnly] = useState(false);
  const [unreadOnly, setUnreadOnly] = useState(route.query.get("unread") === "1");
  const [unopenedOnly, setUnopenedOnly] = useState(route.query.get("unopened") === "1");
  const [pendingOnly, setPendingOnly] = useState(route.query.get("pending") === "1");
  const [demoOnly, setDemoOnly] = useState<"all" | "demo" | "real">("all");
  const [sort, setSort] = useState("attention");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{ items: Item[]; total: number }>({ items: [], total: 0 });
  const [loading, setLoading] = useState(false);
  const [topics, setTopics] = useState<TopicData | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [manageOpen, setManageOpen] = useState(route.query.get("manage") === "1");
  const [newTopic, setNewTopic] = useState("");
  const [newTopicParent, setNewTopicParent] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebounced(q);
      setPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [q]);

  const loadTopics = () =>
    void api.topics().then(setTopics).catch(() => undefined);

  useEffect(() => {
    void loadTopics();
  }, []);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void api
      .items({
        q: debounced,
        topic_id: topicId ? [topicId] : undefined,
        source_type: sourceType ? [sourceType] : undefined,
        publisher: publisher ? [publisher] : undefined,
        status: statusFilter ? [statusFilter] : undefined,
        starred,
        has_note: notesOnly,
        unread: unreadOnly,
        unopened: unopenedOnly,
        pending: pendingOnly,
        is_demo: demoOnly === "all" ? undefined : demoOnly === "demo",
        sort,
        page,
        page_size: PAGE_SIZE,
      })
      .then((list) => {
        if (!cancelled) setData(list);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [debounced, topicId, sourceType, publisher, statusFilter, starred, notesOnly, unreadOnly, unopenedOnly, pendingOnly, demoOnly, sort, page]);

  useReveal(scope, [data, topics]);

  const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
  const current = useMemo(() => topics?.all.find((topic) => topic.id === topicId), [topics, topicId]);
  const pending = status?.counts.pending_analysis ?? 0;

  const analyzePending = () =>
    void run(async () => {
      await api.analyzePending(10);
      void refreshStatus();
      setPage(1);
    }, "已分析优先的条目");

  const toggleChip = (on: boolean, set: (next: boolean) => void) => {
    set(!on);
    setPage(1);
  };

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="07"
        en="Library"
        title="知识库"
        subtitle="Library"
        kicker={status ? `${status.counts.items.toLocaleString("en-US")} 条资料` : undefined}
        line="所有扫描、研究和手动保存的资料都在这里。"
        action={
          <Btn variant="primary" size="large" icon="search" onClick={() => focusSection("library-search")}>
            搜索知识库
          </Btn>
        }
        scene="lattice"
      />

      <div className="page-inner">
        <div className="toolbar" data-reveal>
          {pending > 0 && (
            <Btn icon="spark" onClick={analyzePending}>
              分析优先的 {Math.min(pending, 10)} 条（共 {pending} 条待分析）
            </Btn>
          )}
          <Btn icon="settings" onClick={() => setManageOpen(true)}>
            分类管理
          </Btn>
        </div>

        {topics && topics.proposed.length > 0 && (
          <Banner
            tone="warn"
            actions={
              <Btn size="small" onClick={() => setManageOpen(true)}>
                确认
              </Btn>
            }
          >
            <strong>AI 建议新增 {topics.proposed.length} 个技术分类：</strong>
            {topics.proposed.map((topic) => (
              <button
                key={topic.id}
                type="button"
                className="chip"
                // A name cut short on a phone is read in full from here.
                title={topic.description ? `${topic.name}：${topic.description}` : topic.name}
                onClick={() => setManageOpen(true)}
              >
                {topic.name}
              </button>
            ))}
          </Banner>
        )}

        <div className="grid12 work">
          <aside className="col-3">
            <div className="sticky-col">
              <Panel title="技术分类" hint={current ? `当前：${current.name}` : "全部"} idx="目" reveal flush className="topics">
                <div className="tree">
                  <button type="button" className={`tree-node root ${topicId === "" ? "active" : ""}`} onClick={() => setTopicId("")}>
                    <span className="toggle" />
                    <span className="tree-label">全部内容</span>
                  </button>
                  {topics?.tree.map((topic) => (
                    <TreeNode
                      key={topic.id}
                      topic={topic}
                      selected={topicId}
                      collapsed={collapsed}
                      onSelect={(id) => {
                        setTopicId(id);
                        setPage(1);
                      }}
                      onToggle={(id) =>
                        setCollapsed((set) => {
                          const next = new Set(set);
                          if (next.has(id)) next.delete(id);
                          else next.add(id);
                          return next;
                        })
                      }
                    />
                  ))}
                </div>
                <form
                  className="tree-add"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (newTopic.trim()) void run(async () => { await api.addTopic({ name: newTopic.trim(), parent_id: newTopicParent || null }); setNewTopic(""); await loadTopics(); }, "已新增分类");
                  }}
                >
                  <input className="input" placeholder="新分类名称" aria-label="新分类名称" value={newTopic} onChange={(event) => setNewTopic(event.target.value)} />
                  <select className="select" aria-label="新分类的上级分类" value={newTopicParent} onChange={(event) => setNewTopicParent(event.target.value)}>
                    <option value="">顶级</option>
                    {topics?.all
                      .filter((topic) => !topic.parent_id)
                      .map((topic) => (
                        <option key={topic.id} value={topic.id}>
                          {topic.name}
                        </option>
                      ))}
                  </select>
                  <Btn type="submit" disabled={!newTopic.trim()}>
                    添加
                  </Btn>
                </form>
              </Panel>
            </div>
          </aside>

          <div className="col-9 col-push stack">
            <div className="filters" id="library-search" data-reveal>
              <label className="search">
                <Icon name="search" />
                <input className="input" placeholder="搜索标题、摘要、分析内容和分类…" aria-label="搜索知识库" value={q} onChange={(event) => setQ(event.target.value)} />
              </label>
              <select className="select" aria-label="来源类型" value={sourceType} onChange={(event) => { setSourceType(event.target.value); setPage(1); }}>
                {SOURCES.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
              <select className="select" aria-label="阅读状态" value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value); setPage(1); }}>
                {STATUSES.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
              <select className="select" aria-label="排序方式" value={sort} onChange={(event) => { setSort(event.target.value); setPage(1); }}>
                {SORTS.map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </select>
              <select className="select" aria-label="数据范围" value={demoOnly} onChange={(event) => { setDemoOnly(event.target.value as "all" | "demo" | "real"); setPage(1); }}>
                <option value="all">全部数据</option>
                <option value="real">仅真实检索</option>
                <option value="demo">仅示例条目</option>
              </select>
            </div>
            <div className="filter-row" data-reveal>
              <button
                type="button"
                className={`chip ${publisher ? "active" : ""}`}
                title="OpenAI、Anthropic、Google、腾讯、美团、阿里、快手、字节等公司自己发布的"
                onClick={() => {
                  setPublisher(publisher ? "" : "*");
                  setPage(1);
                }}
              >
                大厂官方
              </button>
              <button type="button" className={`chip ${starred ? "active" : ""}`} onClick={() => toggleChip(starred, setStarred)}>
                收藏
              </button>
              <button type="button" className={`chip ${unreadOnly ? "active" : ""}`} onClick={() => toggleChip(unreadOnly, setUnreadOnly)}>
                待读
              </button>
              <button type="button" className={`chip ${unopenedOnly ? "active" : ""}`} title="还没有打开过的" onClick={() => toggleChip(unopenedOnly, setUnopenedOnly)}>
                没看过
              </button>
              <button type="button" className={`chip ${notesOnly ? "active" : ""}`} onClick={() => toggleChip(notesOnly, setNotesOnly)}>
                有笔记
              </button>
              <button type="button" className={`chip ${pendingOnly ? "active" : ""}`} onClick={() => toggleChip(pendingOnly, setPendingOnly)}>
                未分析
              </button>
              <span className="grow" />
              <span className="mono small muted">{loading ? "加载中…" : `共 ${data.total} 条`}</span>
            </div>

            {loading && data.items.length === 0 ? (
              <Skeleton title lines={5} />
            ) : data.items.length === 0 ? (
              <Empty title={status?.counts.items === 0 ? "知识库还是空的" : "没有符合条件的条目"}>
                {status?.counts.items === 0 ? "到热点雷达做一次扫描，或在概览页载入示例条目。" : "换一组筛选条件，或清空搜索词。"}
              </Empty>
            ) : (
              <>
                <ItemList items={data.items} />
                <div className="pager mono">
                  <Btn size="small" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                    ← 上一页
                  </Btn>
                  <span>
                    第 <b>{page}</b> / {pages} 页
                  </span>
                  <Btn size="small" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                    下一页 →
                  </Btn>
                </div>
              </>
            )}
          </div>
        </div>

        <Interlude figure={FIGURES.library} />

        <Modal open={manageOpen} onClose={() => setManageOpen(false)} label="分类管理" className="modal-wide">
          <TopicManager
            topics={topics}
            onChanged={() => {
              void loadTopics();
            }}
          />
        </Modal>
      </div>
    </main>
  );
}

function TreeNode({ topic, selected, collapsed, onSelect, onToggle }: { topic: Topic; selected: string; collapsed: Set<string>; onSelect: (id: string) => void; onToggle: (id: string) => void }) {
  const children = topic.children ?? [];
  const open = !collapsed.has(topic.id);
  return (
    <div>
      <button type="button" className={`tree-node ${selected === topic.id ? "active" : ""}`} title={topic.name_en || topic.description} onClick={() => onSelect(topic.id)}>
        <span
          className="toggle"
          onClick={(event) => {
            event.stopPropagation();
            if (children.length) onToggle(topic.id);
          }}
        >
          {children.length ? (open ? "−" : "+") : ""}
        </span>
        <span className="tree-text">
          <span className="tree-label">{topic.name}</span>
          <span className="count mono" title={`近 7 天 ${topic.recent} 条，共 ${topic.total} 条`}>
            {topic.recent} · {topic.total}
          </span>
        </span>
      </button>
      {open && children.length > 0 && (
        <div className="tree-children">
          {children.map((child) => (
            <TreeNode key={child.id} topic={child} selected={selected} collapsed={collapsed} onSelect={onSelect} onToggle={onToggle} />
          ))}
        </div>
      )}
    </div>
  );
}

function TopicManager({ topics, onChanged }: { topics: TopicData | null; onChanged: () => void }) {
  const { run } = useApp();
  const [mergeTarget, setMergeTarget] = useState<Record<string, string>>({});
  if (!topics) return null;
  const rows = [...topics.proposed, ...topics.all.filter((topic) => topics.proposed.every((other) => other.id !== topic.id)), ...topics.archived];
  const targets = topics.all.filter((topic) => topic.status === "active");
  const patch = (topic: Topic, body: Parameters<typeof api.patchTopic>[1], message?: string) =>
    void run(async () => { await api.patchTopic(topic.id, body); onChanged(); }, message);
  return (
    <>
      <header className="modal-head">
        <div>
          <span className="idx mono">分类</span>
          <h2>分类管理</h2>
          <p className="small muted">分类不是固定目录：可以重命名、移动、合并、归档，也可以采纳 AI 建议的新分类。</p>
        </div>
      </header>
      <div className="modal-body">
        <table className="table">
          <thead>
            <tr>
              <th className="mono">分类</th>
              <th className="mono">内容</th>
              <th className="mono">操作</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((topic) => (
              <tr key={topic.id} className={topic.status === "archived" ? "archived" : ""}>
                <td>
                  <div className="row" style={{ gap: 8 }}>
                    <input
                      className="input"
                      style={{ width: 200 }}
                      aria-label={`分类名称 ${topic.name}`}
                      defaultValue={topic.name}
                      onBlur={(event) => { if (event.target.value.trim() && event.target.value.trim() !== topic.name) patch(topic, { name: event.target.value.trim() }, "已重命名"); }}
                    />
                    {topic.status === "proposed" && <Badge tone="ai">AI 建议</Badge>}
                    {topic.status === "archived" && <Badge>已归档</Badge>}
                    {topic.origin === "ai" && topic.status !== "proposed" && <Badge tone="ai">AI 新增</Badge>}
                  </div>
                </td>
                <td className="mono small muted">{topic.total}</td>
                <td>
                  <div className="row">
                    {topic.status === "proposed" && (
                      <>
                        <Btn size="small" variant="primary" onClick={() => patch(topic, { status: "active" }, "已采纳")}>
                          采纳
                        </Btn>
                        <Btn size="small" variant="ghost" onClick={() => patch(topic, { status: "archived" }, "已归档")}>
                          不采纳
                        </Btn>
                      </>
                    )}
                    {topic.status === "active" && (
                      <Btn size="small" onClick={() => patch(topic, { status: "archived" }, "已归档")}>
                        归档
                      </Btn>
                    )}
                    {topic.status === "archived" && (
                      <Btn size="small" onClick={() => patch(topic, { status: "active" }, "已恢复")}>
                        恢复
                      </Btn>
                    )}
                    {targets.length > 1 && (
                      <>
                        <select className="select" aria-label="合并到哪个分类" style={{ width: 150 }} value={mergeTarget[topic.id] ?? ""} onChange={(event) => setMergeTarget((map) => ({ ...map, [topic.id]: event.target.value }))}>
                          <option value="">合并到…</option>
                          {targets
                            .filter((target) => target.id !== topic.id)
                            .map((target) => (
                              <option key={target.id} value={target.id}>
                                {target.name}
                              </option>
                            ))}
                        </select>
                        <Btn size="small" disabled={!mergeTarget[topic.id]} onClick={() => void run(async () => { await api.mergeTopic(topic.id, mergeTarget[topic.id]); onChanged(); }, "已合并")}>
                          合并
                        </Btn>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
