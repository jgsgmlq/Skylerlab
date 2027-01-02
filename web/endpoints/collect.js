// endpoints/collect.js — 收集域的接口怎么改写成页面的形状：资料、一期日报、订阅源。接口在后端的 collect/router.py。
// 页面脚本读的是改写后的全局（HUB_DATA、HUB_COMMON），字段和原型的 data.js、common-data.js 一样。
import { local, strip } from '../core/format.js';

// 资料的轻量行（名单里的一行）。summary 是模型读后的一句话
export const light = (c) => ({
  id: c.id,
  title: c.title,
  url: c.url,
  source_name: c.source_name,
  publisher: c.publisher || null,
  publisher_name: c.publisher_name || '',
  source_type: c.source_type,
  kind: c.kind,
  author: c.author,
  topics: c.topics || [],
  published_at: c.published_at,
  opened_at: c.opened_at,
  starred: !!c.starred,
  user_note: c.user_note || '',
  content_status: c.content_status,
  tech_level: c.tech_level,
  pop_level: c.pop_level,
  focus: c.focus,
  first_hand: !!c.first_hand,
  tree: c.tree || null,
  snippet: c.snippet || '',
  summary: (c.analysis && c.analysis.summary) || '',
});

// 报告、日报里引用到的一条来源
export const lightSrc = (s) => ({
  n: s.n,
  item_id: s.item_id,
  title: s.title,
  url: s.url,
  source_name: s.source_name,
  source_type: s.source_type,
  published_at: s.published_at,
  read_depth: s.read_depth,
});

// 一期日报：计数、树上的变化、背景消息、文章、来源表。没有标题的用第一条变化的文字
export function brief(b) {
  const r = b.result || {},
    br = r.brief || {},
    art = br.article || null,
    lines = br.lines || [],
    bg = br.background || [];
  return {
    id: b.id,
    headline: b.headline || (lines[0] ? strip(lines[0].text) : ''),
    started_at: b.started_at,
    finished_at: b.finished_at,
    status: b.status,
    trimmed: !!b.trimmed,
    late_minutes: b.late_minutes,
    scheduled_for: b.scheduled_for,
    total_tokens: b.total_tokens,
    items: b.items,
    analyzed: b.analyzed,
    counts: br.counts || { card_new: 0, case: 0, card_updated: 0, stale: 0, doc: 0, background: bg.length },
    lines,
    background: bg.map((c) => ({ id: c.id, title: c.title, url: c.url, source_name: c.source_name })),
    article: art ? { title: art.title, lead: art.lead, sections: art.sections || [], closing: art.closing } : null,
    digest: b.digest || '',
    digest_full: r.digest || '',
    sources: (r.sources || []).map(lightSrc),
    cited: r.cited || br.cited || [],
  };
}

// 一次扫描在往期里的那一行。没写标题的，用日报那一期的
export const issueRow = (r, headline) => ({
  id: r.id,
  status: r.status,
  headline: r.headline || headline || '',
  started_at: r.started_at,
  finished_at: r.finished_at,
  total_tokens: r.total_tokens,
  items: r.items,
  analyzed: r.analyzed,
  depth: r.depth,
  scheduled_for: r.scheduled_for,
  late_minutes: r.late_minutes,
  error: r.error || '',
});

// 一条资料的详情（/items/{id}）：轻量行上加分析、正文、关系和知识。正文另读，读之前是空串
export function item(d) {
  const it = light(d),
    k = d.knowledge || {};
  it.summary = (d.analysis && d.analysis.summary) || '';
  it.analysis = d.analysis || null;
  it.analysis_status = d.analysis_status || '';
  it.text = '';
  it.relations = d.relations || [];
  it.knowledge = { cards: k.cards || [], cases: k.case ? [k.case] : [] };
  it.mentions = (d.mentions || []).length;
  it.explainer_id = d.explainer_id || null;
  it.content = d.content || null;
  return it;
}

// 订阅源的一行
export const feed = (f) => ({
  id: f.id,
  name: f.name,
  url: f.url,
  publisher: f.publisher || null,
  enabled: !!f.enabled,
  origin: f.origin,
  status: f.last_status || '',
  error: f.last_error || '',
  fetched: local(f.last_fetched_at),
});
