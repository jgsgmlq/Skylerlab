// logic.js — 由主站中的关系计算下一站，漫游足迹仅保存在当前浏览器。

import { SRC, CASE } from './hub-data.js';

const hashN = (s) => { let h = 2166136261; for (const ch of String(s)) { h ^= ch.codePointAt(0); h = Math.imul(h, 16777619); } return h >>> 0; };
const itemsOf = (c) => [...new Set(c.points.flatMap((p) => p.src))];

// 附近能走的卡：共用来源 5 分，共用案例 3 分，同一支 2 分，取前 4 张，排除上一站；
// 再加一张「随风带来」（另一个顶层分支里这周新长的）；不足 3 张时从同一个顶层分支里补。
export function neighbours(cards, c, excludeId, trailLen = 0) {
  const myItems = new Set(itemsOf(c)), myCases = new Set(c.cases), myBranch = c.subId;
  const out = [];
  for (const o of cards) {
    if (o.id === c.id || o.id === excludeId) continue;
    const reasons = [];
    const shared = itemsOf(o).filter((s) => myItems.has(s));
    if (shared.length) reasons.push({ kind: 'source', label: `共用来源《${short(SRC[shared[0]].title, 20)}》` });
    const cases = o.cases.filter((x) => myCases.has(x));
    if (cases.length) reasons.push({ kind: 'case', label: `都用在案例「${short(CASE[cases[0]].title || cases[0], 16)}」` });
    if (o.subId === myBranch) reasons.push({ kind: 'branch', label: `同一支：${o.subName}` });
    if (!reasons.length) continue;
    out.push({ card: o, reasons, weight: reasons.reduce((a, r) => a + (r.kind === 'source' ? 5 : r.kind === 'case' ? 3 : 2), 0) });
  }
  out.sort((a, b) => b.weight - a.weight);
  const picked = out.slice(0, 4);
  const wind = cards.filter((o) => o.id !== c.id && o.id !== excludeId && o.branch !== c.branch && o.new && !picked.find((p) => p.card.id === o.id));
  if (wind.length) picked.push({ card: wind[hashN(c.id + trailLen) % wind.length], reasons: [{ kind: 'wind', label: '随风带来：另一片里今天新长的' }], weight: 0 });
  if (picked.length < 3) {
    const far = cards.filter((o) => o.id !== c.id && o.id !== excludeId && o.branch === c.branch && !picked.find((p) => p.card.id === o.id)).sort((a, b) => b.points.length - a.points.length);
    for (const o of far) { if (picked.length >= 3) break; picked.push({ card: o, reasons: [{ kind: 'branch', label: `同一片：${o.branchName}` }], weight: 0 }); }
  }
  return picked;
}
const short = (s, n) => (s.length > n ? s.slice(0, n - 1) + '…' : s);

// ── 足迹：浏览器本地存储 ────────────────────────────────────────────────
const KEY = 'hub.wander.footprints.v1';
export function loadFootprints() {
  try { const v = JSON.parse(localStorage.getItem(KEY) || 'null'); if (v && Array.isArray(v.visits)) return v; } catch (e) { /* 损坏就当没有 */ }
  return { visits: [] };
}
export function saveVisit(v) {
  const fp = loadFootprints();
  fp.visits.push({ ...v, at: new Date().toISOString() });
  if (fp.visits.length > 300) fp.visits = fp.visits.slice(-300);
  try { localStorage.setItem(KEY, JSON.stringify(fp)); } catch (e) { /* 存不下就不存 */ }
  return fp;
}
export function clearFootprints() { try { localStorage.removeItem(KEY); } catch (e) { /* ignore */ } return { visits: [] }; }
