import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api";
import { fmtDate } from "../format";
import { kbChanged } from "../kbEvents";
import { sourceAddress } from "../lib/passage";
import { navigate } from "../router";
import { useApp } from "../store";
import type { KbCard, KbDocPlace, KbPoint } from "../types";
import { NodeForm } from "./NodeForm";
import { ReadingLayer } from "./ReadingLayer";
import { Badge, Banner, Btn, IconButton, Spinner } from "./ui";

type Edit = "rename" | "move" | "merge" | "delete" | "add" | null;
type Patch = { facet?: string; starred?: boolean; stale?: boolean };

export function Section({ title, count, children }: { title: string; count?: number; children: ReactNode }) {
  return (
    <section className="k-sec">
      <div className="k-sec-head">
        <h3 className="k-sec-title">{title}</h3>
        {count !== undefined && <span className="small muted">{count}</span>}
      </div>
      {children}
    </section>
  );
}

/** The article, the case or the card a line opens. */
export function Link({ title, meta, onOpen }: { title: string; meta: ReactNode; onOpen: () => void }) {
  return (
    <button type="button" className="k-link" onClick={onOpen}>
      <span className="k-link-title">{title}</span>
      <span className="k-link-meta">{meta}</span>
    </button>
  );
}

/** Where a 成稿 writes a statement: one chip names the text and the section and opens the 成稿 here, at that
 * section; beside it, the reference the sentence cites, opened in the library when it is there. */
export function DocPlace({ place }: { place: KbDocPlace }) {
  const { openItem } = useApp();
  const ref = place.ref;
  const where = place.section.number ? `§${place.section.number} ${place.section.title}` : place.section.title;
  const at = `/doc/${place.doc.id}?s=${encodeURIComponent(place.section.number || place.section.title)}`;
  const cite = ref && (
    ref.item_id ? (
      <a
        className="k-cite"
        href={`#/item/${ref.item_id}`}
        title={`打开出处条目：${ref.title}`}
        onClick={(event) => {
          event.preventDefault();
          openItem(ref.item_id as string);
        }}
      >
        [{ref.n}] {ref.title}
      </a>
    ) : (
      <a className="k-cite" href={ref.url} target="_blank" rel="noreferrer" title={`${ref.note}：在新标签页打开原文`}>
        [{ref.n}] {ref.title}
      </a>
    )
  );
  return (
    <span className="k-doc">
      <a
        className="k-doc-link"
        href={`#${at}`}
        title={`打开成稿《${place.doc.title}》，看这一节抽出的知识点`}
        onClick={(event) => {
          event.preventDefault();
          navigate(at);
        }}
      >
        <span>成稿《{place.doc.title}》</span>
        <span>{where}</span>
      </a>
      {cite}
    </span>
  );
}

/** 「原文」 on a point: the article's text, opened where the passage is that the point was taken from. */
export function OriginalLink({ itemId, quote }: { itemId: string; quote?: string | null }) {
  const address = sourceAddress(itemId, quote);
  return (
    <a
      className="k-original"
      href={`#${address}`}
      title="打开这篇文章的正文，并找到这一段"
      onClick={(event) => {
        event.preventDefault();
        navigate(address);
      }}
    >
      原文
    </a>
  );
}

/** The 过时 mark under a statement: why a newer first-hand article set it, where that article says so, and the
 *  reader's way to disagree. One click takes the mark off, and the machine does not put it back. */
export function StaleMark({ point, onKeep }: { point: KbPoint; onKeep: () => void }) {
  const mark = point.stale;
  if (!mark) return null;
  const source = mark.item?.publisher_name || mark.item?.source_name;
  return (
    <p className="k-stale">
      <span className="badge stale">过时</span>
      <span>
        {source && `${source} · `}
        {mark.why}
      </span>
      {mark.item && <OriginalLink itemId={mark.item.id} quote={mark.quote} />}
      <button type="button" className="k-keep" onClick={onKeep} title="去掉这个标记，机器以后不再标这一条">
        这不过时
      </button>
    </p>
  );
}

