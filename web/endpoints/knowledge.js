// endpoints/knowledge.js — 知识域的接口怎么改写成页面的形状：树、实践案例、作者、整理建议。接口在 knowledge/router.py。

// 整棵树：根、还没定的建议、计数
export const tree = (t) => ({ roots: t.roots || [], proposals: t.proposals || [], counts: t.counts || {} });

// 一个实践案例在名单里的那一行
export const caseRow = (c) => ({
  id: c.id,
  team: c.team,
  title: c.title,
  focus: c.focus,
  status: c.status,
  published_at: c.published_at,
  item: c.item ? { id: c.item.id, title: c.item.title, url: c.item.url, source_name: c.item.source_name } : null,
  cards: (c.cards || []).map((x) => ({ id: x.id, name: x.name, card_kind_label: x.card_kind_label })),
});

// 整理建议还开着的，按种类数。接口只给还没定的（open）建议，已经应用、已经放下的历史接口没有给，这里不编
export const proposalCounts = (proposals) => {
  const open = {};
  proposals.forEach((p) => {
    const k = p.kind || '';
    open[k] = (open[k] || 0) + 1;
  });
  return Object.keys(open).map((k) => ({ status: 'open', kind: k, n: open[k] }));
};

// 一条已经应用的建议，在「最近整理」里的那一行
export const appliedRow = (p, at) => ({ t: p.title, k: p.kind, at });
