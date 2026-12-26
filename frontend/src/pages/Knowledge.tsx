import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { NodeForm } from "../components/NodeForm";
import { PageHero } from "../components/PageHero";
import { Btn, Icon, Panel, Segmented, Skeleton } from "../components/ui";
import { fmtDate } from "../format";
import { onKbChanged } from "../kbEvents";
import { useReveal } from "../motion/useReveal";
import { navigate, usePageRoute } from "../router";
import { useApp } from "../store";
import { SOURCE_LABEL, type CardSource, type KbCases, type KbDocs, type KbNode, type KbProposal, type KbTree } from "../types";

/** What of the tree is shown: everything, only the new cards, or only what teams wrote about their own work. */
type Filter = "all" | "fresh" | "hand";

/** Whether a node passes the filter itself, or has something under it that does. */
function kept(node: KbNode, filter: Filter): boolean {
  if (filter === "all") return true;
  if (filter === "fresh") return !!node.has_fresh;
  if (node.kind === "case") return true; // a case is a team's own practice by definition
  if (node.kind === "card") return node.source === "hand";
  return (node.sources?.hand ?? 0) > 0 || (node.cases ?? 0) > 0;
}

function countKept(nodes: KbNode[], filter: Filter): number {
  return nodes.reduce((sum, node) => sum + (kept(node, filter) && node.kind !== "branch" ? 1 : 0) + countKept(node.children ?? [], filter), 0);
}

const KIND_LABEL: Record<KbProposal["kind"], string> = { split: "拆分", merge: "合并", rename: "改名", remove: "删除" };

/** Whether a node, or something under it, carries the name looked for. */
function matches(node: KbNode, needle: string): boolean {
  if (!needle) return true;
  const own = node.name.toLowerCase().includes(needle) || (node.name_en ?? "").toLowerCase().includes(needle);
  return own || (node.children ?? []).some((child) => matches(child, needle));
}

/** What a folded node holds: the model's one line on it, or else the names of its first children; then how many
 * cards and cases it holds, and where the cards come from. */
function summary(node: KbNode): string {
  const kids = node.children ?? [];
  const others = kids.filter((child) => child.kind !== "case");
  const names = others.slice(0, 4).map((child) => child.name);
  const head =
    node.lead ||
    (others.length > names.length ? `${names.join("、")} 等 ${others.length} 项` : names.join("、") || "还没有卡");
  const counts: string[] = [];
  if (node.cards) {
    counts.push(`${node.cards} 张卡`);
    for (const key of Object.keys(SOURCE_LABEL) as CardSource[]) {
      if (node.sources?.[key]) counts.push(`${SOURCE_LABEL[key]} ${node.sources[key]}`);
    }
  }
  if (node.kind === "branch" && node.cases) counts.push(`${node.cases} 个案例`);
  return counts.length ? `${head} · ${counts.join("、")}` : head;
}

interface RowProps {
  node: KbNode;
  open: Set<string>;
  filter: Filter;
  needle: string;
  adding: string | null;
  onToggle: (node: KbNode) => void;
  onCard: (node: KbNode) => void;
  onCase: (id: string) => void;
  onAdd: (node: KbNode | null) => void;
  reload: () => void;
}

