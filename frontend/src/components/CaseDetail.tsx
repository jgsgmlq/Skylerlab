import { useEffect, useState } from "react";
import { api } from "../api";
import { fmtDate } from "../format";
import { kbChanged } from "../kbEvents";
import { navigate } from "../router";
import { useApp } from "../store";
import type { KbCaseDetail } from "../types";
import { DocPlace, OriginalLink, Section } from "./CardDetail";
import { ReadingLayer } from "./ReadingLayer";
import { Badge, Banner, Btn, IconButton, Spinner } from "./ui";

/** A practice case in the reading layer: what a team set out to do, how, what came out, and what it says itself. */

/** How the backend begins the review of a case it turned down (services/kb.py): by the thresholds, or by age. */
const SIGNAL_REVIEW = "来源的 star 或引用没到门槛";
const STALE_REVIEW = "出处超过了半年";
export function CaseDetail({ caseId, onClose }: { caseId: string; onClose: () => void }) {
  const { run, openItem } = useApp();
  const [item, setItem] = useState<KbCaseDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Whether this page turned the case down just now, as opposed to the model's review before it was opened
  const [readerMarked, setReaderMarked] = useState(false);

  const read = () => api.kbCase(caseId).then(setItem);

  useEffect(() => {
    let cancelled = false;
    setItem(null);
    setError(null);
    setReaderMarked(false);
    read().catch((reason) => {
      if (!cancelled) setError(reason instanceof Error ? reason.message : String(reason));
    });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- read again when another case is opened
  }, [caseId]);

  if (error) return <ReadingLayer onClose={onClose} title="实践案例没有读到">{error}</ReadingLayer>;
  if (!item) {
    return (
      <ReadingLayer onClose={onClose} title="实践案例">
        <div className="sheet-loading">
          <Spinner />
        </div>
      </ReadingLayer>
    );
  }

  const rejected = item.status === "rejected";
  const article = item.item;
  // the 成稿 the case comes from, and the section it is written in
  const doc = item.doc;

  return (
    <ReadingLayer
      onClose={onClose}
      resetKey={item.id}
      title={item.title}
      tools={
        <>
          <Badge tone="opinion">实践案例</Badge>
          {rejected && <Badge tone="warn">已标为不是案例</Badge>}
        </>
      }
      meta={
        <>
          <span>{item.team}</span>
          <span>{fmtDate(item.published_at ?? item.created_at)}</span>
          {item.doc && (
            <span>
              成稿《{item.doc.title}》
              {item.doc.section ? ` §${item.doc.section}` : ""}
            </span>
          )}
          {article && (article.publisher_name || article.source_name) !== item.team && (
            <span>{article.publisher_name || article.source_name}</span>
          )}
          <span>用到 {item.cards.length} 张卡</span>
        </>
      }
      actions={
        <>
          <IconButton
            icon="star"
            on={item.starred}
            label={item.starred ? "取消星标" : "星标"}
            onClick={() => void run(() => api.patchCase(item.id, { starred: !item.starred }).then(setItem))}
          />
          {article && (
            <Btn size="small" icon="doc" onClick={() => openItem(article.id)}>
              打开文章
            </Btn>
          )}
          {doc && (
            <Btn
              size="small"
              icon="doc"
              onClick={() => navigate(`/doc/${doc.id}${doc.section ? `?s=${encodeURIComponent(doc.section)}` : ""}`)}
            >
              在成稿里看
            </Btn>
          )}
          <Btn
            size="small"
            onClick={() =>
              void run(
                () =>
                  api
                    .patchCase(item.id, { status: rejected ? "active" : "rejected" })
                    .then((next) => {
                      setReaderMarked(!rejected);
                      return next;
                    }),
                rejected ? "已恢复为实践案例" : "已记下：这不是实践案例",
              ).then(() => kbChanged())
            }
          >
            {rejected ? "这又是实践案例" : "这不是实践案例"}
          </Btn>
        </>
      }
    >
      <div className="stack k-sheet">
        {rejected && (
          <Banner tone="warn">
            {item.review?.startsWith(SIGNAL_REVIEW)
              ? `它的来源 star 或引用没到门槛，所以没有留在树上${item.review.slice(SIGNAL_REVIEW.length)}。门槛在偏好设置里，你也可以把它改回来。`
              : item.review?.startsWith(STALE_REVIEW)
                ? "它的出处超过了半年，所以没有留在树上。你也可以把它改回来。"
                : item.review && !readerMarked
                  ? `模型判断它不是实践案例：${item.review}。你可以改回来。`
                  : "你标了这不是实践案例。它不再出现在卡片的使用案例里，也不再计入案例。"}
          </Banner>
        )}
        {item.fields.length === 0 && <p className="small muted">这个案例还没有记录下内容。</p>}
        {item.fields.map((field) => (
          <Section key={field.key} title={field.label} count={field.points.length}>
            <ul className="k-points">
              {field.points.map((point) => (
                <li key={point.id} className={`k-point${point.starred ? " starred" : ""}`}>
                  <div className="k-point-line">
                    <p className="k-point-text">{point.text}</p>
                    <IconButton
                      icon="star"
                      on={point.starred}
                      label={point.starred ? "取消星标" : "星标这条"}
                      onClick={() => void run(() => api.patchPoint(point.id, { starred: !point.starred }).then(read))}
                    />
                  </div>
                  {(point.item || point.quote || point.docs.length > 0) && (
                    <div className="k-point-meta">
                      {point.item && <OriginalLink itemId={point.item.id} quote={point.quote} />}
                      {point.docs.map((place) => (
                        <DocPlace key={place.section.id} place={place} />
                      ))}
                      {point.quote && (
                        <details className="k-quote">
                          <summary>摘录</summary>
                          <p>{point.quote}</p>
                        </details>
                      )}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </Section>
        ))}

        <Section title="用到的概念卡" count={item.cards.length}>
          {item.cards.length === 0 && <p className="small muted">文章里没有认出已登记的概念。</p>}
          <div className="row wrap" style={{ gap: 6 }}>
            {item.cards.map((card) => (
              <button key={card.id} type="button" className="chip" onClick={() => navigate(`/card/${card.id}`)}>
                {card.name}
                <span className="small muted">{card.card_kind_label}</span>
              </button>
            ))}
          </div>
        </Section>
      </div>
    </ReadingLayer>
  );
}
