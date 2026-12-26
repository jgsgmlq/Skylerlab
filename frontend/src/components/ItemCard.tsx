import { useEffect, useState } from "react";
import { api } from "../api";
import { labels, relative } from "../format";
import { useApp } from "../store";
import type { Item } from "../types";
import { LevelMeter } from "./LevelMeter";
import { Badge, Icon, IconButton } from "./ui";

const SOURCE_TONE: Record<string, string> = { paper: "tech", repo: "opinion", model: "community", blog: "fact", news: "fact" };

interface Props {
  item: Item;
  why?: string;
  onChanged?: (item: Item) => void;
  showMeters?: boolean;
}

export function ItemCard({ item: initial, why, onChanged, showMeters = true }: Props) {
  const [item, setItem] = useState(initial);
  const { openItem, run, opened } = useApp();

  useEffect(() => setItem(initial), [initial]);

  const analysis = item.analysis;
  const summary = analysis?.summary || item.snippet;
  const sources = item.mention_count > 1 ? `被 ${item.mention_count} 个来源收录` : "";
  // Quiet in a list once it was opened. A list of what to read next leaves it out on the server's side.
  const seen = item.opened_at != null || opened.has(item.id);

  const toggleStar = () =>
    void run(async () => {
      const detail = await api.patchItem(item.id, { starred: !item.starred });
      setItem(detail);
      onChanged?.(detail);
    });

  return (
    <article className={`item ${item.status === "ignored" ? "ignored" : ""} ${seen ? "opened" : ""}`} onClick={() => openItem(item.id)} data-reveal>
      <div className="item-top mono">
        <span className="item-tags">
          {item.publisher_name && (
            <Badge tone="pub" title={`${item.publisher_name}自己发布的`}>
              {item.publisher_name}
            </Badge>
          )}
          <Badge tone={SOURCE_TONE[item.source_type] ?? ""}>{labels.source[item.source_type] ?? item.source_type}</Badge>
          {item.is_demo && <Badge tone="demo">示例条目</Badge>}
          {analysis && <Badge tone="ai">{analysis.analyzer === "demo" ? "规则整理" : "AI 分析"}</Badge>}
          {item.content_status === "fulltext" && <Badge tone="fact">已读全文</Badge>}
          {analysis?.flags?.includes("snippet_only") && <Badge title="分析只基于搜索摘要，未读全文">仅基于摘要</Badge>}
        </span>
        <span className="item-src">{item.source_name}</span>
        <span className="muted" title={item.published_at ?? undefined}>
          {relative(item.published_at) || "发布时间未知"}
        </span>
        {sources && (
          <span className="muted" title="同一内容被多个来源收录">
            {sources}
          </span>
        )}
        {item.starred && (
          <span className="star" title="已收藏">
            ★
          </span>
        )}
        {seen && (
          <span className="muted" title="打开过">
            看过{item.opened_at ? ` · ${relative(item.opened_at)}` : ""}
          </span>
        )}
        {item.status === "ignored" && <span className="muted">已忽略</span>}
      </div>
      <h3 className="item-title">
        {item.title}
        {why && <span className="why">{why}</span>}
      </h3>
      {summary && <p className="item-summary">{summary}</p>}
      <div className="item-foot">
        <div className="row item-tags" onClick={(event) => event.stopPropagation()}>
          {item.topics.slice(0, 4).map((topic) => (
            <a key={topic.id} className="chip static small" href={`#/library?topic=${topic.id}`}>
              {topic.name}
            </a>
          ))}
          {showMeters && (
            <>
              <LevelMeter kind="tech" level={item.tech_level} reason={analysis?.technical?.rationale} />
              <LevelMeter kind="pop" level={item.pop_level} reason={analysis?.popularity?.evidence} />
            </>
          )}
        </div>
        <div className="item-actions" onClick={(event) => event.stopPropagation()}>
          {item.analysis_status === "pending" && <span className="small muted">未分析</span>}
          <IconButton icon="star" label={item.starred ? "取消收藏" : "收藏"} on={item.starred} onClick={toggleStar} />
          <IconButton icon="external" label="打开原文" onClick={() => window.open(item.url, "_blank", "noopener,noreferrer")} />
        </div>
      </div>
      <span className="item-arrow" aria-hidden="true">
        <Icon name="arrow" />
      </span>
    </article>
  );
}

/** `featured` enlarges the first entry, so a list reads as a lead story followed by the rest. */
export function ItemList({
  items,
  onChanged,
  reasons,
  featured = false,
}: {
  items: Item[];
  onChanged?: (item: Item) => void;
  reasons?: Record<string, string>;
  featured?: boolean;
}) {
  return (
    <div className={`item-list ${featured ? "featured" : ""}`}>
      {items.map((item) => (
        <ItemCard key={item.id} item={item} onChanged={onChanged} why={reasons?.[item.id]} />
      ))}
    </div>
  );
}
