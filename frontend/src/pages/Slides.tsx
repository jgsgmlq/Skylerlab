import {
  useEffect,
  useRef,
  useState,
  type DragEvent,
  type KeyboardEvent,
} from "react";
import { api } from "../api";
import { focusSection, Interlude } from "../components/Layout";
import { FIGURES } from "../components/Stardust";
import { PageHero } from "../components/PageHero";
import { SlideView } from "../components/SlideView";
import { Timeline } from "../components/Timeline";
import {
  Badge,
  Banner,
  Btn,
  Empty,
  Icon,
  IconButton,
  Panel,
  Skeleton,
  Spinner,
  StatusBadge,
  Switch,
} from "../components/ui";
import { fmtDate, fmtTokens, relative } from "../format";
import { resultOf, useRun } from "../hooks/useRun";
import { useReveal } from "../motion/useReveal";
import { navigate, useSearchParam } from "../router";
import { useApp } from "../store";
import type { DeckBrief, DeckDetail, Slide, SlideResult } from "../types";

const MIN_QUESTION = 4;
const ARM_FOR = 4000;

/** Deleting asks twice: the first click only arms the button, which stands down again on its own. */
function useArmed() {
  const [armed, setArmed] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const arm = (id: string) => {
    window.clearTimeout(timer.current);
    setArmed(id);
    timer.current = window.setTimeout(() => setArmed(null), ARM_FOR);
  };
  return {
    armed,
    arm,
    clear: () => (window.clearTimeout(timer.current), setArmed(null)),
  };
}

/** One page of the deck as a card: the page itself, and under it what it answers and what can be done with it. */
function SlideCard({
  slide,
  deck,
  first,
  last,
  busy,
  revising,
  reviseText,
  armed,
  asset,
  onMove,
  onRevise,
  onReviseText,
  onSubmit,
  onRemove,
}: {
  slide: Slide;
  deck: DeckDetail;
  first: boolean;
  last: boolean;
  busy: boolean;
  revising: boolean;
  reviseText: string;
  armed: boolean;
  asset: (file: string) => string;
  onMove: (step: number) => void;
  onRevise: () => void;
  onReviseText: (value: string) => void;
  onSubmit: () => void;
  onRemove: () => void;
}) {
  const spec = slide.spec;
  const open = Boolean(spec) && !revising;
  const waiting = slide.status === "queued" || slide.status === "running";

  if (!spec) {
    return (
      <article className="slidecard waiting" data-reveal>
        <header className="slidecard-head">
          <span className="idx mono">
            {String(slide.position).padStart(2, "0")}
          </span>
          <span className="slidecard-kind">
            {waiting ? "正在生成" : "没有做成"}
          </span>
          {waiting && <StatusBadge status={slide.status} />}
          <span className="grow" />
          {!waiting && (
            <>
              <IconButton
                icon="refresh"
                label="再试一次"
                disabled={busy}
                onClick={onRevise}
              />
              <IconButton
                icon="trash"
                label={armed ? "再点一次确认删除" : "删除这一页"}
                className={armed ? "danger" : undefined}
                onClick={onRemove}
              />
            </>
          )}
        </header>
        <div className="slidecard-stage placeholder">
          {waiting ? (
            <>
              <span className="spinner" />
              <span className="small secondary">{slide.question}</span>
              <span className="small muted">
                检索、截图和写作的过程显示在上方。
              </span>
            </>
          ) : (
            <Banner tone={slide.status === "failed" ? "danger" : "warn"}>
              {slide.status === "failed"
                ? `这一页没有做成：${slide.error}`
                : "这一页已取消。"}
            </Banner>
          )}
        </div>
        {!waiting && revising && (
          <ReviseForm
            value={reviseText}
            busy={busy}
            onChange={onReviseText}
            onSubmit={onSubmit}
          />
        )}
      </article>
    );
  }

  return (
    <article className="slidecard" data-reveal>
      <header className="slidecard-head">
        <span className="idx mono">
          {String(slide.position).padStart(2, "0")}
        </span>
        <span className="slidecard-kind">{spec.label}</span>
        {slide.mode === "demo" && <Badge tone="warn">演示模式</Badge>}
        {slide.flags.includes("unverified_values") && (
          <Badge
            tone="danger"
            title="图表或表格里的数值，在检索到的资料里没有找到"
          >
            数值待核对
          </Badge>
        )}
        {slide.flags.includes("no_source") && (
          <Badge
            tone="warn"
            title="这一页没有注明来源，内容可能不来自检索到的资料"
          >
            未注明来源
          </Badge>
        )}
        {slide.instruction && (
          <span className="small muted">按「{slide.instruction}」重做过</span>
        )}
        <span className="grow" />
        <span className="row" style={{ gap: 2 }}>
          <IconButton
            icon="arrow"
            label="上移"
            className="flip"
            disabled={first || busy}
            onClick={() => onMove(-1)}
          />
          <IconButton
            icon="arrow"
            label="下移"
            disabled={last || busy}
            onClick={() => onMove(1)}
          />
          <IconButton
            icon="refresh"
            label="按一句意见重新生成"
            on={revising}
            disabled={busy}
            onClick={onRevise}
          />
          <IconButton
            icon="trash"
            label={armed ? "再点一次确认删除" : "删除这一页"}
            className={armed ? "danger" : undefined}
            onClick={onRemove}
          />
        </span>
      </header>
      <button
        type="button"
        className="slidecard-stage"
        disabled={!open}
        onClick={() => navigate(`/slide/${slide.id}`)}
        aria-label="打开这一页的讲稿与来源"
        title={open ? "讲稿、来源和生成过程" : undefined}
      >
        <SlideView
          spec={spec}
          sources={slide.sources}
          theme={deck.theme}
          fonts={deck.fonts}
          ratio={deck.ratio}
          asset={asset}
          unsourced={slide.flags.includes("no_source")}
        />
      </button>
      <footer className="slidecard-foot">
        <span className="small secondary grow">{slide.question}</span>
        <span className="mono small muted">
          {relative(slide.created_at)} · {slide.sources.length} 条来源
        </span>
      </footer>
      {revising && (
        <ReviseForm
          value={reviseText}
          busy={busy}
          onChange={onReviseText}
          onSubmit={onSubmit}
        />
      )}
    </article>
  );
}

