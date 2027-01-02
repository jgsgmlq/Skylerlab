// endpoints/assemble.js — 启动时读到的回答，拼成页面脚本读的全局：HUB_DATA、HUB_COMMON、HUB_DOCS，和按需再读的 HUB_LAZY。
// 每一份怎么改写在各域的模块里（collect、knowledge、research、studio、me、runs），这里只管拼。
// 卡页、条目页、成稿、任务事件这些按需再读的走这里的 load*，读回来的记进同样的全局里，读过一次不再读。
import { get } from '../core/api.js';
import { local } from '../core/format.js';
import { brief, feed, issueRow, item, light } from './collect.js';
import { appliedRow, caseRow, proposalCounts, tree } from './knowledge.js';
import { backup, prefs, usageCall } from './me.js';
import { proposedQuestion, question, report, topicRow } from './research.js';
import { deck, deckRow, docIndex, docText } from './studio.js';
import { eventRows, runRow, sortRuns, withStats } from './runs.js';

/**
 * @param {Record<string, any>} R 启动时读到的回答，按名字（见 boot.js 的 STARTUP）
 * @param {any[]} reportsFull 每一份报告的全文和它自己的来源表（列表上的标题取自正文第一行）
 */
export function assemble(R, reportsFull) {
  /** @type {Record<string, any>} 页面脚本读的全部资料 */
  const D = (window.HUB_DATA = { cards: {}, case_details: {}, items: {}, item_index: {}, deck_details: {} });
  /** @type {Record<string, any>} 通用能力要的：任务、偏好、订阅源、用量 */
  const C = (window.HUB_COMMON = { events: {}, proposals: { counts: [], recent: [] } });
  /** @type {Record<string, any>} 每篇成稿，按 id */
  const DOCS = (window.HUB_DOCS = {});
  const briefs = (R.briefs.briefs || []).map(brief);
  // 首页那一期：最新写成文章的一期（没有文章的期只在往期里列记录）
  const homeIssue = briefs.find((b) => b.article) || briefs[0] || null;
  D.issues = briefs;
  D.home_issue = homeIssue ? homeIssue.id : null;
  D.latest_sources = homeIssue ? homeIssue.sources : [];
  D.latest_cited = homeIssue ? homeIssue.cited : [];
  const byId = {};
  briefs.forEach((b) => {
    byId[b.id] = b;
  });
  D.issues_all = (R.scans.runs || []).map((r) => issueRow(r, byId[r.id] ? byId[r.id].headline : ''));
  D.tree = tree(R.tree);
  D.cases = (R.cases.cases || []).map(caseRow);
  D.case_total = R.cases.total || 0;
  const idx = D.item_index;
  const remember = (c) => {
    if (!c || !c.id) return null;
    const it = light(c);
    idx[c.id] = Object.assign(idx[c.id] || {}, it);
    return idx[c.id];
  }; // 名单里的一行登记进 item_index
  D.worth = (R.worth.items || []).map(remember);
  D.recent30 = (R.recent30.items || []).map(remember);
  D.starred = (R.starred.items || []).map(remember);
  briefs.forEach((b) => b.background.forEach(remember));
  const st = R.status;
  D.status = {
    llm: st.llm || null,
    counts: st.counts || {},
    active_runs: st.active_runs || [],
    app: st.app || null,
    auto_scan: st.auto_scan,
    daily_scan_by: st.daily_scan_by,
    demo_mode: st.demo_mode,
    search: st.search || [],
  };
  D.counts = {
    items: (st.counts || {}).items || 0,
    items_7d: (st.counts || {}).items_7d || 0,
    opened: (st.counts || {}).opened || 0,
    starred: R.starred.total || 0,
    unopened7: R.worth.total || 0,
    reports: (st.counts || {}).reports || 0,
  };
  D.questions = {
    active: (R.questions.active || []).map(question),
    proposed: (R.questions.proposed || []).map(proposedQuestion),
  };
  D.leads = R.leads.leads || [];
  // 报告：名单来自 /runs，全文和来源表来自每份的 /runs/{id}；没读到全文的 md 留 null，打开时再读
  const full = {};
  (Array.isArray(reportsFull) ? reportsFull : []).forEach((d) => {
    if (d && d.id) full[d.id] = d;
  });
  D.reports = (R.research.runs || []).filter((r) => r.status === 'completed').map((r) => report(r, full[r.id]));
  D.run_stats = {};
  Object.values(full).forEach((d) => {
    D.run_stats[d.id] = d.stats || {};
  });
  D.decks = (R.decks.decks || []).map(deckRow);
  D.docs = R.docs.docs || [];
  D.reviews = R.reviews.reviews || []; // 写好的回顾，新的在前；页面按时间范围挑最新的一份
  D.docs.forEach((d) => {
    DOCS[d.id] = docIndex(d);
  });
  D.topics = R.topics.all || [];
  D.authors = R.authors.authors || [];
  window.HUB_HOME = R.home;

  // 通用能力
  C.prefs = prefs(R.prefs);
  C.feeds = (R.feeds.feeds || []).map(feed);
  C.presets = R.presets.presets || [];
  const runs = [
    ...(R.radar.runs || []),
    ...(R.research.runs || []),
    ...(R.slides.runs || []),
    ...((R.imports && R.imports.runs) || []),
    ...((R.reviewRuns && R.reviewRuns.runs) || []),
  ].map(runRow); // 导入成稿、写回顾也是一种运行
  runs.forEach((r) => withStats(r, D.run_stats[r.id], false));
  C.runs = sortRuns(runs);
  C.calls = (R.usage.calls || []).map(usageCall);
  C.topics = D.topics.map(topicRow);
  C.proposals = {
    counts: proposalCounts(D.tree.proposals),
    recent: (R.applied.proposals || []).map((p) => appliedRow(p, local(p.decided_at).slice(0, 16))),
  };
  const qs = [...(R.questions.active || []), ...(R.questions.proposed || [])].sort((a, b) =>
    String(b.created_at || '').localeCompare(String(a.created_at || ''))
  );
  C.questions = qs
    .slice(0, 40)
    .map((q) => ({ q: q.question, why: (q.rationale || '').slice(0, 80), origin: q.origin, status: q.status }));
  C.backups = (R.backups.backups || []).map(backup);

  // ── 按需再读的：都记进上面的全局，读过一次不再读 ──────────────────
  /** @type {Record<string, any>} */
  const L = (window.HUB_LAZY = {
    light,
    local,
    remember,
    sync() {
      if (window.HUB && window.HUB.syncItems) window.HUB.syncItems();
    },
  });
  const pending = {};
  const once = (key, fn) =>
    pending[key] ||
    (pending[key] = fn().catch((e) => {
      delete pending[key];
      throw e;
    }));
  L.loadCard = (/** @type {string} */ id) =>
    D.cards[id]
      ? Promise.resolve(D.cards[id])
      : once('card:' + id, () =>
          get(`/kb/nodes/${id}`).then((d) => {
            delete d.places;
            D.cards[id] = d;
            return d;
          })
        );
  // 几张卡一起读（一张约 20 毫秒；同时在路上最多 6 个，api.js 管着）
  L.loadCards = (ids) =>
    Promise.all([...new Set(ids.filter(Boolean))].map((id) => L.loadCard(id).catch(() => null))).then(() => undefined);
  L.loadCase = (/** @type {string} */ id) =>
    D.case_details[id]
      ? Promise.resolve(D.case_details[id])
      : once('case:' + id, () => get(`/kb/cases/${id}`).then((d) => (D.case_details[id] = d)));
  // 一条的详情加正文：正文一块一块地读（每块最多 7000 字），跟着 next_offset 读到完
  L.loadItem = (/** @type {string} */ id) =>
    D.items[id]
      ? Promise.resolve(D.items[id])
      : once('item:' + id, async () => {
          const d = await get(`/items/${id}`),
            it = item(d);
          D.items[id] = it;
          L.remember(d);
          let off = 0,
            text = '';
          for (let i = 0; i < 40; i++) {
            const c = await get(`/items/${id}/content`, { offset: off, max_chars: 7000 });
            text += c.text || '';
            if (!('next_offset' in c) || c.next_offset == null) {
              it.text_info = { status: c.status, error: c.error || '', total_chars: c.total_chars || 0 };
              break;
            }
            off = c.next_offset;
          }
          it.text = text;
          L.sync();
          return it;
        });
  // 重新读过原文以后，旧的那一份详情和加载它的那次约定都不能再用
  L.forgetItem = (/** @type {string} */ id) => {
    delete D.items[id];
    delete pending['item:' + id];
  };
  // 关联到的、名单上的别的条目：一次问 40 个
  L.loadIndex = (ids) => {
    const need = [...new Set(ids.filter(Boolean))].filter((x) => !idx[x]);
    const out = [];
    for (let i = 0; i < need.length; i += 40) out.push(need.slice(i, i + 40));
    return Promise.all(
      out.map((g) =>
        once('ids:' + g.join(','), () =>
          get('/items', { ids: g, page_size: 40 }).then((r) => {
            (r.items || []).forEach(L.remember);
            L.sync();
          })
        )
      )
    );
  };
  L.loadDoc = (/** @type {string} */ id) =>
    DOCS[id] && DOCS[id].loaded
      ? Promise.resolve(DOCS[id])
      : once('doc:' + id, () => get(`/kb/docs/${id}/text`).then((d) => (DOCS[id] = docText(d))));
  L.loadEvents = (/** @type {string} */ id) =>
    C.events[id]
      ? Promise.resolve(C.events[id])
      : once('ev:' + id, () =>
          get(`/runs/${id}/events`).then((r) => {
            const rows = eventRows(r);
            C.events[id] = rows;
            return rows;
          })
        );
  L.reloadDeck = (/** @type {string} */ id) => get(`/slides/decks/${id}`).then((d) => (D.deck_details[id] = deck(d)));
  L.mapDeck = deck;
  L.mapRun = runRow;
  L.reloadReviews = () =>
    get('/reviews').then((r) => {
      D.reviews = r.reviews || [];
    }); // 写好一份回顾后重读 // 生成中的演示：舞台隔几秒重读一遍；一份运行记 /runs 的行给各页用
  L.loadDeck = (/** @type {string} */ id) =>
    D.deck_details[id]
      ? Promise.resolve(D.deck_details[id])
      : once('deck:' + id, () => get(`/slides/decks/${id}`).then((d) => (D.deck_details[id] = deck(d))));
  L.loadReport = (/** @type {string} */ id) => {
    const r = D.reports.find((x) => x.id === id);
    if (!r) return Promise.reject(new Error('没有这份报告'));
    if (r.md != null) return Promise.resolve(r);
    return once('report:' + id, () =>
      get(`/runs/${id}`).then((d) => {
        r.md = d.report_md || '';
        r.sources = (d.result && d.result.sources) || [];
        withStats(
          C.runs.find((x) => x.id === id),
          d.stats,
          false
        );
        return r;
      })
    );
  };
  // 往期里只带了计数和行的一期：打开时读全文（文章、来源表）
  L.loadIssue = (/** @type {string} */ id) => {
    const b = D.issues.find((x) => x.id === id);
    if (!b) return Promise.reject(new Error('没有这一期'));
    if (!b.trimmed) return Promise.resolve(b);
    return once('issue:' + id, () =>
      get(`/runs/${id}`).then((d) => {
        Object.assign(b, brief(d), { trimmed: false });
        return b;
      })
    );
  };
  // 一次任务结束后（研究跑完了、扫描取消了）：重新读任务的名单，新的报告进成果，然后请各页重画自己。
  // 更新的是同一批全局：C.runs、D.issues_all、D.reports 原地替换；各页重画前要重新从全局里取，别用载入时拷走的那份
  L.refreshRuns = async () => {
    const [radar, research, slides, imports, reviews] = await Promise.all([
      get('/runs', { type: 'radar', limit: 100 }),
      get('/runs', { type: 'research', limit: 100 }),
      get('/runs', { type: 'slide', limit: 100 }),
      get('/runs', { type: 'import', limit: 100 }).catch(() => ({ runs: [] })),
      get('/runs', { type: 'review', limit: 100 }).catch(() => ({ runs: [] })),
    ]);
    const have = new Set(D.reports.map((x) => x.id));
    const full = await Promise.all(
      (research.runs || [])
        .filter((r) => r.status === 'completed' && r.has_report && !have.has(r.id))
        .map((r) => get(`/runs/${r.id}`).catch(() => null))
    );
    full.forEach((d) => {
      if (d && d.id) D.run_stats[d.id] = d.stats || {};
    });
    const rows = [
      ...(radar.runs || []),
      ...(research.runs || []),
      ...(slides.runs || []),
      ...(imports.runs || []),
      ...(reviews.runs || []),
    ].map(runRow);
    rows.forEach((r) => withStats(r, D.run_stats[r.id], true));
    C.runs.splice(0, C.runs.length, ...sortRuns(rows));
    const byId = {};
    D.issues.forEach((b) => {
      byId[b.id] = b;
    });
    D.issues_all.splice(
      0,
      D.issues_all.length,
      ...(radar.runs || []).map((r) => issueRow(r, byId[r.id] ? byId[r.id].headline : ''))
    );
    const H = window.HUB;
    (research.runs || [])
      .filter((r) => r.status === 'completed' && !have.has(r.id))
      .forEach((r) => {
        const d = full.find((x) => x && x.id === r.id);
        const rep = report(r, d);
        D.reports.push(rep);
        if (H && H.studio && H.studio.addReport && !H.studio.REPORTS.some((x) => x.id === r.id))
          H.studio.addReport(rep);
      });
    if (!H) return;
    ['common', 'explore', 'topics', 'studio'].forEach((k) => {
      if (H[k] && typeof H[k].runsChanged === 'function') H[k].runsChanged();
    });
  };
  // 写过以后（星标、笔记、看过）：接口回的是这条的详情，用它更新本地
  L.absorb = (d) => {
    const was = D.items[d.id],
      it = item(d);
    if (was) {
      it.text = was.text;
      it.text_info = was.text_info;
      Object.assign(was, it);
    }
    L.remember(d);
    L.sync();
    return D.items[d.id] || idx[d.id];
  };
}
