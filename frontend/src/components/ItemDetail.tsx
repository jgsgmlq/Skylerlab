import { useEffect, useRef, useState, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import { api } from "../api";
import { fmtDate, fmtNumber, labels } from "../format";
import { clearPassage, findPassage, markPassage } from "../lib/passage";
import { EASE } from "../motion/tokens";
import { navigate } from "../router";
import { useApp } from "../store";
import type { ChatMessage, Explainer, Item, ItemContent, ItemDetail as Detail, ItemKnowledge, Topic } from "../types";
import { LevelMeter } from "./LevelMeter";
import { ReadingLayer } from "./ReadingLayer";
import { Markdown } from "./Markdown";
import { Badge, Btn, IconButton, Spinner, Tabs } from "./ui";

type TabKey = "analysis" | "source" | "explain" | "chat";

const SUGGESTIONS = ["这项技术的核心原理是什么？", "它解决了什么关键问题？", "和已有方案相比有什么异同？", "如果要自己实现，该如何设计？", "有哪些局限和风险？"];
const SIGNAL_LABEL: Record<string, string> = { stars: "Star", forks: "Fork", points: "HN 分数", num_comments: "评论", likes: "点赞", downloads: "下载", upvotes: "HF 赞" };
const SOURCE_TONE: Record<string, string> = { paper: "tech", repo: "opinion", model: "community", blog: "fact", news: "fact" };
const TAB_KEYS = ["analysis", "source", "explain", "chat"];
const CONFIDENCE: Record<string, string> = { high: "高", medium: "中", low: "低" };
const METHOD_LABEL: Record<string, string> = {
  html: "网页",
  raw: "文本文件",
  arxiv_html: "arXiv 全文",
  arxiv_abstract: "arXiv 摘要",
  github_readme: "GitHub README",
  hf_modelcard: "Hugging Face 模型卡",
};
/** What an item gave a card, listed under the card; the rest is left to the card's own page. */
const SHOWN_POINTS = 6;

export function ItemDetail({ itemId, initialTab, passage, onClose }: { itemId: string; initialTab?: string | null; passage?: string | null; onClose: () => void }) {
  const { run, status, refreshStatus, openItem, noteOpened } = useApp();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabKey>(initialTab && TAB_KEYS.includes(initialTab) ? (initialTab as TabKey) : "analysis");
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [noteSaved, setNoteSaved] = useState(true);
  const [content, setContent] = useState<ItemContent | null>(null);
  const [explainer, setExplainer] = useState<Explainer | null>(null);
  const [explainerLoaded, setExplainerLoaded] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [related, setRelated] = useState<(Item & { reason: string; kind: string })[]>([]);
  const [topicOptions, setTopicOptions] = useState<Topic[]>([]);

  useEffect(() => {
    let cancelled = false;
    setDetail(null);
    setError(null);
    setTab(initialTab && TAB_KEYS.includes(initialTab) ? (initialTab as TabKey) : "analysis");
    setContent(null);
    setExplainer(null);
    setExplainerLoaded(false);
    setMessages([]);
    setRelated([]);
    void (async () => {
      try {
        const [item, relations, topics] = await Promise.all([api.item(itemId), api.related(itemId), api.topics()]);
        if (cancelled) return;
        setDetail(item);
        setNote(item.user_note);
        setNoteSaved(true);
        setRelated(relations.related);
        setTopicOptions(topics.all);
        // The opening is remembered, and the first one is the one that is kept. A list that shows the item
        // marks it at once, without waiting for the server.
        noteOpened(itemId);
        if (!item.opened_at) {
          void api
            .openItem(itemId)
            .then(({ opened_at }) => {
              if (!cancelled) setDetail((current) => (current?.id === itemId ? { ...current, opened_at } : current));
            })
            .catch(() => undefined);
        }
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : "加载失败");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [itemId, initialTab]);

  // The text is what the reader came for when the sheet opens on it, as it does from a card's 「原文」: it is
  // fetched then rather than waited for. One try per item: a page that would not come does not get asked again.
  const asked = useRef(false);
  useEffect(() => {
    asked.current = false;
    return clearPassage;
  }, [itemId]);
  useEffect(() => {
    if (initialTab !== "source" || !detail || asked.current) return;
    if (detail.content_status === "fulltext" || detail.content_status === "failed") return;
    asked.current = true;
    void (async () => {
      setBusy("fetch");
      try {
        setDetail(await api.fetchContent(itemId));
        setContent(await api.content(itemId));
      } catch {
        // the sheet then says the text is not here, and its corner button opens the page
      } finally {
        setBusy(null);
      }
    })();
  }, [initialTab, itemId, detail]);

  useEffect(() => {
    if (!detail) return;
    if (tab === "source" && detail.content_status === "fulltext" && content === null) {
      void api.content(detail.id).then(setContent).catch(() => undefined);
    }
    if (tab === "explain" && !explainerLoaded) {
      setExplainerLoaded(true);
      void api.explainer(detail.id).then((result) => setExplainer(result.explainer)).catch(() => undefined);
    }
    if (tab === "chat") {
      void api.messages(detail.id).then((result) => setMessages(result.messages)).catch(() => undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, detail?.id]);

  const act = async (key: string, action: () => Promise<void>, success?: string) => {
    setBusy(key);
    await run(action, success);
    setBusy(null);
  };

  const update = (key: string, body: Parameters<typeof api.patchItem>[1], success?: string, done?: () => void) =>
    act(key, async () => {
      setDetail(await api.patchItem(itemId, body));
      done?.();
      void refreshStatus();
    }, success);

  const loadMore = async () => {
    const offset = content ? content.next_offset : 0;
    if (offset === null) return;
    const chunk = await api.content(itemId, offset, 8000);
    setContent((previous) => (previous && offset > 0 ? { ...chunk, text: previous.text + chunk.text } : chunk));
  };

  // The text is loaded here and not by the effect above: the item id does not change when it is fetched,
  // so a reader sitting on the source tab would otherwise watch a spinner for good.
  const fetchFullText = (done: string) =>
    act("fetch", async () => {
      setDetail(await api.fetchContent(itemId));
      setContent(await api.content(itemId));
    }, done);

  const demo = status?.demo_mode ?? false;

  return (
    <ReadingLayer
      onClose={onClose}
      resetKey={`${itemId}:${tab}`}
      tools={
        detail && (
          <>
            <Badge tone={SOURCE_TONE[detail.source_type] ?? ""}>{labels.source[detail.source_type] ?? detail.source_type}</Badge>
            {detail.is_demo && <Badge tone="demo">示例条目</Badge>}
            {detail.analysis && <Badge tone="ai">{detail.analysis.analyzer === "demo" ? "规则整理" : "AI 分析"}</Badge>}
            {detail.content_status === "fulltext" ? <Badge tone="fact">已读全文</Badge> : detail.content_status !== "none" ? <Badge>仅摘要</Badge> : null}
          </>
        )
      }
      corner={detail ? <IconButton icon="external" label="打开原文" onClick={() => window.open(detail.url, "_blank", "noopener,noreferrer")} /> : undefined}
      title={detail ? detail.title : error ? "无法打开这个条目" : "加载中…"}
      meta={
        detail && (
          <>
            <span>{detail.source_name}</span>
            <span>发布 {fmtDate(detail.published_at)}</span>
            <span>采集 {fmtDate(detail.fetched_at)}</span>
            {detail.mention_count > 1 && <Badge title="同一内容被多个来源收录">来自 {detail.mention_count} 个来源</Badge>}
            {detail.author && <span>{detail.author}</span>}
            {Object.entries(detail.signals)
              .filter(([key]) => SIGNAL_LABEL[key])
              .map(([key, value]) => (
                <span key={key}>
                  {SIGNAL_LABEL[key]} {fmtNumber(value)}
                </span>
              ))}
          </>
        )
      }
      actions={
        detail && (
          <>
            <select className="select" aria-label="阅读状态" value={detail.status} disabled={!!busy} onChange={(event) => void update("status", { status: event.target.value })}>
              <option value="inbox">待读</option>
              <option value="reading">在读</option>
              <option value="read">已读</option>
              <option value="ignored">已忽略</option>
            </select>
            <Btn size="small" icon="star" on={detail.starred} disabled={!!busy} onClick={() => void update("star", { starred: !detail.starred })}>
              {detail.starred ? "已收藏" : "收藏"}
            </Btn>
            <Btn size="small" on={detail.rating === 1} disabled={!!busy} title="对这类内容更感兴趣" onClick={() => void update("rate", { rating: detail.rating === 1 ? 0 : 1 })}>
              有用
            </Btn>
            <Btn size="small" on={detail.rating === -1} disabled={!!busy} title="这类内容与我无关，会降低同类内容的排序" onClick={() => void update("rate", { rating: detail.rating === -1 ? 0 : -1 })}>
              无关
            </Btn>
            {detail.analysis_status !== "done" && (
              <Btn size="small" icon="spark" disabled={!!busy} onClick={() => void act("analyze", async () => { setDetail(await api.analyzeItem(itemId)); void refreshStatus(); }, "分析完成")}>
                {busy === "analyze" ? <Spinner /> : null}分析
              </Btn>
            )}
            {detail.content_status !== "fulltext" && (
              <Btn size="small" icon="doc" disabled={!!busy} onClick={() => void fetchFullText("已获取全文")}>
                {busy === "fetch" ? <Spinner /> : null}获取全文
              </Btn>
            )}
          </>
        )
      }
      tabs={detail && <Tabs value={tab} onChange={setTab} options={[{ value: "analysis", label: "AI 解读" }, { value: "source", label: "原文" }, { value: "explain", label: "技术讲解" }, { value: "chat", label: `对话${messages.length ? ` ${messages.length}` : ""}` }]} />}
    >
      {error && <div className="banner danger">{error}</div>}
      {!detail && !error && (
        <div className="sheet-loading">
          <Spinner large />
        </div>
      )}
      {detail && tab === "analysis" && (
        // The reading on the left, what the reader does with it on the right.
        <div className="sheet-cols">
          <div className="sheet-main">
            <AnalysisTab detail={detail} demo={demo} busy={busy} analyze={() => void act("analyze", async () => { setDetail(await api.analyzeItem(itemId)); void refreshStatus(); }, "分析完成")} />
          </div>
          <aside className="sheet-side">
            <div className="sheet-side-in">
              {/* what the reader writes and decides comes first; what was found follows */}
              <NoteEditor
                value={note}
                saved={noteSaved}
                onChange={(value) => {
                  setNote(value);
                  setNoteSaved(false);
                }}
                onSave={() => void update("note", { user_note: note }, "笔记已保存", () => setNoteSaved(true))}
                saving={busy === "note"}
              />
              <TopicEditor
                detail={detail}
                options={topicOptions}
                onAdd={(topicId) => void act("topics", async () => setDetail(await api.setTopics(itemId, { add: [topicId], remove: [] })))}
                onRemove={(topicId) => void act("topics", async () => setDetail(await api.setTopics(itemId, { add: [], remove: [topicId] })))}
              />
              <RelatedPanel detail={detail} related={related} openItem={openItem} onUnlink={(target) => void act("unlink", async () => { await api.removeRelation(itemId, target); setDetail(await api.item(itemId)); }, "已取消关联")} />
              <KnowledgePanel knowledge={detail.knowledge} />
              {detail.mentions.length > 1 && (
                <Section title="收录记录（重复内容已合并）">
                  <div className="mention-list mono small muted">
                    {detail.mentions.map((mention, index) => (
                      <div key={index}>
                        {fmtDate(mention.found_at, true)} · {mention.source_name}
                        {mention.query ? ` · 检索「${mention.query}」` : ""}
                      </div>
                    ))}
                  </div>
                </Section>
              )}
            </div>
          </aside>
        </div>
      )}
      {detail && tab === "source" && (
        <SourceTab
          detail={detail}
          content={content}
          loadMore={() => void run(loadMore)}
          readMore={loadMore}
          passage={passage}
          refetch={() => void fetchFullText("已重新获取全文")}
          busy={busy}
        />
      )}
      {detail && tab === "explain" && (
        <ExplainTab
          demo={demo}
          explainer={explainer}
          loaded={explainerLoaded}
          basis={detail.content_status === "fulltext" ? "已获取全文" : "仅有搜索摘要"}
          onGenerate={(force) =>
            void act("explain", async () => {
              const result = await api.createExplainer(itemId, force);
              setDetail(await api.item(itemId));
              setExplainer(result.explainer);
            })
          }
          busy={busy === "explain"}
        />
      )}
      {detail && tab === "chat" && (
        <ChatTab
          demo={demo}
          messages={messages}
          draft={draft}
          setDraft={setDraft}
          busy={busy === "chat"}
          send={(text) =>
            void act("chat", async () => {
              const mine: ChatMessage = { id: `local-${Date.now()}`, role: "user", content: text, citations: [], meta: {}, created_at: new Date().toISOString() };
              setMessages((list) => [...list, mine]);
              setDraft("");
              try {
                const result = await api.chat(itemId, text);
                setMessages((list) => [...list, result.message]);
              } catch (cause) {
                setMessages((list) => list.filter((message) => message.id !== mine.id));
                setDraft(text);
                throw cause;
              }
            })
          }
        />
      )}
    </ReadingLayer>
  );
}

function Section({ title, children, extra }: { title: string; children: ReactNode; extra?: ReactNode }) {
  return (
    <section className="dsec">
      <div className="dsec-head">
        <h3 className="dsec-title mono">{title}</h3>
        {extra}
      </div>
      {children}
    </section>
  );
}

function AnalysisTab({ detail, demo, busy, analyze }: { detail: Detail; demo: boolean; busy: string | null; analyze: () => void }) {
  const data = detail.analysis;
  if (!data) {
    return (
      <div className="empty">
        <h3>{detail.analysis_status === "failed" ? "上次分析失败" : "还没有分析"}</h3>
        <p>{demo ? "当前是演示模式：分析会按关键词规则归类，不包含模型判断。" : "分析会给出摘要、事实与观点的区分，以及独立的技术意义和社区关注评估。"}</p>
        <div className="row">
          <Btn variant="primary" icon="spark" disabled={!!busy} onClick={analyze}>
            {busy === "analyze" ? <Spinner /> : null}分析这条
          </Btn>
        </div>
      </div>
    );
  }
  const evidence = data.evidence ?? {};
  const hasEvidence = Object.values(evidence).some((list) => list && list.length);
  return (
    <div className="stack" style={{ gap: 22 }}>
      {data.analyzer === "demo" && <div className="banner warn">这份解读由演示模式按规则生成，未经过模型判断。</div>}
      {data.flags && data.flags.length > 0 && (
        <div className="row wrap">
          {data.flags.map((flag) => (
            <Badge key={flag} tone="warn">
              {labels.flag[flag] ?? flag}
            </Badge>
          ))}
          {data.source_nature && <Badge>{labels.nature[data.source_nature] ?? data.source_nature}</Badge>}
          <span className="small muted">把握：{CONFIDENCE[data.confidence ?? ""] ?? "中"}</span>
        </div>
      )}
      {data.summary && (
        <Section title="摘要">
          {data.title_zh && <p className="secondary small title-zh">{data.title_zh}</p>}
          <p>{data.summary}</p>
        </Section>
      )}
      {data.key_points && data.key_points.length > 0 && (
        <Section title="关键观点">
          <ul className="plain-list">
            {data.key_points.map((point, index) => (
              <li key={index}>{point}</li>
            ))}
          </ul>
        </Section>
      )}
      <Section title="资料中的陈述（按性质区分）" extra={<span className="small muted">来自资料本身</span>}>
        {hasEvidence ? (
          <div className="evidence">
            <EvidenceBlock tone="fact" title="官方事实" items={evidence.facts} />
            <EvidenceBlock tone="opinion" title="作者观点" items={evidence.opinions} />
            <EvidenceBlock tone="community" title="社区讨论" items={evidence.community} />
          </div>
        ) : (
          <p className="small muted">资料中没有可分别归类的陈述。</p>
        )}
      </Section>
      <div className="ai-panel">
        <div className="ai-label mono">{data.analyzer === "demo" ? "演示模式" : "AI 分析"} · 这是模型的判断，不是事实陈述</div>
        <div style={{ whiteSpace: "pre-wrap" }}>{data.ai_analysis || "未生成。"}</div>
      </div>
      <div className="assess-grid">
        <Assessment kind="tech" level={detail.tech_level} reason={data.technical?.rationale} />
        <Assessment kind="pop" level={detail.pop_level} reason={data.popularity?.evidence} />
      </div>
      {data.follow_ups && data.follow_ups.length > 0 && (
        <Section title="后续值得关注">
          <ul className="plain-list">
            {data.follow_ups.map((question, index) => (
              <li key={index}>{question}</li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

function EvidenceBlock({ tone, title, items }: { tone: string; title: string; items?: string[] }) {
  return (
    <div className={`evidence-block ${tone}`}>
      <Badge tone={tone}>{title}</Badge>
      {items && items.length > 0 ? (
        <ul>
          {items.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      ) : (
        <p className="small muted" style={{ marginTop: 8 }}>
          无
        </p>
      )}
    </div>
  );
}

function Assessment({ kind, level, reason }: { kind: "tech" | "pop"; level: number | null; reason?: string | null }) {
  return (
    <div className={`assess ${kind}`}>
      <LevelMeter kind={kind} level={level} />
      {level === null ? <p className="small muted">{reason || "依据不足，未评估。"}</p> : <p className="small secondary">{reason}</p>}
    </div>
  );
}

function RelatedPanel({ detail, related, openItem, onUnlink }: { detail: Detail; related: (Item & { reason: string; kind: string })[]; openItem: (id: string) => void; onUnlink: (id: string) => void }) {
  const manual = detail.relations.filter((relation) => relation.kind === "user");
  return (
    <Section title="相关条目">
      {related.length === 0 && <p className="small muted">知识库中暂时没有发现相关的条目。</p>}
      {related.map((item) => (
        <div key={item.id} className="related-row">
          <a
            className="related-title"
            href={`#/item/${item.id}`}
            onClick={(event) => {
              event.preventDefault();
              openItem(item.id);
            }}
          >
            {item.title}
          </a>
          <span className="small muted related-reason">
            {item.reason}
            {manual.some((relation) => relation.target_id === item.id) && (
              <>
                {" · "}
                <a
                  href="#"
                  onClick={(event) => {
                    event.preventDefault();
                    onUnlink(item.id);
                  }}
                >
                  取消关联
                </a>
              </>
            )}
          </span>
        </div>
      ))}
    </Section>
  );
}

/** The cards on the knowledge tree this item is linked to, with what it gave each, and the case recorded from it. */
function KnowledgePanel({ knowledge }: { knowledge?: ItemKnowledge }) {
  const record = knowledge?.case;
  if (!knowledge || (knowledge.cards.length === 0 && !record)) {
    return (
      <Section title="在知识树里">
        <p className="small muted">这篇资料还没有进知识树。</p>
      </Section>
    );
  }
  return (
    <Section
      title="在知识树里"
      extra={
        <a
          className="small know-open"
          href="#/kb"
          onClick={(event) => {
            event.preventDefault();
            navigate("/kb");
          }}
        >
          打开知识树
        </a>
      }
    >
      {knowledge.cards.map((card) => (
        <div key={card.id} className="know-card">
          <a
            className="related-title know-title"
            href={`#/card/${card.id}`}
            onClick={(event) => {
              event.preventDefault();
              navigate(`/card/${card.id}`);
            }}
          >
            {card.name}
          </a>
          <span className="small muted related-reason">
            {[card.card_kind_label, card.path.join(" › ")].filter(Boolean).join(" · ")} · 共 {card.point_count} 条知识点
          </span>
          {card.points.length > 0 && (
            <ul className="know-points">
              {card.points.slice(0, SHOWN_POINTS).map((point) => (
                <li key={point.id}>
                  {point.text}
                  {point.stale && <span className="badge stale">过时</span>}
                </li>
              ))}
            </ul>
          )}
          {card.points.length > SHOWN_POINTS && (
            <span className="small muted related-reason">
              本篇给出 {card.points.length} 条，这里列出前 {SHOWN_POINTS} 条。
            </span>
          )}
        </div>
      ))}
      {record && (
        <div className="related-row">
          <a
            className="related-title know-title"
            href={`#/case/${record.id}`}
            onClick={(event) => {
              event.preventDefault();
              navigate(`/case/${record.id}`);
            }}
          >
            {record.title}
          </a>
          <span className="small muted related-reason">
            实践案例 · {record.team} · {record.points} 条
          </span>
        </div>
      )}
    </Section>
  );
}

/** How much text is read through to find a passage asked for from a card, in chunks of 8000 characters. */
const PASSAGE_CHUNKS = 8;

function SourceTab({
  detail,
  content,
  loadMore,
  readMore,
  passage,
  refetch,
  busy,
}: {
  detail: Detail;
  content: ItemContent | null;
  loadMore: () => void;
  readMore: () => Promise<void>;
  /** The passage a card asked for, when the sheet was opened from a point's 「原文」. */
  passage?: string | null;
  refetch: () => void;
  busy: string | null;
}) {
  const text = useRef<HTMLDivElement>(null);
  const snippet = useRef<HTMLDivElement>(null);
  const read = useRef(0);
  const [missing, setMissing] = useState(false);
  const full = detail.content_status === "fulltext";
  const method = detail.content?.method ?? "";

  // A passage asked for from a card is marked and brought into view. The text is read on as far as needed to
  // find it; when it is not in what was fetched, the page says so.
  useEffect(() => {
    read.current = 0;
    setMissing(false);
  }, [detail.id, passage]);
  useEffect(() => {
    if (!passage) return;
    for (const root of [text.current, snippet.current]) {
      if (!root) continue;
      const range = findPassage(root, passage);
      if (range) {
        markPassage(range);
        return;
      }
    }
    if (content === null) return; // on its way
    if (content.next_offset !== null && read.current < PASSAGE_CHUNKS) {
      read.current += 1;
      void readMore().catch(() => undefined);
      return;
    }
    setMissing(true);
    // readMore changes with every render and is only called
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [passage, content, detail.content_status]);

  return (
    <div className="stack" style={{ gap: 16 }}>
      {!full && (
        <div className="banner warn">
          {busy === "fetch"
            ? "正在获取全文…"
            : `${detail.content_status === "failed" ? "上次未能获取全文。" : "目前只有搜索引擎返回的摘要，尚未阅读全文。"} 点击上方的「获取全文」可以读取原文。`}
        </div>
      )}
      {missing && <div className="banner">已获取的文字里没有逐字找到这一段，它可能被改写过。右上角的按钮可以打开原网页。</div>}
      {detail.snippet && (
        <Section title={full ? "搜索摘要" : "摘要（未经全文核对）"}>
          <div className="quote" ref={snippet}>
            {detail.snippet}
          </div>
        </Section>
      )}
      {full && (
        <Section
          title={`正文 · 已获取 ${detail.content?.char_count ?? 0} 字 · ${METHOD_LABEL[method] ?? method}`}
          extra={
            <span className="row" style={{ gap: 10 }}>
              {detail.content?.error ? <span className="small warn-text">{detail.content.error}</span> : null}
              <Btn
                size="small"
                icon="doc"
                disabled={!!busy}
                onClick={refetch}
                title="重新读取原文。早先保存的正文是纯文本，重新获取后保留标题、列表和表格"
              >
                {busy === "fetch" ? <Spinner /> : null}重新获取
              </Btn>
            </span>
          }
        >
          <div ref={text}>
            {content === null ? (
              <Spinner />
            ) : content.format === "markdown" ? (
              <div className="md source-md">
                <Markdown text={content.text} />
              </div>
            ) : (
              <div className="quote long">{content.text}</div>
            )}
          </div>
          {content !== null && content.next_offset !== null && (
            <Btn onClick={loadMore} icon="doc">
              继续阅读
            </Btn>
          )}
        </Section>
      )}
    </div>
  );
}

function ExplainTab({ demo, explainer, loaded, basis, onGenerate, busy }: { demo: boolean; explainer: Explainer | null; loaded: boolean; basis: string; onGenerate: (force: boolean) => void; busy: boolean }) {
  if (!loaded) {
    return (
      <div className="sheet-loading">
        <Spinner large />
      </div>
    );
  }
  if (!explainer) {
    return (
      <div className="empty">
        <h3>生成一份技术讲解</h3>
        <p>{demo ? "演示模式只能整理资料要点和知识库中的关联，不会讲解原理。配置模型 API Key 后可以生成完整讲解。" : `将基于${basis}，讲解技术背景、核心原理、架构、创新点、与已有技术的关系，以及优势和局限。`}</p>
        <div className="row">
          <Btn variant="primary" icon="spark" disabled={busy} onClick={() => onGenerate(false)}>
            {busy ? <Spinner /> : null}生成讲解
          </Btn>
        </div>
      </div>
    );
  }
  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className={`banner ${explainer.generated_by === "demo" ? "warn" : ""}`}>
        <div className="grow">
          依据：{explainer.basis === "fulltext" ? "已获取全文" : "仅有搜索摘要"} · {explainer.generated_by === "demo" ? "演示模式生成，未经过模型讲解" : `由 ${explainer.model || "模型"} 生成`}
        </div>
        <Btn size="small" icon="refresh" disabled={busy} onClick={() => onGenerate(true)}>
          重新生成
        </Btn>
      </div>
      <Markdown text={explainer.markdown} />
    </div>
  );
}

function ChatTab({
  demo,
  messages,
  draft,
  setDraft,
  busy,
  send,
}: {
  demo: boolean;
  messages: ChatMessage[];
  draft: string;
  setDraft: (value: string) => void;
  busy: boolean;
  send: (text: string) => void;
}) {
  const end = useRef<HTMLDivElement | null>(null);
  const submit = () => {
    const text = draft.trim();
    if (!text || busy) return;
    send(text);
  };

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [messages.length, busy]);

  return (
    <div className="stack" style={{ gap: 14 }}>
      {demo && <div className="banner warn">演示模式无法基于资料回答问题，只能列出知识库中的相关条目。</div>}
      {messages.length === 0 && (
        <>
          <p className="secondary small">围绕这份资料继续提问。回答会优先依据已收录的内容，并标注出处；超出资料范围的部分会明确说明。</p>
          <div className="suggestions">
            {SUGGESTIONS.map((text) => (
              <button key={text} type="button" className="chip" onClick={() => send(text)}>
                {text}
              </button>
            ))}
          </div>
        </>
      )}
      <div className="chat">
        <AnimatePresence initial={false}>
          {messages.map((message) => (
            <motion.div
              key={message.id}
              className={`chat-message ${message.role}`}
              layout="position"
              initial={{ opacity: 0, y: 14, filter: "blur(6px)" }}
              animate={{ opacity: 1, y: 0, filter: "blur(0px)" }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.4, ease: EASE }}
            >
              {message.role === "assistant" ? (
                <>
                  <Markdown text={message.content} />
                  {message.citations.length > 0 && (
                    <div className="row" style={{ marginTop: 8, flexWrap: "wrap", gap: 6 }}>
                      {message.citations.map((source) => (
                        <a key={source.n} className="badge opinion" href={source.url} target="_blank" rel="noreferrer">
                          [{source.n}] {source.source_name || source.source_type}
                        </a>
                      ))}
                    </div>
                  )}
                  {message.meta.unknown_citations?.length ? <div className="small muted">回答中有 {message.meta.unknown_citations.length} 处引用未对应到已收录资料，已标注。</div> : null}
                </>
              ) : (
                message.content
              )}
            </motion.div>
          ))}
        </AnimatePresence>
        {busy && (
          <div className="row small muted">
            <Spinner /> 正在查阅资料…
          </div>
        )}
        <div ref={end} />
      </div>
      <div className="chat-input">
        <input
          className="input bare"
          value={draft}
          placeholder="例如：这项技术和 LangGraph 有什么区别？"
          aria-label="提问"
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.nativeEvent.isComposing) submit();
          }}
        />
        <Btn variant="primary" icon="arrow" disabled={busy || !draft.trim()} onClick={submit}>
          发送
        </Btn>
      </div>
    </div>
  );
}

function NoteEditor({ value, saved, onChange, onSave, saving }: { value: string; saved: boolean; onChange: (value: string) => void; onSave: () => void; saving: boolean }) {
  return (
    <Section title="我的笔记" extra={!saved ? <Btn size="small" variant="primary" disabled={saving} onClick={onSave}>保存</Btn> : saved && value ? <span className="small muted mono">已保存</span> : undefined}>
      <textarea className="textarea" value={value} placeholder="记录你的理解、疑问或联想…" onChange={(event) => onChange(event.target.value)} />
    </Section>
  );
}

function TopicEditor({ detail, options, onAdd, onRemove }: { detail: Detail; options: Topic[]; onAdd: (id: string) => void; onRemove: (id: string) => void }) {
  const linked = new Set(detail.topics.map((topic) => topic.id));
  return (
    <Section title="技术分类">
      <div className="row wrap" style={{ gap: 6 }}>
        {detail.topics.map((topic) => (
          <span key={topic.id} className="chip static">
            {topic.name}
            <span className="remove" role="button" title="移除" onClick={() => onRemove(topic.id)}>
              ×
            </span>
          </span>
        ))}
        <select
          className="select"
          aria-label="添加分类"
          value=""
          onChange={(event) => {
            if (event.target.value) onAdd(event.target.value);
          }}
        >
          <option value="">+ 添加分类</option>
          {options
            .filter((topic) => !linked.has(topic.id))
            .map((topic) => (
              <option key={topic.id} value={topic.id}>
                {topic.parent_id ? "　" : ""}
                {topic.name}
              </option>
            ))}
        </select>
      </div>
    </Section>
  );
}