function PointRow({ point, card, onPatch }: { point: KbPoint; card: KbCard; onPatch: (point: KbPoint, body: Patch) => void }) {
  const { openItem } = useApp();
  const source = point.item;
  return (
    <li className={`k-point${point.starred ? " starred" : ""}${point.stale ? " stale" : ""}`}>
      <p className="k-point-text">{point.text}</p>
      <StaleMark point={point} onKeep={() => onPatch(point, { stale: false })} />
      <div className="k-point-meta">
        {source ? (
          <>
            <button type="button" className="k-source" title={`打开出处条目：${source.title}`} onClick={() => openItem(source.id)}>
              <span>{source.publisher_name || source.source_name}</span>
              <span>{fmtDate(source.published_at)}</span>
            </button>
            {/* the text where the passage is; 「摘录」 unfolds the passage here instead */}
            <OriginalLink itemId={source.id} quote={point.quote} />
          </>
        ) : null}
        {point.docs.map((place) => (
          <DocPlace key={place.section.id} place={place} />
        ))}
        {!source && point.docs.length === 0 && <span className="small muted">出处已不在</span>}
        <span className="badge">{point.state_label}</span>
        {point.quote && (
          <details className="k-quote">
            <summary>摘录</summary>
            <p>{point.quote}</p>
          </details>
        )}
        <span className="k-point-tools">
          <select
            className="select"
            aria-label="移到其他栏目"
            value={point.facet}
            onChange={(event) => onPatch(point, { facet: event.target.value })}
          >
            {card.facet_options.map((option) => (
              <option key={option.value} value={option.value}>
                栏目：{option.label}
              </option>
            ))}
          </select>
          <IconButton
            icon="star"
            on={point.starred}
            label={point.starred ? "取消星标" : "星标这条知识点"}
            onClick={() => onPatch(point, { starred: !point.starred })}
          />
        </span>
      </div>
    </li>
  );
}

