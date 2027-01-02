// boot.js — 页面唯一用 <script src> 读的脚本。先写一行「正在读今天的库…」，并行读启动要用的数据，
// 拼成 window.HUB_DATA / HUB_COMMON / HUB_DOCS（字段和原型的 data.js、common-data.js、docs-text.js 一样，页面代码照旧读），
// 再按原型原来的顺序注入别的脚本，最后把那一行拿掉。读不到就换一行说清楚，给「再试一次」。
// 卡页、条目页、成稿、任务事件这些按需再读的也走这里的 load*，读回来的记进同样的全局里，读过一次不再读。
(function () {
  const API_SRC = 'api.js';
  const ORDER = [
    'app.js',
    'entrance.js',
    'library.js',
    'explore.js',
    'topics.js',
    'studio.js',
    'paths.js',
    'common.js',
    'atmosphere.js',
  ];
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) =>
    String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const WD = ['日', '一', '二', '三', '四', '五', '六'];
  const pad = (n) => String(n).padStart(2, '0');
  // 接口的 UTC 时间串 → 本地时间串「YYYY-MM-DD HH:MM:SS」（和原型里 runs、feeds 的写法一样），读的人看到的是自己钟上的数
  const local = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    return isNaN(d)
      ? ''
      : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  };
  const strip = (s) =>
    String(s || '')
      .replace(/\[\d+\]/g, '')
      .trim();

  // 纸先定下来，启动那一下不闪亮纸（和 app.js 的 initialTheme 是同一套判断）
  (function theme() {
    const p = new URLSearchParams(location.search).get('theme');
    let t = null;
    if (p === 'dark' || p === 'light') t = p;
    else {
      try {
        const s = localStorage.getItem('hub-prototype-theme');
        if (s === 'dark' || s === 'light') t = s;
      } catch (e) {
        /* 有的浏览器不让存 */
      }
    }
    document.documentElement.dataset.theme =
      t || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  })();
  // 刊头：今天的日子；第几期 = 写成的日报有几期
  function mast(n) {
    const d = new Date();
    $('#mast-date').textContent = `${d.getFullYear()}.${pad(d.getMonth() + 1)}.${pad(d.getDate())}`;
    $('#mast-wd').textContent = `星期${WD[d.getDay()]}`;
    $('#mast-no').textContent = `No. ${n}`;
  }
  function fail(err) {
    const b = $('#boot');
    if (!b) return;
    b.className = 'boot mono err';
    b.innerHTML = `库没读出来：${esc(err && err.message ? err.message : err)}。<a href="${esc(location.pathname + location.search + location.hash)}">再试一次</a>`;
  }
  function inject(src) {
    return new Promise((res, rej) => {
      const s = document.createElement('script');
      s.src = src;
      s.async = false;
      s.onload = () => res();
      s.onerror = () => rej(new Error(`没读到 ${src}`));
      document.head.appendChild(s);
    });
  }

  async function main() {
    await inject(API_SRC);
    const API = window.HUB_API,
      get = API.get;
    // 读不到也不碍着启动的那几样：失败了就是空（页面那一节写没有），别的一样读了才有页面
    const opt = (p, fallback) =>
      p.then(
        (v) => v,
        () => fallback
      );
    const P = {
      status: get('/system/status'),
      briefs: get('/briefs', { scope: 'industry', limit: 100, full: 1 }),
      scans: get('/radar/runs', { scope: 'industry', limit: 100 }),
      tree: get('/kb/tree'),
      cases: get('/kb/cases', { limit: 12 }),
      authors: opt(get('/kb/authors', { days: 30 }), { authors: [] }),
      worth: get('/items', { unopened: 1, page_size: 14, days: 7, sort: 'attention' }),
      recent30: get('/items', { unopened: 1, page_size: 14, days: 30, sort: 'attention' }),
      starred: get('/items', { starred: 1, page_size: 12 }),
      questions: get('/agent-questions'),
      leads: get('/leads'),
      research: get('/runs', { type: 'research', limit: 100 }),
      radar: get('/runs', { type: 'radar', limit: 100 }),
      slides: get('/runs', { type: 'slide', limit: 100 }),
      imports: get('/runs', { type: 'import', limit: 100 }),
      reviews: get('/reviews'),
      reviewRuns: get('/runs', { type: 'review', limit: 100 }),
      decks: get('/slides/decks'),
      docs: get('/kb/docs'),
      topics: get('/topics'),
      prefs: get('/preferences'),
      feeds: get('/feeds'),
      presets: get('/radar/presets'),
      usage: opt(get('/usage', { days: 30, tz: -new Date().getTimezoneOffset() }), { calls: [] }),
      backups: opt(get('/backups'), { backups: [] }),
      applied: opt(get('/kb/proposals', { status: 'applied', limit: 6 }), { proposals: [] }),
      home: /nodashboard/.test(location.search) ? null : opt(get('/dashboard', { days: 7 }), null), // 首页的访问记在 /dashboard 里；检查线上页面时带上 ?nodashboard，不记
    };
    const R = {};
    await Promise.all(
      Object.keys(P).map(async (k) => {
        R[k] = await P[k];
      })
    );
    // 每一份报告的全文和它自己的来源表（列表上的标题取自正文第一行）。成稿在启动时只带节标题（搜索面板要索引），正文打开时才读
    const reportsFull = await opt(
      Promise.all(
        (R.research.runs || [])
          .filter((r) => r.has_report)
          .slice(0, 20)
          .map((r) => get('/runs/' + r.id))
      ),
      []
    );

    assemble(R, reportsFull, API.get);
    mast(window.HUB_DATA.issues.length);
    for (const f of ORDER) await inject(f);
    if (window.HUB) window.HUB.LZ = window.HUB_LAZY; // assemble 内建立的卡片、来源等详情加载器
    const b = $('#boot');
    if (b) b.remove();
  }

  // ── 适配：接口的一份 → 原型全局里的样子 ───────────────────────────────
  // 资料的轻量行（名单里的一行）。summary 是模型读后的一句话
  const light = (c) => ({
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
  const lightSrc = (s) => ({
    n: s.n,
    item_id: s.item_id,
    title: s.title,
    url: s.url,
    source_name: s.source_name,
    source_type: s.source_type,
    published_at: s.published_at,
    read_depth: s.read_depth,
  });
  // 一次日报：计数、树上的变化、背景消息、文章、来源表。没有标题的用第一条变化的文字
  function brief(b) {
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
  // 一次运行在任务面板、课题的历史里的那一行。searches、reads、full 来自名单带的 stats
  function runRow(r) {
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
  // 成稿：名单里带的节标题（搜索面板要索引）。正文和引用表打开时才读，见下面的 docText 和 loadDoc
  function docIndex(d) {
    return {
      id: d.id,
      title: d.title,
      url: d.url,
      edition: d.edition,
      dated_at: d.dated_at,
      imported_at: d.imported_at,
      chars: d.chars,
      loaded: false,
      sections: (d.sections || []).map((s) => ({
        id: s.id,
        no: s.number || '',
        t: s.title || '',
        lv: s.level || 1,
        x: null,
        pts: null,
        cards: null,
      })),
      refs: null,
    };
  }
  // 成稿的正文（/kb/docs/{id}/text）：每一节的文字、导入时读出的知识点数和落在几张卡上、引用表。字段和原型的 docs-text.js 一样。
  // 抓取时带进来的文档标题行（没有节号、正文以 <title> 开头）不算一节
  function docText(d) {
    return {
      id: d.id,
      title: d.title,
      url: d.url,
      edition: d.edition,
      dated_at: d.dated_at,
      imported_at: d.imported_at,
      chars: d.chars,
      loaded: true,
      sections: (d.sections || [])
        .filter((s) => !(!s.number && (s.text || '').trim().startsWith('<title>')))
        .map((s) => ({
          id: s.id,
          no: s.number || '',
          t: s.title || '',
          lv: s.level || 1,
          x: s.text || '',
          pts: s.points || 0,
          cards: s.cards || 0,
        })),
      refs: (d.refs || []).map((r) => ({ n: r.n, t: r.title, u: r.url, note: r.note, item: r.item_id })),
    };
  }
  // 一套演示：每一页的问题、要求，和页面上画的（标题、要点、图、表）。图是 /slides/decks/{id}/assets/{file} 的 png
  function deck(d) {
    return {
      id: d.id,
      title: d.title,
      template_name: d.template_name,
      ratio: d.ratio,
      count: d.count,
      created_at: d.created_at,
      size: d.size || null,
      theme: d.theme || null,
      pages: (d.slides || []).map((s) => {
        const sp = s.spec || {};
        return {
          id: s.id,
          q: s.question || '',
          req: s.instruction || '',
          label: sp.label || '',
          spec: sp,
          status: s.status,
          err: s.error || '',
          sources: s.sources || [],
          run_id: s.run_id || null,
        };
      }),
    }; // run_id：这一页是哪一次任务做的，失败了舞台上有它才能重做
  }
  function item(d) {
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

  function assemble(R, reportsFull, API_GET) {
    const D = (window.HUB_DATA = { cards: {}, case_details: {}, items: {}, item_index: {}, deck_details: {} });
    const C = (window.HUB_COMMON = { events: {}, proposals: { counts: [], recent: [] } });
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
    D.issues_all = (R.scans.runs || []).map((r) => ({
      id: r.id,
      status: r.status,
      headline: r.headline || (byId[r.id] ? byId[r.id].headline : ''),
      started_at: r.started_at,
      finished_at: r.finished_at,
      total_tokens: r.total_tokens,
      items: r.items,
      analyzed: r.analyzed,
      depth: r.depth,
      scheduled_for: r.scheduled_for,
      late_minutes: r.late_minutes,
      error: r.error || '',
    }));
    D.tree = { roots: R.tree.roots || [], proposals: R.tree.proposals || [], counts: R.tree.counts || {} };
    D.cases = (R.cases.cases || []).map((c) => ({
      id: c.id,
      team: c.team,
      title: c.title,
      focus: c.focus,
      status: c.status,
      published_at: c.published_at,
      item: c.item ? { id: c.item.id, title: c.item.title, url: c.item.url, source_name: c.item.source_name } : null,
      cards: (c.cards || []).map((x) => ({ id: x.id, name: x.name, card_kind_label: x.card_kind_label })),
    }));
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
      active: (R.questions.active || []).map((q) => ({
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
      })),
      proposed: (R.questions.proposed || []).map((q) => ({
        id: q.id,
        question: q.question,
        rationale: q.rationale,
        created_at: q.created_at,
      })),
    };
    D.leads = R.leads.leads || [];
    // 报告：名单来自 /runs，全文和来源表来自每份的 /runs/{id}；没读到全文的 md 留 null，打开时再读
    const full = {};
    (Array.isArray(reportsFull) ? reportsFull : []).forEach((d) => {
      if (d && d.id) full[d.id] = d;
    });
    D.reports = (R.research.runs || [])
      .filter((r) => r.status === 'completed')
      .map((r) => {
        const d = full[r.id];
        return {
          id: r.id,
          question: r.question,
          status: r.status,
          depth: r.depth,
          started_at: r.started_at,
          finished_at: r.finished_at,
          report_chars: r.report_chars,
          total_tokens: r.total_tokens,
          sources: d ? (d.result && d.result.sources) || [] : null,
          md: d ? d.report_md || '' : null,
        };
      });
    D.run_stats = {};
    Object.values(full).forEach((d) => {
      D.run_stats[d.id] = d.stats || {};
    });
    D.decks = (R.decks.decks || []).map((d) => ({
      id: d.id,
      title: d.title,
      template_name: d.template_name,
      ratio: d.ratio,
      count: d.count,
      pages: d.pages,
      done: d.done,
      created_at: d.created_at,
      updated_at: d.updated_at,
    }));
    D.docs = R.docs.docs || [];
    D.reviews = R.reviews.reviews || []; // 写好的回顾，新的在前；页面按时间范围挑最新的一份
    D.docs.forEach((d) => {
      DOCS[d.id] = docIndex(d);
    });
    D.topics = R.topics.all || [];
    D.authors = R.authors.authors || [];
    window.HUB_HOME = R.home;

    // 通用能力
    const prefs = Object.assign({}, R.prefs.preferences || {});
    delete prefs.seeded_feeds;
    prefs._updated_at = R.prefs.updated_at || null;
    C.prefs = prefs;
    C.feeds = (R.feeds.feeds || []).map((f) => ({
      id: f.id,
      name: f.name,
      url: f.url,
      publisher: f.publisher || null,
      enabled: !!f.enabled,
      origin: f.origin,
      status: f.last_status || '',
      error: f.last_error || '',
      fetched: local(f.last_fetched_at),
    }));
    C.presets = R.presets.presets || [];
    const runs = [
      ...(R.radar.runs || []),
      ...(R.research.runs || []),
      ...(R.slides.runs || []),
      ...((R.imports && R.imports.runs) || []),
      ...((R.reviewRuns && R.reviewRuns.runs) || []),
    ].map(runRow); // 导入成稿、写回顾也是一种运行
    runs.forEach((r) => {
      const s = D.run_stats[r.id];
      if (s) {
        r.searches = s.searches ?? null;
        r.reads = s.reads ?? null;
        r.full = s.fulltext_reads ?? null;
      }
    });
    runs.sort((a, b) => String(b.started).localeCompare(String(a.started)));
    C.runs = runs;
    C.calls = (R.usage.calls || []).map((c) => [c.day, c.kind, c.model, c.count, c.tokens]);
    C.topics = D.topics.map((t) => ({
      id: t.id,
      name: t.name,
      en: t.name_en || '',
      parent: t.parent_id,
      origin: t.origin,
      status: t.status,
      desc: (t.description || '').slice(0, 80),
    }));
    // 整理建议：接口只给还没定的（open）建议，已经应用、已经放下的历史接口没有给，这里不编
    const open = {};
    D.tree.proposals.forEach((p) => {
      const k = p.kind || '';
      open[k] = (open[k] || 0) + 1;
    });
    C.proposals = {
      counts: Object.keys(open).map((k) => ({ status: 'open', kind: k, n: open[k] })),
      recent: (R.applied.proposals || []).map((p) => ({ t: p.title, k: p.kind, at: local(p.decided_at).slice(0, 16) })),
    };
    const qs = [...(R.questions.active || []), ...(R.questions.proposed || [])].sort((a, b) =>
      String(b.created_at || '').localeCompare(String(a.created_at || ''))
    );
    C.questions = qs
      .slice(0, 40)
      .map((q) => ({ q: q.question, why: (q.rationale || '').slice(0, 80), origin: q.origin, status: q.status }));
    C.backups = (R.backups.backups || []).map((b) => ({
      name: b.name,
      mb: b.mb,
      at: String(b.at || '')
        .slice(0, 16)
        .replace('T', ' '),
    }));

    // ── 按需再读的：都记进上面的全局，读过一次不再读 ──────────────────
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
    L.loadCard = (id) =>
      D.cards[id]
        ? Promise.resolve(D.cards[id])
        : once('card:' + id, () =>
            API_GET('/kb/nodes/' + id).then((d) => {
              delete d.places;
              D.cards[id] = d;
              return d;
            })
          );
    // 几张卡一起读（一张约 20 毫秒；同时在路上最多 6 个，api.js 管着）
    L.loadCards = (ids) =>
      Promise.all([...new Set(ids.filter(Boolean))].map((id) => L.loadCard(id).catch(() => null))).then(
        () => undefined
      );
    L.loadCase = (id) =>
      D.case_details[id]
        ? Promise.resolve(D.case_details[id])
        : once('case:' + id, () => API_GET('/kb/cases/' + id).then((d) => (D.case_details[id] = d)));
    // 一条的详情加正文：正文一块一块地读（每块最多 7000 字），跟着 next_offset 读到完
    L.loadItem = (id) =>
      D.items[id]
        ? Promise.resolve(D.items[id])
        : once('item:' + id, async () => {
            const d = await API_GET('/items/' + id),
              it = item(d);
            D.items[id] = it;
            L.remember(d);
            let off = 0,
              text = '';
            for (let i = 0; i < 40; i++) {
              const c = await API_GET(`/items/${id}/content`, { offset: off, max_chars: 7000 });
              text += c.text || '';
              if (c.next_offset == null) {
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
    L.forgetItem = (id) => {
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
            API_GET('/items', { ids: g, page_size: 40 }).then((r) => {
              (r.items || []).forEach(L.remember);
              L.sync();
            })
          )
        )
      );
    };
    L.loadDoc = (id) =>
      DOCS[id] && DOCS[id].loaded
        ? Promise.resolve(DOCS[id])
        : once('doc:' + id, () => API_GET('/kb/docs/' + id + '/text').then((d) => (DOCS[id] = docText(d))));
    L.loadEvents = (id) =>
      C.events[id]
        ? Promise.resolve(C.events[id])
        : once('ev:' + id, () =>
            API_GET(`/runs/${id}/events`).then((r) => {
              const rows = (r.events || []).map((e) => [e.kind, e.message, local(e.created_at)]);
              C.events[id] = rows;
              return rows;
            })
          );
    L.reloadDeck = (id) => API_GET('/slides/decks/' + id).then((d) => (D.deck_details[id] = deck(d)));
    L.mapDeck = deck;
    L.mapRun = runRow;
    L.reloadReviews = () =>
      API_GET('/reviews').then((r) => {
        D.reviews = r.reviews || [];
      }); // 写好一份回顾后重读 // 生成中的演示：舞台隔几秒重读一遍；一份运行记 /runs 的行给各页用
    L.loadDeck = (id) =>
      D.deck_details[id]
        ? Promise.resolve(D.deck_details[id])
        : once('deck:' + id, () => API_GET('/slides/decks/' + id).then((d) => (D.deck_details[id] = deck(d))));
    L.loadReport = (id) => {
      const r = D.reports.find((x) => x.id === id);
      if (!r) return Promise.reject(new Error('没有这份报告'));
      if (r.md != null) return Promise.resolve(r);
      return once('report:' + id, () =>
        API_GET('/runs/' + id).then((d) => {
          r.md = d.report_md || '';
          r.sources = (d.result && d.result.sources) || [];
          const run = C.runs.find((x) => x.id === id);
          if (run && d.stats) {
            run.searches = d.stats.searches ?? null;
            run.reads = d.stats.reads ?? null;
            run.full = d.stats.fulltext_reads ?? null;
          }
          return r;
        })
      );
    };
    // 往期里只带了计数和行的一期：打开时读全文（文章、来源表）
    L.loadIssue = (id) => {
      const b = D.issues.find((x) => x.id === id);
      if (!b) return Promise.reject(new Error('没有这一期'));
      if (!b.trimmed) return Promise.resolve(b);
      return once('issue:' + id, () =>
        API_GET('/runs/' + id).then((d) => {
          Object.assign(b, brief(d), { trimmed: false });
          return b;
        })
      );
    };
    // 一次任务结束后（研究跑完了、扫描取消了）：重新读任务的名单，新的报告进成果，然后请各页重画自己。
    // 更新的是同一批全局：C.runs、D.issues_all、D.reports 原地替换；各页重画前要重新从全局里取，别用载入时拷走的那份
    L.refreshRuns = async () => {
      const [radar, research, slides, imports, reviews] = await Promise.all([
        API_GET('/runs', { type: 'radar', limit: 100 }),
        API_GET('/runs', { type: 'research', limit: 100 }),
        API_GET('/runs', { type: 'slide', limit: 100 }),
        API_GET('/runs', { type: 'import', limit: 100 }).catch(() => ({})),
        API_GET('/runs', { type: 'review', limit: 100 }).catch(() => ({})),
      ]);
      const have = new Set(D.reports.map((x) => x.id));
      const full = await Promise.all(
        (research.runs || [])
          .filter((r) => r.status === 'completed' && r.has_report && !have.has(r.id))
          .map((r) => API_GET('/runs/' + r.id).catch(() => null))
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
      rows.forEach((r) => {
        const s = D.run_stats[r.id];
        if (s) {
          r.searches = s.searches ?? r.searches;
          r.reads = s.reads ?? r.reads;
          r.full = s.fulltext_reads ?? r.full;
        }
      });
      rows.sort((a, b) => String(b.started).localeCompare(String(a.started)));
      C.runs.splice(0, C.runs.length, ...rows);
      const byId = {};
      D.issues.forEach((b) => {
        byId[b.id] = b;
      });
      D.issues_all.splice(
        0,
        D.issues_all.length,
        ...(radar.runs || []).map((r) => ({
          id: r.id,
          status: r.status,
          headline: r.headline || (byId[r.id] ? byId[r.id].headline : ''),
          started_at: r.started_at,
          finished_at: r.finished_at,
          total_tokens: r.total_tokens,
          items: r.items,
          analyzed: r.analyzed,
          depth: r.depth,
          scheduled_for: r.scheduled_for,
          late_minutes: r.late_minutes,
          error: r.error || '',
        }))
      );
      const H = window.HUB;
      (research.runs || [])
        .filter((r) => r.status === 'completed' && !have.has(r.id))
        .forEach((r) => {
          const d = full.find((x) => x && x.id === r.id);
          const rep = {
            id: r.id,
            question: r.question,
            status: r.status,
            depth: r.depth,
            started_at: r.started_at,
            finished_at: r.finished_at,
            report_chars: r.report_chars,
            total_tokens: r.total_tokens,
            sources: d ? (d.result && d.result.sources) || [] : null,
            md: d ? d.report_md || '' : null,
          };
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
  main().catch(fail);
})();
