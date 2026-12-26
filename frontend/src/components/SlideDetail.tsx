import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { fmtDate, fmtTokens, tokenBreakdown } from "../format";
import { resultOf, useRun } from "../hooks/useRun";
import { useApp } from "../store";
import type { Slide, SlideDeck, SlideResult, SourceRef } from "../types";
import { Banner, Badge, Btn, Icon, Panel, Spinner, StatusBadge } from "./ui";
import { ReadingLayer } from "./ReadingLayer";
import { SlideView } from "./SlideView";
import { Timeline } from "./Timeline";

const DEPTH_LABEL: Record<string, string> = {
  snippet: "仅搜索摘要",
  kb: "知识库条目",
  fulltext: "已读全文",
};
const DEPTH_TONE: Record<string, string> = {
  snippet: "",
  kb: "ai",
  fulltext: "fact",
};

/** One page of a deck, opened over the page it was reached from: the page, what the presenter says, and where it all came from. `#/slide/<id>` */
export function SlideDetail({
  slideId,
  onClose,
}: {
  slideId: string;
  onClose: () => void;
}) {
  const [data, setData] = useState<{ slide: Slide; deck: SlideDeck } | null>(
    null,
  );
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const { toast } = useApp();

  useEffect(() => {
    let cancelled = false;
    setData(null);
    setError(null);
    void api
      .slide(slideId)
      .then((next) => {
        if (!cancelled) setData(next);
      })
      .catch((cause) => {
        if (!cancelled)
          setError(cause instanceof Error ? cause.message : "加载失败");
      });
    return () => {
      cancelled = true;
    };
  }, [slideId, reload]);

  const slide = data?.slide ?? null;
  const deck = data?.deck ?? null;
  const spec = slide?.spec ?? null;
  const { run, events, error: runError } = useRun(slide?.run_id ?? null);
  const running = slide?.status === "queued" || slide?.status === "running";
  const result = resultOf<SlideResult>(run);
  const unverified = result?.validation.unverified_values ?? [];

  // a page being made again is read once more when its run has ended, so the sheet shows the page it is now
  const followed = useRef<string | null>(null);
  useEffect(() => {
    if (!run || running || followed.current === run.id) return;
    followed.current = run.id;
    if (slide?.status === "queued" || slide?.status === "running")
      setReload((value) => value + 1);
  }, [run, running, slide?.status]);

  const download = deck && deck.done > 0 && (
    <a className="btn primary small" href={api.deckDownload(deck.id)} download>
      <Icon name="download" />
      下载整套 PPT
    </a>
  );

  return (
    <ReadingLayer
      onClose={onClose}
      resetKey={slideId}
      title={
        spec
          ? spec.title
          : slide
            ? slide.question
            : error
              ? "打不开这一页"
              : "加载中…"
      }
      tools={
        <>
          {spec && <Badge tone="ai">{spec.label}</Badge>}
          {slide?.mode === "demo" && <Badge tone="warn">演示模式</Badge>}
          {slide?.flags.includes("unverified_values") && (
            <Badge tone="danger">数值待核对</Badge>
          )}
          {slide?.flags.includes("no_source") && (
            <Badge tone="warn">未注明来源</Badge>
          )}
        </>
      }
      meta={
        slide && (
          <>
            <span>{fmtDate(slide.created_at, true)}</span>
            <span>
              第 {slide.position} 页{deck ? ` · ${deck.title}` : ""}
            </span>
            {run && fmtTokens(run) && (
              <span title={tokenBreakdown(run)}>{fmtTokens(run)}</span>
            )}
          </>
        )
      }
      actions={
        <>
          {slide && slide.status !== "completed" && (
            <StatusBadge status={slide.status} />
          )}
          {download}
          {slide && (
            <Btn
              size="small"
              onClick={() => {
                void navigator.clipboard?.writeText(spec?.notes ?? "").then(
                  () => toast("讲稿已复制", "ok"),
                  () => toast("没有复制成功", "error"),
                );
              }}
            >
              复制讲稿
            </Btn>
          )}
        </>
      }
    >
      {error && <Banner tone="danger">{error}</Banner>}
      {runError && <Banner tone="danger">{runError}</Banner>}
      {!slide && !error && (
        <div className="sheet-loading">
          <Spinner large />
        </div>
      )}
      {slide && (
        <div className="sheet-cols">
          <div className="sheet-main">
            {running && (
              <div className="stack" style={{ gap: 14 }}>
                <div className="row running-line">
                  <span className="spinner" /> 正在重新生成这一页…
                </div>
                <Timeline events={events} running={running} />
              </div>
            )}
            {!running && slide.status === "failed" && (
              <Banner tone="danger">这一页没有做成：{slide.error}</Banner>
            )}
            {!running && slide.status === "cancelled" && (
              <Banner tone="warn">这一页已取消。</Banner>
            )}
            {spec && (
              <SlideView
                spec={spec}
                sources={slide.sources}
                theme={deck?.theme}
                fonts={deck?.fonts}
                ratio={deck?.ratio}
                asset={(file) => api.slideAsset(deck?.id ?? "", file)}
                unsourced={slide.flags.includes("no_source")}
                className="sheet-slide"
              />
            )}
            {unverified.length > 0 && (
              <Banner tone="warn">
                这些数值在检索到的资料里没有找到，讲之前请核对：
                {unverified.join("、")}
              </Banner>
            )}
            {spec && (
              <Panel
                title="讲稿"
                idx="备注"
                hint="放映时观众看不到；导出后在 PowerPoint 的备注栏里"
              >
                <p className="dsec sv-notes">
                  {spec.notes || "这一页还没有讲稿。"}
                </p>
              </Panel>
            )}
            {events.length > 0 && (
              <details className="process">
                <summary className="mono">
                  这一页怎么做出来的（{events.length} 条记录）
                </summary>
                <div style={{ marginTop: 12 }}>
                  <Timeline events={events} running={running} />
                </div>
              </details>
            )}
          </div>
          <aside className="sheet-side">
            <div className="sheet-side-in">
              {slide.sources.length > 0 && (
                <Panel
                  title="来源"
                  idx="引用"
                  flush
                  hint={`${slide.sources.length} 条资料被这一页引用`}
                >
                  <div className="source-list">
                    {slide.sources.map((source: SourceRef) => (
                      <div key={source.n} className="source-row" data-reveal>
                        <span className="source-n mono">[{source.n}]</span>
                        <div className="source-main">
                          <a
                            className="source-title"
                            href={source.url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            {source.title}
                          </a>
                          <div
                            className="row small muted source-meta mono"
                            style={{ gap: 10 }}
                          >
                            <span>
                              {source.source_name || source.source_type}
                            </span>
                            {source.published_at && (
                              <span>{fmtDate(source.published_at)}</span>
                            )}
                            <Badge tone={DEPTH_TONE[source.read_depth] ?? ""}>
                              {DEPTH_LABEL[source.read_depth] ??
                                source.read_depth}
                            </Badge>
                            <a href={`#/item/${source.item_id}`}>知识库条目</a>
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </Panel>
              )}
              {spec?.figure && (
                <Panel title="截图来自" idx="图" flush hint="来源网页上的原图">
                  <div className="stack" style={{ gap: 8 }}>
                    {spec.figure.page_caption && (
                      <p className="small secondary">
                        网页上的图注：{spec.figure.page_caption}
                      </p>
                    )}
                    <a
                      className="btn small"
                      href={spec.figure.url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Icon name="external" />
                      打开来源网页
                    </a>
                  </div>
                </Panel>
              )}
            </div>
          </aside>
        </div>
      )}
    </ReadingLayer>
  );
}