/** A concept card in the reading layer: its facets of points, the articles behind it and the cases that use it. */
export function CardDetail({ cardId, onClose }: { cardId: string; onClose: () => void }) {
  const { run } = useApp();
  const [card, setCard] = useState<KbCard | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [edit, setEdit] = useState<Edit>(null);
  const [name, setName] = useState("");
  const [place, setPlace] = useState("");

  const read = () =>
    api.kbCard(cardId).then((data) => {
      setCard(data);
      setName(data.name);
      return data;
    });

  useEffect(() => {
    let cancelled = false;
    setCard(null);
    setError(null);
    setEdit(null);
    read()
      .then((data) => {
        // Opened for the first time: the card the machine made is no longer 待整理.
        if (data.fresh) {
          void api
            .openCard(data.id)
            .then(() => setCard((current) => (current?.id === data.id ? { ...current, fresh: false } : current)))
            .catch(() => undefined);
        }
      })
      .catch((reason) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- read again when another card is opened
  }, [cardId]);

  const save = (action: () => Promise<unknown>, message?: string) =>
    run(async () => {
      await action();
      setEdit(null);
      await read();
      kbChanged();
    }, message);

  if (error) return <ReadingLayer onClose={onClose} title="卡片没有读到">{error}</ReadingLayer>;
  if (!card) {
    return (
      <ReadingLayer onClose={onClose} title="卡片">
        <div className="sheet-loading">
          <Spinner />
        </div>
      </ReadingLayer>
    );
  }

  const points = card.facets.reduce((sum, facet) => sum + facet.points.length, 0);
  const start = (which: Exclude<Edit, null>) => {
    setPlace("");
    setEdit(which);
  };
  const cardsElsewhere = card.places.filter((place_) => card.children.every((child) => child.id !== place_.id));

  return (
    <ReadingLayer
      onClose={onClose}
      resetKey={card.id}
      title={card.name}
      tools={
        <>
          <Badge tone="tech">{card.card_kind_label}</Badge>
          {card.fresh && <Badge tone="warn">待整理</Badge>}
          {card.tags.map((tag) => (
            <span key={tag} className="chip static">
              {tag}
            </span>
          ))}
        </>
      }
      meta={
        <>
          <span>{card.path.join(" › ")}</span>
          <span>{points} 条知识点</span>
          {card.articles.length > 0 && <span>{card.articles.length} 篇来源</span>}
          {card.docs.length > 0 && <span>{card.docs.length} 篇成稿</span>}
          <span>{card.used_in.length} 个使用案例</span>
        </>
      }
      actions={
        <>
          <IconButton
            icon="star"
            on={card.starred}
            label={card.starred ? "取消星标" : "星标"}
            onClick={() => void save(() => api.patchNode(card.id, { starred: !card.starred }))}
          />
          <Btn size="small" icon="plus" onClick={() => start("add")}>
            加子节点
          </Btn>
          <Btn size="small" icon="pen" onClick={() => start("rename")}>
            改名
          </Btn>
          <Btn size="small" icon="layers" onClick={() => start("move")}>
            移动
          </Btn>
          <Btn size="small" icon="link" onClick={() => start("merge")}>
            合并
          </Btn>
          <Btn size="small" icon="trash" onClick={() => start("delete")}>
            删除
          </Btn>
        </>
      }
    >
      <div className="stack k-sheet">
        {edit === "rename" && (
          <Banner
            actions={
              <>
                <Btn size="small" variant="primary" disabled={!name.trim() || name.trim() === card.name} onClick={() => void save(() => api.patchNode(card.id, { name: name.trim() }), "已改名")}>
                  保存
                </Btn>
                <Btn size="small" onClick={() => setEdit(null)}>
                  取消
                </Btn>
              </>
            }
          >
            <input className="input" autoFocus aria-label="新的名字" value={name} onChange={(event) => setName(event.target.value)} />
          </Banner>
        )}
        {edit === "move" && (
          <Banner
            actions={
              <>
                <Btn size="small" variant="primary" disabled={!place} onClick={() => void save(() => api.patchNode(card.id, { parent_id: place }), "已移动")}>
                  移到这里
                </Btn>
                <Btn size="small" onClick={() => setEdit(null)}>
                  取消
                </Btn>
              </>
            }
          >
            <select className="select" aria-label="移到哪里" value={place} onChange={(event) => setPlace(event.target.value)}>
              <option value="">选择位置</option>
              {card.places.map((spot) => (
                <option key={spot.id} value={spot.id}>
                  {spot.path}
                </option>
              ))}
            </select>
          </Banner>
        )}
        {edit === "merge" && (
          <Banner
            tone="warn"
            actions={
              <>
                <Btn
                  size="small"
                  variant="danger"
                  disabled={!place}
                  onClick={() =>
                    void run(async () => {
                      await api.mergeNode(card.id, place);
                      navigate(`/card/${place}`);
                    }, `已合并到「${card.places.find((spot) => spot.id === place)?.name ?? ""}」`)
                  }
                >
                  合并过去
                </Btn>
                <Btn size="small" onClick={() => setEdit(null)}>
                  取消
                </Btn>
              </>
            }
          >
            <span>这张卡的知识点、来源和案例都并到另一张卡里，这张卡离开知识树。</span>
            <select className="select" aria-label="合并到哪张卡" value={place} onChange={(event) => setPlace(event.target.value)}>
              <option value="">选择另一张卡</option>
              {cardsElsewhere.map((spot) => (
                <option key={spot.id} value={spot.id}>
                  {spot.path}
                </option>
              ))}
            </select>
          </Banner>
        )}
        {edit === "delete" && (
          <Banner
            tone="danger"
            actions={
              <>
                <Btn
                  size="small"
                  variant="danger"
                  onClick={() =>
                    void run(async () => {
                      await api.deleteNode(card.id);
                      kbChanged();
                      onClose();
                    }, `已删除「${card.name}」`)
                  }
                >
                  确认删除
                </Btn>
                <Btn size="small" onClick={() => setEdit(null)}>
                  取消
                </Btn>
              </>
            }
          >
            <span>删除后这张卡离开知识树，它下面的节点上移，机器不会再把它建出来。知识点跟着一起离开。</span>
          </Banner>
        )}
        {edit === "add" && (
          <Banner>
            <NodeForm
              parentId={card.id}
              onDone={() => {
                setEdit(null);
                void read();
                kbChanged();
              }}
              onCancel={() => setEdit(null)}
            />
          </Banner>
        )}

        {card.lead && <p className="k-lead">{card.lead}</p>}
        {points === 0 && !edit && <p className="small muted">这张卡还没有知识点。之后的一手文章讲到它时，会往里填。</p>}
        {card.facets.map((facet) => (
          <Section key={facet.key} title={facet.label} count={facet.points.length}>
            <ul className="k-points">
              {facet.points.map((point) => (
                <PointRow
                  key={point.id}
                  point={point}
                  card={card}
                  onPatch={(target, body) =>
                    void run(async () => {
                      await api.patchPoint(target.id, body);
                      await read();
                      kbChanged();
                    })
                  }
                />
              ))}
            </ul>
          </Section>
        ))}

        <Section title="相关文章与仓库" count={card.articles.length}>
          {card.articles.length === 0 && card.docs.length === 0 && <p className="small muted">还没有来源。</p>}
          {card.docs.map((doc) => (
            <Link key={doc.id} title={`成稿《${doc.title}》`} meta="读者自己的成稿，看每一节抽出的知识点" onOpen={() => navigate(`/doc/${doc.id}`)} />
          ))}
          {card.articles.map((item) => (
            <Link
              key={item.id}
              title={item.title}
              meta={`${item.publisher_name || item.source_name} · ${fmtDate(item.published_at)}`}
              onOpen={() => navigate(`/item/${item.id}`)}
            />
          ))}
        </Section>

        <Section title="使用案例" count={card.used_in.length}>
          {card.used_in.length === 0 && <p className="small muted">还没有团队报告过用它做了什么。</p>}
          {card.used_in.map((item) => (
            <Link key={item.id} title={item.title} meta={`${item.team} · ${fmtDate(item.published_at ?? item.created_at)}`} onOpen={() => navigate(`/case/${item.id}`)} />
          ))}
        </Section>

        {card.children.length > 0 && (
          <Section title="子卡" count={card.children.length}>
            <div className="row wrap" style={{ gap: 6 }}>
              {card.children.map((child) => (
                <button
                  key={child.id}
                  type="button"
                  className="chip"
                  onClick={() => navigate(`/card/${child.id}`)}
                >
                  {child.name}
                  {child.fresh && <span className="k-new">新增</span>}
                </button>
              ))}
            </div>
          </Section>
        )}
      </div>
    </ReadingLayer>
  );
}
