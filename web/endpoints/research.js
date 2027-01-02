// endpoints/research.js — 课题域的接口怎么改写成页面的形状：课题、线索、报告、agent 提的问题。接口在 research/router.py。

// 课题在通用能力里的一行
export const topicRow = (t) => ({
  id: t.id,
  name: t.name,
  en: t.name_en || '',
  parent: t.parent_id,
  origin: t.origin,
  status: t.status,
  desc: (t.description || '').slice(0, 80),
});

// agent 盯着的一个问题（/agent-questions 的 active）
export const question = (q) => ({
  id: q.id,
  question: q.question,
  rationale: q.rationale,
  topic_id: q.topic_id,
  topic_name: q.topic_name,
  origin: q.origin,
  status: q.status,
  last_run_id: q.last_run_id,
  last_checked_at: q.last_checked_at,
  created_at: q.created_at,
  last_run: q.last_run || null,
});

// agent 提出来、还没人接的问题（/agent-questions 的 proposed）
export const proposedQuestion = (q) => ({
  id: q.id,
  question: q.question,
  rationale: q.rationale,
  created_at: q.created_at,
});

// 一份报告在成果里的那一行。名单来自 /runs，全文和来源表来自每份的 /runs/{id}；没读到全文的 md 留 null，打开时再读
export const report = (r, full) => ({
  id: r.id,
  question: r.question,
  status: r.status,
  depth: r.depth,
  started_at: r.started_at,
  finished_at: r.finished_at,
  report_chars: r.report_chars,
  total_tokens: r.total_tokens,
  sources: full ? (full.result && full.result.sources) || [] : null,
  md: full ? full.report_md || '' : null,
});