function ReviseForm({
  value,
  busy,
  onChange,
  onSubmit,
}: {
  value: string;
  busy: boolean;
  onChange: (value: string) => void;
  onSubmit: () => void;
}) {
  const enter = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      if (value.trim().length >= 2 && !busy) onSubmit();
    }
  };
  return (
    <div className="row revise" data-reveal>
      <input
        className="input"
        autoFocus
        value={value}
        placeholder="这一页哪里要改？例如：换成条形图；标题直接写数字"
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={enter}
      />
      <Btn
        variant="primary"
        size="small"
        disabled={value.trim().length < 2 || busy}
        onClick={onSubmit}
      >
        重新生成
      </Btn>
    </div>
  );
}

export function Slides() {
  const { run: perform, toast, status } = useApp();
  const scope = useRef<HTMLElement>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [deckParam, setDeckParam] = useSearchParam("deck");
  const [runParam, setRunParam] = useSearchParam("run");
  const { run: detail, events, error: runError } = useRun(runParam);

  const [decks, setDecks] = useState<DeckBrief[]>([]);
  const [deck, setDeck] = useState<DeckDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [question, setQuestion] = useState("");
  const [instruction, setInstruction] = useState("");
  const [title, setTitle] = useState("");
  const [revising, setRevising] = useState<string | null>(null);
  const [reviseText, setReviseText] = useState("");
  const { armed, arm, clear } = useArmed();

  const running = detail?.status === "queued" || detail?.status === "running";
  const result = resultOf<SlideResult>(detail);
  // the run in the address belongs to this deck only if it says so; another deck's run is not shown here
  const ownRun = detail && detail.deck_id === deckParam;
  const slideOfRun =
    ownRun && detail.slide_id
      ? deck?.slides.find((row) => row.id === detail.slide_id)
      : undefined;
  const busy = running || uploading;

  useReveal(scope, [deck, detail, revising]);

  useEffect(() => {
    void (async () => {
      try {
        const list = (await api.decks()).decks;
        setDecks(list);
        if (!deckParam) setDeckParam(list[0]?.id ?? null);
      } catch {
        /* the panels report connection problems on their own */
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!deckParam) {
      setDeck(null);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setRevising(null);
    void api
      .deck(deckParam)
      .then((next) => {
        if (cancelled) return;
        setDeck(next);
        setTitle(next.title);
      })
      .catch(() => {
        if (!cancelled) setDeck(null);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [deckParam]);

  // while a page is being made the deck is read again now and then, and once more when the run has ended:
  // the page's row is written as the run ends, after its last event
  const seen = useRef<{ id: string; status: string } | null>(null);
  useEffect(() => {
    const previous = seen.current;
    seen.current = detail ? { id: detail.id, status: detail.status } : null;
    if (
      detail &&
      previous?.id === detail.id &&
      previous.status !== detail.status &&
      deckParam
    ) {
      void api
        .deck(deckParam)
        .then(setDeck)
        .catch(() => undefined);
    }
  }, [detail, deckParam]);
  useEffect(() => {
    if (!running || !deckParam) return;
    const timer = window.setInterval(
      () =>
        void api
          .deck(deckParam)
          .then(setDeck)
          .catch(() => undefined),
      2500,
    );
    return () => window.clearInterval(timer);
  }, [running, deckParam]);

  const upload = (file: File) => {
    if (!/\.pptx$/i.test(file.name)) {
      toast("请上传 .pptx 文件；.potx 或 .ppt 请先另存为 .pptx", "error");
      return;
    }
    setUploading(true);
    void perform(async () => {
      try {
        const created = await api.uploadDeck(file);
        setDecks((await api.decks()).decks);
        setDeckParam(created.id);
        setDeck(created);
        setTitle(created.title);
        setRunParam(null);
        setRevising(null);
        toast(`模板已读取：${created.ratio}，原有 ${created.pages} 页`, "ok");
      } finally {
        setUploading(false);
      }
    });
  };

  const start = () =>
    void perform(async () => {
      if (!deck) return;
      const created = await api.addSlide(deck.id, {
        question: question.trim(),
        instruction: instruction.trim(),
      });
      setQuestion("");
      setInstruction("");
      setRevising(null);
      setRunParam(created.run.id);
      setDeck((current) =>
        current
          ? { ...current, slides: [...current.slides, created.slide] }
          : current,
      );
    });

  const openRevise = (slide: Slide) => {
    setRevising(revising === slide.id ? null : slide.id);
    setReviseText("");
  };

  const submitRevise = (slide: Slide) =>
    void perform(async () => {
      const created = await api.reviseSlide(slide.id, {
        instruction: reviseText.trim(),
      });
      setRevising(null);
      setReviseText("");
      setRunParam(created.run.id);
      setDeck((current) =>
        current
          ? {
              ...current,
              slides: current.slides.map((row) =>
                row.id === created.slide.id ? created.slide : row,
              ),
            }
          : current,
      );
    });

  const move = (slide: Slide, step: number) =>
    void perform(async () => {
      await api.patchSlide(slide.id, { position: slide.position + step });
      if (deck) setDeck(await api.deck(deck.id));
    });

  const remove = (slide: Slide) => {
    if (armed !== slide.id) {
      arm(slide.id);
      return;
    }
    clear();
    void perform(async () => {
      await api.deleteSlide(slide.id);
      if (deck) setDeck(await api.deck(deck.id));
    });
  };

  const toggleKeep = (next: boolean) =>
    void perform(async () => {
      if (deck)
        setDeck(await api.patchDeck(deck.id, { keep_template_slides: next }));
    });

  const saveTitle = () => {
    const next = title.trim();
    if (!deck || !next || next === deck.title) {
      setTitle(deck?.title ?? "");
      return;
    }
    void perform(async () => {
      const saved = await api.patchDeck(deck.id, { title: next });
      setDeck(saved);
      setTitle(saved.title);
      setDecks((rows) =>
        rows.map((row) =>
          row.id === saved.id ? { ...row, title: saved.title } : row,
        ),
      );
    });
  };

  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files?.[0];
    if (file && !busy) upload(file);
  };

  const web = status?.groups.web?.length ?? 0;
  const demo = status?.demo_mode ?? false;
  const done = deck?.done ?? 0;
  const asset = (file: string) => api.slideAsset(deck?.id ?? "", file);
  const slides = deck?.slides ?? [];

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="05"
        en="Slides"
        title="幻灯片"
        subtitle="Slides"
        line="上传一份 PPT 模板，每问一个问题生成一页。先查知识库和互联网，截图和图表优先，讲稿放进备注；导出后在 PowerPoint 里改。"
        action={
          <Btn
            variant="primary"
            size="large"
            icon={deck ? "slides" : "plus"}
            onClick={() =>
              focusSection(deck ? "slides-compose" : "slides-template")
            }
          >
            {deck ? "做一页" : "上传模板"}
          </Btn>
        }
        scene="lamina"
      />

      <div className="page-inner">
        <div className="grid12 work slides-work">
          <div className="col-4">
            <div className="sticky-col">
              <Panel
                title="模板"
                idx="A"
                id="slides-template"
                reveal
                actions={
                  deck && (
                    <Btn
                      size="small"
                      icon="plus"
                      onClick={() => picker.current?.click()}
                    >
                      换一份
                    </Btn>
                  )
                }
              >
                <input
                  ref={picker}
                  type="file"
                  accept=".pptx"
                  hidden
                  onChange={(event) => {
                    const file = event.currentTarget.files?.[0];
                    event.currentTarget.value = "";
                    if (file) upload(file);
                  }}
                />
                {!deck ? (
                  <label
                    className={`dropzone ${dragging ? "over" : ""}`}
                    onDragOver={(event) => {
                      event.preventDefault();
                      setDragging(true);
                    }}
                    onDragLeave={() => setDragging(false)}
                    onDrop={onDrop}
                  >
                    <Icon name="slides" />
                    <span className="dz-title">
                      {uploading ? "正在读取模板…" : "把 .pptx 模板拖到这里"}
                    </span>
                    <span className="dz-hint">
                      或点击选择文件。模板的版式、配色和字体会用在生成的每一页上。
                    </span>
                    {uploading && <Spinner />}
                  </label>
                ) : (
                  <div className="stack" style={{ gap: 14 }}>
                    <div className="tpl">
                      <span className="tpl-name">
                        {deck.template_name || "未命名模板"}
                      </span>
                      <div className="row wrap" style={{ gap: 6 }}>
                        <Badge>{deck.ratio ?? "自定义尺寸"}</Badge>
                        <Badge>原有 {deck.pages} 页</Badge>
                        <Badge>{deck.layouts.length} 个版式</Badge>
                      </div>
                    </div>
                    <div className="row between tpl-switch">
                      <span className="small secondary">
                        导出时保留模板原有页面
                      </span>
                      <Switch
                        on={deck.keep_template_slides}
                        onChange={toggleKeep}
                        label="导出时保留模板原有页面"
                      />
                    </div>
                    {decks.length > 1 && (
                      <div className="deck-list">
                        {decks.map((row) => (
                          <button
                            key={row.id}
                            type="button"
                            className={`deck-row ${row.id === deck.id ? "active" : ""}`}
                            onClick={() => setDeckParam(row.id)}
                          >
                            <span className="grow">
                              {row.title || row.template_name}
                            </span>
                            <span className="mono small muted">
                              {row.done}/{row.count} 页
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                    {uploading && (
                      <div className="row small muted">
                        <Spinner /> 正在读取新的模板…
                      </div>
                    )}
                  </div>
                )}
              </Panel>

              <Panel title="这一页讲什么" idx="B" id="slides-compose" reveal>
                <div className="stack" style={{ gap: 14 }}>
                  <textarea
                    className="textarea lg"
                    style={{ minHeight: 110 }}
                    value={question}
                    placeholder={
                      "例如：Anthropic 的 FDE 流程是怎么做的？\n或者：对比三种 Agent 评测方法的成本。"
                    }
                    onChange={(event) => setQuestion(event.target.value)}
                  />
                  <input
                    className="input"
                    value={instruction}
                    placeholder="要求（可选）：用柱状图对比、只讲流程、面向非技术听众…"
                    onChange={(event) => setInstruction(event.target.value)}
                  />
                  <Btn
                    variant="primary"
                    icon="slides"
                    block
                    disabled={
                      !deck || busy || question.trim().length < MIN_QUESTION
                    }
                    onClick={start}
                  >
                    {running ? "生成中…" : "生成这一页"}
                  </Btn>
                  {!deck && (
                    <p className="small muted">先在上方上传一份 PPT 模板。</p>
                  )}
                  {deck && demo && (
                    <p className="small muted">
                      演示模式：只从知识库摘要拼出一页要点，不经过模型。
                    </p>
                  )}
                  {deck && !demo && web === 0 && (
                    <p className="small muted">
                      联网检索未启用，这一页只查知识库。
                      <a href="#/preferences">到偏好设置开启网页搜索</a>
                    </p>
                  )}
                </div>
              </Panel>

              <Panel
                title="导出"
                idx="C"
                reveal
                actions={
                  deck &&
                  done > 0 && (
                    <a
                      className="btn primary small"
                      href={api.deckDownload(deck.id)}
                      download
                    >
                      <Icon name="download" />
                      下载 PPT
                    </a>
                  )
                }
              >
                {deck ? (
                  <div className="stack" style={{ gap: 12 }}>
                    <input
                      className="input bare lg"
                      value={title}
                      placeholder="这套幻灯片的名字"
                      aria-label="这套幻灯片的名字"
                      onBlur={saveTitle}
                      onKeyDown={(event) =>
                        event.key === "Enter" && event.currentTarget.blur()
                      }
                      onChange={(event) => setTitle(event.target.value)}
                    />
                    <p className="small muted">
                      已生成 {done} 页
                      {slides.length !== done &&
                        `，另有 ${slides.length - done} 页未完成`}
                      。文件用这个名字。
                      {deck.keep_template_slides
                        ? `模板原有的 ${deck.pages} 页排在最前面。`
                        : "模板原有的页面不带进文件。"}
                    </p>
                  </div>
                ) : (
                  <p className="small muted pad">
                    上传模板、生成页面之后，整套导出为一个 .pptx 文件，在
                    PowerPoint 里可以直接改。
                  </p>
                )}
              </Panel>
            </div>
          </div>

          <div className="col-8 col-push stack-lg">
            {!deckParam && !loading && decks.length === 0 && (
              <Empty
                title="从一份模板开始"
                actions={
                  <Btn
                    variant="primary"
                    icon="plus"
                    onClick={() => picker.current?.click()}
                  >
                    选择 .pptx 模板
                  </Btn>
                }
              >
                生成的每一页都沿用模板的版式、配色和字体。上传之后，写下问题，点「生成这一页」。
              </Empty>
            )}
            {deckParam && loading && !deck && <Skeleton title lines={4} />}
            {deckParam && !loading && !deck && (
              <Banner tone="danger">这套幻灯片打不开，可能已被删除。</Banner>
            )}
            {runError && <Banner tone="danger">{runError}</Banner>}

            {ownRun && detail && (
              <Panel
                title={detail.question}
                idx={
                  running
                    ? "进行中"
                    : detail.status === "completed"
                      ? "完成"
                      : "未完成"
                }
                hint={`${fmtDate(detail.created_at, true)} 发起 · ${detail.mode === "demo" ? "演示模式" : "模型生成"}${fmtTokens(detail) ? ` · ${fmtTokens(detail)}` : ""}`}
                reveal
                actions={
                  <>
                    {detail.mode === "demo" && (
                      <Badge tone="warn">演示模式</Badge>
                    )}
                    <StatusBadge status={detail.status} />
                    {running && (
                      <Btn
                        size="small"
                        onClick={() =>
                          void perform(() => api.cancelRun(detail.id))
                        }
                      >
                        取消
                      </Btn>
                    )}
                  </>
                }
              >
                {running && (
                  <div className="stack" style={{ gap: 14 }}>
                    <div className="row running-line">
                      <span className="spinner" />{" "}
                      正在检索、截图和写作，通常一两分钟。可以先看别的页。
                    </div>
                    <Timeline events={events} running={running} />
                  </div>
                )}
                {detail.status === "failed" && (
                  <Banner tone="danger">这一页没有做成：{detail.error}</Banner>
                )}
                {detail.status === "cancelled" && (
                  <Banner tone="warn">这一页已取消。</Banner>
                )}
                {detail.status === "completed" && result && (
                  <div className="stack" style={{ gap: 12 }}>
                    <p className="small secondary">
                      做完了：{slideOfRun?.spec?.label ?? "一页"}，引用{" "}
                      {result.validation.cited} 条资料
                      {result.validation.unverified_values.length > 0 &&
                        `；${result.validation.unverified_values.length} 个数值在资料里没有找到，这一页上已标出`}
                      。
                    </p>
                    <div className="row wrap">
                      {slideOfRun && (
                        <Btn
                          size="small"
                          icon="arrow"
                          onClick={() => navigate(`/slide/${slideOfRun.id}`)}
                        >
                          讲稿与来源
                        </Btn>
                      )}
                      <Btn
                        size="small"
                        variant="ghost"
                        onClick={() => focusSection("slides-compose")}
                      >
                        再问一页
                      </Btn>
                    </div>
                  </div>
                )}
              </Panel>
            )}

            {deck && slides.length === 0 && (
              <Empty title="还没有页面">
                在左侧写下这一页要回答的问题，点「生成这一页」。检索、截图和写作的过程会显示在这里。
              </Empty>
            )}
            {deck && slides.length > 0 && (
              <div className="slidestrip">
                {slides.map((slide, index) => (
                  <div key={slide.id} id={`slide-${slide.id}`}>
                    <SlideCard
                      slide={slide}
                      deck={deck}
                      first={index === 0}
                      last={index === slides.length - 1}
                      busy={busy}
                      revising={revising === slide.id}
                      reviseText={reviseText}
                      armed={armed === slide.id}
                      asset={asset}
                      onMove={(step) => move(slide, step)}
                      onRevise={() => openRevise(slide)}
                      onReviseText={setReviseText}
                      onSubmit={() => submitRevise(slide)}
                      onRemove={() => remove(slide)}
                    />
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <Interlude figure={FIGURES.slides} note="讲稿和来源在每一页的备注里，放映时观众看不到。" />
      </div>
    </main>
  );
}