/** One node and, when it is open, what hangs under it. The node stands above its children as their heading. */
function Row({ node, open, filter, needle, adding, onToggle, onCard, onCase, onAdd, reload }: RowProps) {
  if (needle && !matches(node, needle)) return null;
  if (!kept(node, filter)) return null;
  // under a filter what passes stands open, so that the reader sees the cards without opening every branch
  const showChildren = node.is_root || open.has(node.id) || filter !== "all";
  const kids = (node.children ?? []).filter((child) => kept(child, filter) && matches(child, needle));
  const expanded = showChildren && (kids.length > 0 || adding === node.id);
  const count = node.kind === "card" ? (node.children?.length ?? 0) : (node.cards ?? 0);

  return (
    <div className="k-node">
      <div className="k-self">
        {node.is_root ? (
          <div className="k-root">
            {node.name}
            {count ? <span className="k-count">{count} 张卡</span> : null}
          </div>
        ) : node.kind === "case" ? (
          <button
            type="button"
            className={`k-pill k-case${node.starred ? " k-starred" : ""}`}
            onClick={() => onCase(node.id)}
            title={node.team ? `${node.team} 的实践案例` : "实践案例"}
          >
            {node.name}
          </button>
        ) : (
          <>
            <button
              type="button"
              className={`k-pill ${node.kind === "card" ? "k-card" : "k-branch"}${node.fresh || node.new ? " k-fresh" : ""}${node.starred ? " k-starred" : ""}`}
              onClick={() => (node.kind === "card" ? onCard(node) : onToggle(node))}
              aria-expanded={node.kind === "card" ? undefined : showChildren}
              title={
                node.kind === "card"
                  ? `${node.card_kind_label}${node.points ? ` · ${node.points} 条知识点` : ""}`
                  : node.definition || undefined
              }
            >
              {node.name}
              {count ? <span className="k-count">{count}</span> : null}
            </button>
            {/* A card with cards under it folds like a branch: the pill opens the card, the arrow shows what is under it. */}
            {node.children?.length ? (
              <button
                type="button"
                className="k-toggle"
                onClick={() => onToggle(node)}
                aria-expanded={showChildren}
                aria-label={`${showChildren ? "收起" : "展开"}${node.name}的子项`}
              >
                {showChildren ? "▾" : "▸"}
              </button>
            ) : node.kind === "branch" ? (
              <span className="k-hint">还没有卡</span>
            ) : null}
          </>
        )}
        {node.kind === "branch" && (
          <button type="button" className="k-plus" title={`在${node.name}下面加一个分支或卡片`} aria-label={`在${node.name}下面加节点`} onClick={() => onAdd(node)}>
            +
          </button>
        )}
      </div>
      {!expanded && kids.length > 0 && <p className="k-sum">{summary(node)}</p>}
      {expanded && (
        <div className="k-children">
          {kids.map((child) => (
            <Row
              key={child.id}
              node={child}
              open={open}
              filter={filter}
              needle={needle}
              adding={adding}
              onToggle={onToggle}
              onCard={onCard}
              onCase={onCase}
              onAdd={onAdd}
              reload={reload}
            />
          ))}
          {adding === node.id ? (
            <div className="k-node k-form-row">
              <NodeForm parentId={node.id} onDone={reload} onCancel={() => onAdd(null)} />
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

/** The knowledge tree: the cards and branches around 搭建 and 测评, with the practice cases beside it. */
export function Knowledge() {
  const route = usePageRoute();
  const { run } = useApp();
  const scope = useRef<HTMLElement>(null);
  const [tree, setTree] = useState<KbTree | null>(null);
  const [cases, setCases] = useState<KbCases | null>(null);
  const [docs, setDocs] = useState<KbDocs | null>(null);
  const [failed, setFailed] = useState(false);
  const [filter, setFilter] = useState<Filter>(route.query.get("new") === "1" ? "fresh" : "all");
  const [q, setQ] = useState("");
  // the proposal whose 应用 or 忽略 is on its way
  const [deciding, setDeciding] = useState<string | null>(null);
  // The branches open besides the two roots, as many as the reader opened.
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [adding, setAdding] = useState<string | null>(null);

  const reload = () => {
    setAdding(null);
    void api
      .kbTree()
      .then((data) => {
        setTree(data);
        setFailed(false);
      })
      .catch(() => setFailed((was) => was || tree === null));
    void api.kbCases().then(setCases).catch(() => undefined);
    void api.kbDocs().then(setDocs).catch(() => undefined);
  };

  useEffect(() => {
    reload();
    // A sheet over this page renamed, moved, added or deleted something: the tree is read again.
    return onKbChanged(reload);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- read once when the page opens
  }, []);

  useReveal(scope, [tree]);

  const needle = q.trim().toLowerCase();
  const counts = tree?.counts;
  const proposals = tree?.proposals ?? [];
  // how many cards are out of the tree and why, as the words of one sentence: by the thresholds, by their age
  const outReasons = [
    counts?.retired?.signal ? `${counts.retired.signal} 张因 star 或引用没到门槛` : "",
    counts?.retired?.stale ? `${counts.retired.stale} 张因出处超过半年` : "",
  ]
    .filter(Boolean)
    .join("、");

  const toggle = (node: KbNode) => {
    if (node.is_root) return; // the two roots always stand open
    const opening = !open.has(node.id);
    setOpen((current) => {
      const next = new Set(current);
      if (!next.delete(node.id)) next.add(node.id);
      return next;
    });
    // A branch the machine grew has been seen once it is expanded: it is no longer 新增.
    if (opening && node.kind === "branch" && node.new) void api.openCard(node.id).then(reload).catch(() => undefined);
  };

  const decide = (proposal: KbProposal, what: "apply" | "dismiss") => {
    setDeciding(proposal.id);
    void run(
      async () => {
        await (what === "apply" ? api.applyProposal(proposal.id) : api.dismissProposal(proposal.id));
        reload();
      },
      what === "apply" ? `已${KIND_LABEL[proposal.kind]}：${proposal.branch}` : undefined,
    ).finally(() => setDeciding(null));
  };

  const addUnder = (node: KbNode | null) => {
    setAdding(node?.id ?? null);
    if (node && !node.is_root) setOpen((current) => new Set(current).add(node.id));
  };

  return (
    <main className="page-root" ref={scope}>
      <PageHero
        index="08"
        en="Knowledge"
        title="知识树"
        subtitle="Knowledge Tree"
        kicker={
          counts
            ? `${counts.cards} 张卡片 · ${counts.points} 条知识点 · ${counts.cases} 个实践案例${counts.stale ? ` · ${counts.stale} 条已过时` : ""}`
            : undefined
        }
        line="围绕搭建和测评，从一手文章和成稿里积累的概念卡和实践案例。"
        action={
          counts && counts.fresh > 0 ? (
            <Btn variant="primary" size="large" on={filter === "fresh"} onClick={() => setFilter(filter === "fresh" ? "all" : "fresh")}>
              {filter === "fresh" ? "看全部" : `只看新增的 ${counts.fresh} 张`}
            </Btn>
          ) : undefined
        }
        scene="roots"
        sceneData={{ canopy: true }}
      />

      <div className="page-inner">
        <div className="toolbar" data-reveal>
          <label className="search">
            <Icon name="search" />
            <input className="input" placeholder="找一张卡片…" aria-label="找一张卡片" value={q} onChange={(event) => setQ(event.target.value)} />
          </label>
          <Segmented
            value={filter}
            options={[
              { value: "all", label: "全部" },
              { value: "fresh", label: "只看新增", title: counts ? `${counts.fresh} 张机器刚建出来、你还没打开过的卡` : undefined },
              { value: "hand", label: "只看一手", title: "只看团队自己写的文章里得出的卡，和实践案例" },
            ]}
            onChange={(next) => setFilter(next as Filter)}
          />
          <span className="small muted toolbar-note">点卡片打开来读，点分支展开；收起的分支下面列着它的子项。</span>
        </div>

        {proposals.length > 0 && (
          <div data-reveal>
            <Panel title="待整理的建议" hint={`${proposals.length} 条`} idx="议" flush className="k-proposals">
              <ul className="k-proposal-list">
                {proposals.map((proposal) => (
                  <li key={proposal.id} className="k-proposal">
                    <div className="k-proposal-text">
                      <div className="k-proposal-title">{proposal.title}</div>
                      <div className="small muted k-proposal-where">{proposal.path.join(" › ")}</div>
                      {proposal.why ? <div className="small k-proposal-why">{proposal.why}</div> : null}
                      {proposal.kind === "split" ? (
                        <ul className="k-groups">
                          {(proposal.payload.groups ?? []).map((group) => (
                            <li key={group.name}>
                              <div>
                                <strong>{group.name}</strong>
                                <span className="small muted"> {group.definition}</span>
                              </div>
                              <div className="small muted">
                                {group.cards.length} 张：{group.cards.slice(0, 6).join("、")}
                                {group.cards.length > 6 ? " 等" : ""}
                              </div>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                    <div className="row k-proposal-actions">
                      <Btn size="small" variant="primary" disabled={deciding !== null} onClick={() => decide(proposal, "apply")}>
                        应用
                      </Btn>
                      <Btn size="small" disabled={deciding !== null} onClick={() => decide(proposal, "dismiss")}>
                        忽略
                      </Btn>
                    </div>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>
        )}

        <div className="grid12 work">
          <div className="col-8" data-reveal>
            <div className="k-panel">
              {tree === null && !failed && <Skeleton lines={6} title={false} />}
              {failed && <p className="small muted">知识树没有读到，请刷新页面。</p>}
              {tree && (
                <div className="k-tree">
                  {tree.roots.length === 0 && <p className="small muted">知识树还是空的。</p>}
                  {tree.roots.map((root) => (
                    <Row
                      key={root.id}
                      node={root}
                      open={open}
                      filter={filter}
                      needle={needle}
                      adding={adding}
                      onToggle={toggle}
                      onCard={(node) => navigate(`/card/${node.id}`)}
                      onCase={(id) => navigate(`/case/${id}`)}
                      onAdd={addUnder}
                      reload={reload}
                    />
                  ))}
                  {tree.roots.length > 0 && filter !== "all" && countKept(tree.roots, filter) === 0 && (
                    <p className="small muted k-none">{filter === "fresh" ? "没有待整理的新卡片。" : "还没有出一手文章的卡。"}</p>
                  )}
                </div>
              )}
              {outReasons && (
                <p className="small muted k-retired">
                  另有 {outReasons}，不在树里。
                  <a href="#/preferences">门槛在偏好设置里</a>，调低会回来。
                </p>
              )}
            </div>
          </div>

          <aside className="col-4 col-push">
            {docs && docs.docs.length > 0 && (
              <Panel title="成稿" hint={`${docs.docs.length} 篇`} idx="稿" reveal flush className="k-cases-panel">
                <ul className="k-cases">
                  {docs.docs.map((doc) => (
                    <li key={doc.id}>
                      <a
                        className="k-link"
                        href={`#/doc/${doc.id}`}
                        onClick={(event) => {
                          event.preventDefault();
                          navigate(`/doc/${doc.id}`);
                        }}
                      >
                        <span className="k-link-title">《{doc.title}》</span>
                        <span className="k-link-meta">
                          {[doc.edition, doc.dated_at ? fmtDate(doc.dated_at) : ""].filter(Boolean).join(" · ")} · {doc.counts.points} 条知识点 · {doc.counts.cards} 张卡
                          {doc.counts.stale ? ` · ${doc.counts.stale} 条过时` : ""}
                        </span>
                      </a>
                    </li>
                  ))}
                </ul>
              </Panel>
            )}
            <Panel title="实践案例" hint={cases ? `${cases.total} 个` : undefined} idx="案" reveal flush className="k-cases-panel">
              {cases === null ? (
                <Skeleton lines={4} title={false} />
              ) : cases.cases.length === 0 ? (
                <p className="small muted">还没有实践案例。一篇一手文章报告了某个团队自己搭了什么、怎么测的，才会记成一个案例。</p>
              ) : (
                <>
                  <ul className="k-cases">
                    {cases.cases.map((item) => (
                      <li key={item.id}>
                        <a className="k-link" href={`#/case/${item.id}`} onClick={(event) => {
                          event.preventDefault();
                          navigate(`/case/${item.id}`);
                        }}>
                          <span className="k-link-title">{item.title}</span>
                          <span className="k-link-meta">
                            {item.team} · {fmtDate(item.published_at ?? item.created_at)} · 用到 {item.cards.length} 张卡
                          </span>
                        </a>
                      </li>
                    ))}
                  </ul>
                  {cases.total > cases.cases.length && (
                    <p className="small muted k-more">共 {cases.total} 个，这里列出最新的 {cases.cases.length} 个。</p>
                  )}
                </>
              )}
            </Panel>
          </aside>
        </div>
      </div>
    </main>
  );
}
