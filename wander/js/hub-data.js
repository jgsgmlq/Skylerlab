// Hub 的卡、来源和案例沿用原 ID，返回主站阅读时再按需加载详情。
// 只读取当前页面已有的数据，不写入 Hub 的缓存或调用远端接口。
const hub = window.WANDER_HUB || window.HUB;
const { D, library } = hub;
export const ISSUES = D.issues;
export const LEADS = D.leads;
export const AUTHORS = D.authors || [];   // 镜头「官方作者这个月」的名字
export const KIND_LABEL = hub.X.kindLabel;

export const SRC = Object.create(null);
function source(ref) {
  if (!ref) return;
  const id = ref.item_id || ref.id;
  if (!id) return;
  const it = { ...ref, ...D.item_index[id], ...D.items[id] };
  SRC[id] = {
    id, title: it.title || id, publisher: it.publisher_name || it.source_name || '',
    date: it.published_at ? hub.fmtMD(it.published_at) : '', url: it.url,
    first: !!it.first_hand, opened: !!it.opened_at,
  };
  return id;
}
library.ITEMS.forEach(source);
D.latest_sources.forEach(source);

// 启动时案例列表只带标题和关联卡。详细内容优先取已打开的案例，再查当天简报。
const inlineCases = new Map();
for (const issue of ISSUES) for (const line of issue.lines) {
  if (line.case?.fields && !inlineCases.has(line.case.id)) inlineCases.set(line.case.id, line.case);
}
export const CASE = Object.create(null);
for (const brief of D.cases) {
  const c = D.case_details[brief.id] || inlineCases.get(brief.id) || brief;
  CASE[c.id] = {
    id: c.id, title: c.title, team: c.team, focus: c.focus, item: source(c.item),
    points: (c.fields || []).flatMap(f => f.points.map(p => p.text)),
  };
}

// cardPool 返回的轻卡只含统计数字，离线树节点本身有知识点及引用。
const leaves = new Map(library.TREE.filter(r => r.n.kind === 'card').map(r => [r.n.id, r]));
const branchIds = new Map(library.TREE.filter(r => r.n.kind === 'branch').map(r => [[...r.path, r.n.name].join('/'), r.n.id]));
const heads = new Map();
const branches = new Map();
const unique = new Map(hub.cardPool().map(c => [c.id, c]));
const english = { 搭建: 'Build', 测评: 'Evaluate', 背景: 'Context', 模型: 'Models' };
export const ALL_CARDS = [];
for (const raw of unique.values()) {
  const row = leaves.get(raw.id);
  const c = { ...row?.n, ...raw };
  const path = row?.path || c.path || [];
  const rootName = path[0] || '其他';
  const branchName = path.slice(1).join(' › ') || rootName;
  const root = branchIds.get(rootName) || rootName;
  const sub = branchIds.get(path.join('/')) || path.join('/') || root;
  if (!heads.has(root)) heads.set(root, { id: root, name: rootName, en: english[rootName] || '', subs: [] });
  if (!branches.has(sub)) {
    const group = { id: sub, name: branchName, cards: [] };
    heads.get(root).subs.push(group);
    branches.set(sub, group);
  }

  const points = hub.cardPoints(c).map(p => ({
    text: p.text, src: [source(p.item)].filter(Boolean), stale: !!p.stale || p.state === 'stale',
  }));
  const cases = (c.used_in || []).map(u => {
    CASE[u.id] ??= { ...u, points: [] };
    return u.id;
  });
  const card = {
    id: c.id, name: c.name, zh: c.name_en || c.name,
    kind: c.card_kind_label || KIND_LABEL[c.card_kind] || '知识卡',
    lead: c.lead || c.definition || points[0]?.text || '',
    branch: root, sub, path: [...path], points, cases,
    // 轻量树节点没有逐条出处。保留实际统计用于标签和山高，关联推荐只用真实 ID。
    pointCount: points.length || Number(c.points) || 0,
    itemCount: Number(c.items) || 0,
    caseCount: cases.length || Number(c.cases) || 0,
    new: !!c.new, fresh: !!c.fresh, opened: !!(c.opened_at || c.opened),
    // /api/kb/tree 给每张卡的：被标过时的知识点数，这个月各官方作者撑起几篇（镜头的依据）
    staleCount: Number(c.stale) || 0, publishers: c.publishers || {},   // stale 这个名字 world.js 用来放「读到的知识点里有没有过时」
  };
  branches.get(sub).cards.push(card);
  ALL_CARDS.push(card);
}
export const BRANCHES = [...heads.values()];
export const SOURCES = Object.values(SRC);
export const CASES = Object.values(CASE);
