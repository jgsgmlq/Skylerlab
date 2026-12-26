import { useEffect, useState, type CSSProperties } from "react";
import { api } from "../api";
import { fmtDate } from "../format";
import { navigate } from "../router";
import { useApp } from "../store";
import type { KbDocDetail, KbDocSection, KbDocStatement } from "../types";
import { ReadingLayer } from "./ReadingLayer";
import { Badge, Btn, Segmented, Spinner } from "./ui";

/** How much of a 成稿 is shown: every section, or only the statements an article showed to be 过时. */
type View = "all" | "stale";

/** How the reader keeps a section, and how a card names it in a link here: its number, else its title. */
function sectionKey(section: KbDocSection): string {
  return section.number || section.title;
}

function Statement({ line }: { line: KbDocStatement }) {
  const { openItem } = useApp();
  const ref = line.ref;
  const by = line.stale?.by;
  return (
    <li className={`k-dline${line.stale ? " stale" : ""}`}>
      <p className="k-dtext">{line.text}</p>
      {line.stale && (
        <p className="k-stale">
          <span className="badge stale">过时</span>
          <span>
            {by?.publisher_name && `${by.publisher_name} · `}
            {line.stale.why}
          </span>
        </p>
      )}
      <div className="k-point-meta">
        <button type="button" className="k-source" title={`打开卡片：${line.card.name}`} onClick={() => navigate(`/card/${line.card.id}`)}>
          {line.card.name}
        </button>
        {ref &&
          (ref.item_id ? (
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
            <a className="k-cite" href={ref.url} target="_blank" rel="noreferrer" title="在新标签页打开原文">
              [{ref.n}] {ref.title}
            </a>
          ))}
        {line.quote && <span className="k-dquote">「{line.quote}」</span>}
      </div>
    </li>
  );
}

function SectionRow({ section, view, lit }: { section: KbDocSection; view: View; lit: boolean }) {
  if (section.skipped) {
    return (
      <p className="k-dskip" style={{ "--level": Math.min(section.level, 4) } as CSSProperties}>
        {section.title}
        <span> 不抽：{section.skipped === "list" ? "参考文献" : "没有论断"}</span>
      </p>
    );
  }
  const stale = section.points.filter((line) => line.stale).length;
  const lines = view === "stale" ? section.points.filter((line) => line.stale) : section.points;
  return (
    <section
      className={`k-dsec${lit ? " lit" : ""}`}
      id={`doc-sec-${section.id}`}
      data-level={Math.min(section.level, 4)}
      style={{ "--level": Math.min(section.level, 4) } as CSSProperties}
    >
      <div className="k-dsec-head">
        {section.number && <span className="mono k-dnum">{section.number}</span>}
        <h4 className="k-dtitle">{section.title}</h4>
        <span className="small muted">
          {lines.length ? `${lines.length} 条知识点${stale ? ` · ${stale} 条过时` : ""}` : section.cases.length ? "" : "没有抽知识点"}
        </span>
      </div>
      {section.cases.length > 0 && (
        <div className="row wrap k-dcases">
          {section.cases.map((item) => (
            <button key={item.id} type="button" className="chip" title="打开实践案例" onClick={() => navigate(`/case/${item.id}`)}>
              {item.team}：{item.title}
            </button>
          ))}
        </div>
      )}
      {lines.length > 0 && (
        <ul className="k-dlines">
          {lines.map((line, index) => (
            <Statement key={`${line.id}-${index}`} line={line} />
          ))}
        </ul>
      )}
    </section>
  );
}

/** A 成稿 in the reading layer (ADR 0010): the text by its sections, and under each the statements read from it,
 *  with the card they are on and the reference they cite; a statement an article showed to be 过时 is marked. */
export function DocDetail({ docId, at, onClose }: { docId: string; at: string | null; onClose: () => void }) {
  const [doc, setDoc] = useState<KbDocDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>("all");
  // the section opened from a card, lit for a moment after it is scrolled to
  const [lit, setLit] = useState("");

  useEffect(() => {
    let cancelled = false;
    setDoc(null);
    setError(null);
    api
      .kbDoc(docId)
      .then((data) => {
        if (!cancelled) setDoc(data);
      })
      .catch((reason) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, [docId]);

  useEffect(() => {
    if (!doc || !at) return;
    const section = doc.sections.find((item) => sectionKey(item) === at);
    if (!section) return;
    // the section's heading to the top of what is read, under the sheet's head
    document.getElementById(`doc-sec-${section.id}`)?.scrollIntoView({ block: "start" });
    setLit(section.id);
    const timer = window.setTimeout(() => setLit(""), 2400);
    return () => window.clearTimeout(timer);
  }, [doc, at]);

  if (error) return <ReadingLayer onClose={onClose} title="成稿没有读到">{error}</ReadingLayer>;
  if (!doc) {
    return (
      <ReadingLayer onClose={onClose} title="成稿">
        <div className="sheet-loading">
          <Spinner />
        </div>
      </ReadingLayer>
    );
  }

  const stale = doc.counts.stale;
  const shown = view === "all" ? doc.sections : doc.sections.filter((section) => section.points.some((line) => line.stale));

  return (
    <ReadingLayer
      onClose={onClose}
      resetKey={doc.id}
      title={`成稿《${doc.title}》`}
      tools={
        <>
          {doc.edition && <Badge tone="tech">{doc.edition}</Badge>}
          {stale > 0 && <Badge tone="warn">{stale} 条过时</Badge>}
        </>
      }
      meta={
        <>
          {doc.dated_at && <span>{fmtDate(doc.dated_at)}</span>}
          <span>读入 {fmtDate(doc.imported_at)}</span>
          <span>{doc.counts.sections} 节</span>
          <span>{doc.counts.points} 条知识点 · {doc.counts.cards} 张卡</span>
          <span>{doc.counts.cases} 个实践案例</span>
        </>
      }
      actions={
        <>
          {stale > 0 && (
            <Segmented
              value={view}
              options={[
                { value: "all", label: "全部" },
                { value: "stale", label: "只看过时", title: `只看新一手文章标为过时的 ${stale} 条` },
              ]}
              onChange={(next) => setView(next as View)}
            />
          )}
          {doc.url && (
            <Btn size="small" icon="doc" onClick={() => window.open(doc.url, "_blank", "noreferrer")}>
              在飞书里看
            </Btn>
          )}
        </>
      }
    >
      <div className="stack k-sheet k-docpage">
        <p className="small muted k-doc-intro">
          按成稿的节排列。每条知识点带着它所在的卡和它引用的参考文献；被新一手文章标为过时的，带「过时」和原因。
        </p>
        {stale > 0 && view === "stale" && (
          <p className="small muted k-doc-intro">
            这一版有 {stale} 条知识点被新一手文章标为过时，分布在 {shown.length} 节里。
          </p>
        )}
        {shown.length === 0 && <p className="small muted">成稿里没有读到节。</p>}
        {shown.map((section) => (
          <SectionRow key={section.id} section={section} view={view} lit={lit === section.id} />
        ))}
      </div>
    </ReadingLayer>
  );
}
