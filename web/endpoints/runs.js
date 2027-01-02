// endpoints/runs.js — 运行（/runs）怎么改写成页面的形状。运行是底座的，每一域的任务都在里面：扫描、研究、演示、导入、回顾。
import { local } from '../core/format.js';

// 一次运行在任务面板、课题的历史里的那一行。searches、reads、full 来自名单带的 stats
export function runRow(r) {
  return {
    id: r.id,
    type: r.type,
    scope: r.scope,
    status: r.status,
    depth: r.depth,
    q: r.question || '',
    started: local(r.started_at),
    finished: local(r.finished_at),
    pt: r.prompt_tokens,
    ct: r.completion_tokens,
    tt: r.total_tokens,
    err: r.error || '',
    events: null,
    searches: r.stats ? (r.stats.searches ?? null) : null,
    reads: r.stats ? (r.stats.reads ?? null) : null,
    full: r.stats ? (r.stats.fulltext_reads ?? null) : null,
    brief_counts: r.brief || null,
    since: r.previous ? r.previous.finished_at : null,
    digest: r.digest || '',
    started_at: r.started_at,
  };
}

// 一份运行详情里带的 stats 补到那一行上。keepOld：详情里没有的，留住行上原来的数（刷新名单时用）；不留就是 null
export function withStats(row, stats, keepOld) {
  if (!row || !stats) return row;
  row.searches = stats.searches ?? (keepOld ? row.searches : null);
  row.reads = stats.reads ?? (keepOld ? row.reads : null);
  row.full = stats.fulltext_reads ?? (keepOld ? row.full : null);
  return row;
}

// 新的在前
export function sortRuns(rows) {
  rows.sort((a, b) => String(b.started).localeCompare(String(a.started)));
  return rows;
}

// 一次运行的过程记录：[种类, 文字, 本地时间]
export const eventRows = (r) => (r.events || []).map((e) => [e.kind, e.message, local(e.created_at)]);
