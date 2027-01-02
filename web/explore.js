// explore.js — 探索：简报、值得看、按领域、漫游（知识地形、更多入口）。
// 接在 library.js 之后，用它交出来的 ITEMS、TREE 和 app.js 的 window.HUB。地址以 #/exp/ 开头。
// 值得看、按领域的名单是服务端翻的（/items 的参数，一页 100 条，末尾「更早的」）；往期启动时只带计数和行，打开哪一期才读它的文章和来源表。
// 线索上的三个动作是真的：不感兴趣写回接口（去向一行能撤销），跟一跟、深入了解走 paths.js 的确认底片。
(function () {
  const H = window.HUB,
    L = H && H.library;
  if (!H || !L) return;
  const {
    $,
    $$,
    esc,
    D,
    X,
    S,
    toast,
    fmtDate,
    fmtMD,
    short,
    tease,
    cardPoints,
    cardItems,
    pointCount,
    LOADING,
    errLine,
  } = H;
  const LZ = () => H.LZ || H.L,
    API = H.API,
    C = window.HUB_COMMON || { runs: [] };
  const ITEMS = L.ITEMS,
    TREE = L.TREE;
  const POOL = () => H.cardPool(); // 漫游能走的卡：树上所有的，读过详情的用详情
  const ISSUE = (D.issues || []).find((i) => i.id === D.home_issue) ||
    D.issues[0] || { id: '', headline: '', lines: [], counts: {}, article: null, started_at: null, total_tokens: 0 };
  const END = Date.now(),
    DAY = 864e5,
    WD = ['日', '一', '二', '三', '四', '五', '六'];
  const nf = (n) => n.toLocaleString('zh-CN');
  const STATUS = { completed: '完成', failed: '失败', cancelled: '取消', running: '进行中' };
  // 往期和线索每次画的时候从全局里重新取：任务结束后 refreshRuns 原地换掉 D.issues_all，线索的操作改 D.leads。
  // 深挖一次（scope agent）不是日报，不进往期；处理过的线索（跟了、研究过、不感兴趣）从名单里下去
  const scopeOf = (id) => (C.runs.find((r) => r.id === id) || {}).scope || '';
  const ISSUES = () =>
    D.issues_all
      .filter((i) => scopeOf(i.id) !== 'agent')
      .slice()
      .sort((a, b) => b.started_at.localeCompare(a.started_at));
  const DONE = () => ISSUES().filter((i) => i.status === 'completed');
  const isNew = (l) => !l.status || l.status === 'new';
  const LEADS = () => D.leads.filter(isNew).sort((a, b) => b.created_at.localeCompare(a.created_at));
  // 那一次扫描留下的线索：线索记着来自哪一次（source_run_id）就按它对，没记的按同一天。leadsOf 只要新的，handledOf 数处理过的
  const dayLeads = (runId, iso) =>
    D.leads.some((l) => l.source_run_id && l.source_run_id === runId)
      ? D.leads.filter((l) => l.source_run_id === runId)
      : D.leads.filter((l) => !l.source_run_id && iso && l.created_at.slice(0, 10) === iso.slice(0, 10));
  const leadsOf = (runId, iso) => dayLeads(runId, iso).filter(isNew);
  const handledOf = (runId, iso) => dayLeads(runId, iso).filter((l) => !isNew(l)).length;
  // 今天新长的卡：名字、位置、几条知识点来自简报的行和树；详情读到了就用详情
  const NEW = ISSUE.lines
    .filter((l) => l.kind === 'card_new' && l.card)
    .map(
      (l) =>
        D.cards[l.card.id] ||
        H.lightCard(
          Object.assign({}, l.card, { points: (TREE.find((r) => r.n.id === l.card.id) || { n: {} }).n.points || 0 })
        )
    );
  const LEAVES = TREE.filter((r) => r.n.kind === 'card');
  const BRANCHES = TREE.filter((r) => r.n.kind === 'branch' && r.depth >= 1 && r.n.lead && r.n.cards);
  const CASES = () => {
    const m = new Map();
    D.cases.forEach((c) => m.set(c.id, c));
    Object.values(D.case_details).forEach((c) => m.set(c.id, c));
    return [...m.values()];
  };
  // 官方作者这个月各写了几篇：/kb/authors 启动时给的那份（每位带 recent），不再一位一位问
  const AUTHORS = () =>
    (D.authors || []).slice().sort((a, b) => b.recent - a.recent || a.name.localeCompare(b.name, 'zh'));
  function within(it, days) {
    return !!it.published_at && END - new Date(it.published_at) <= days * DAY;
  }
  const inTree = (it) =>
    (it.knowledge && it.knowledge.cards && it.knowledge.cards.length) || (it.tree && it.tree.cards) || 0; // 名单接口的行带 tree {cards, points, cases}；读过详情的带 knowledge.cards
  const hm = (iso) => {
    const d = new Date(iso);
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };
  const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
  // 领域：/topics 给的领域（在用和待定的），条数是直接挂在它下面的资料数，多的在前
  const TOPICS = (D.topics || [])
    .map((t) => ({ id: t.id, name: t.name, en: t.name_en || '', n: t.total || 0, recent: t.recent || 0 }))
    .sort((a, b) => b.n - a.n || a.name.localeCompare(b.name, 'zh'));
  const byName = (n) => POOL().find((c) => c.name === n);
  const V = {
    win: 7,
    lens: 'new',
    author: '',
    a: (byName('MCP stdio 服务器') || POOL()[0] || {}).id || '',
    b: (byName('Claude Code') || POOL()[1] || POOL()[0] || {}).id || '',
    no: new Set(),
    draw: {},
    leadsN: 6,
    openIssue: '',
  }; // openIssue：往期里展开着看记录的那一期，重画时还展开着

  // ── 服务端翻的名单 ──────────────────────────
  // 一份名单：参数、已读到的行、接口给的 total。load 翻下一页接在后面；换参数重建。人已经换了页面再回来的不要（req 对不上）
  function pager(params, after) {
    const P = { params, rows: [], total: null, page: 0, req: 0, loading: false, error: null };
    P.load = (no) => {
      const req = ++P.req;
      P.loading = true;
      return API.get('/items', Object.assign({ page: no, page_size: 100 }, P.params)).then(
        (r) => {
          if (req !== P.req) return;
          P.rows.push(...(r.items || []).map(LZ().remember));
          P.total = r.total || 0;
          P.page = r.page;
          P.loading = false;
          LZ().sync();
          if (after) after(P);
        },
        (err) => {
          if (req !== P.req) return;
          P.loading = false;
          P.error = err;
          if (after) after(P);
        }
      );
    };
    return P;
  }
  const reset = (P) => {
    P.rows = [];
    P.total = null;
    P.page = 0;
    P.error = null;
    P.req++;
  };
  // 名单的末尾：「更早的」把下一页接上；没读出来写原因和再试一次
  function tailHTML(P) {
    if (P.loading) return `<li>${LOADING}</li>`;
    if (P.error) return `<li>${errLine(P.error)}</li>`;
    return P.rows.length && P.rows.length < P.total
      ? `<li class="day more"><button class="more-btn" data-pmore="1">更早的 →</button></li>`
      : '';
  }
  const moreOf = (P, paint) => () => {
    P.load(P.page + 1);
    paint();
  };
  const WORTH = { main: null, low: null, all: { total: null, req: 0 } },
    TOPIC = { list: null, id: '' };

  // ── 路由：#/exp/briefs · #/exp/worth · #/exp/topics[/<领域>] · #/exp/wander[/list] · #/exp/issue/<id> ──
  function route() {
    const h = location.hash || '',
      host = $('#explore');
    if (!h.startsWith('#/exp')) {
      if (!host.hidden) leave();
      return;
    }
    if (host.hidden) enter();
    const p = h.slice(2).split('/'),
      sub = p[1] || 'briefs',
      arg = p[2] ? decodeURIComponent(p[2]) : '';
    if (sub === 'worth') renderWorth(true);
    else if (sub === 'topics') renderTopics(arg);
    else if (sub === 'wander') renderWander(true);
    else if (sub === 'issue') renderIssue(arg);
    else renderBriefs();
    H.navShow(true);
  }
  function enter() {
    if (S.view === 'home' && !document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    S.view = 'explore';
    document.body.dataset.view = 'explore';
    $('#stroll').hidden = true;
    $('#topic').hidden = true;
    $('#library').hidden = true;
    $('#topics').hidden = true;
    $('#studio').hidden = true;
    $('#explore').hidden = false;
    document.body.classList.add('locked');
  }
  function leave() {
    $('#explore').hidden = true;
    if ((location.hash || '').startsWith('#/exp')) history.replaceState(null, '', location.pathname + location.search);
    S.view = 'home';
    document.body.dataset.view = 'home';
    document.body.classList.remove('locked');
    window.scrollTo(0, S.scrollY);
    H.afterLeave();
  }
  function escKey() {
    const h = location.hash;
    if (/^#\/exp\/issue\//.test(h)) {
      location.hash = '#/exp/briefs';
      return true;
    }
    if (h === '#/exp/wander/list') {
      location.hash = '#/exp/wander';
      return true;
    }
    const toggle = $('#explore .topicix button[aria-expanded="true"]');
    if (toggle) {
      toggle.click();
      toggle.focus();
      return true;
    }
    if (/^#\/exp\/topics\/./.test(h)) {
      location.hash = '#/exp/topics';
      return true;
    }
    return false;
  }
  // 搭一页（o 写名单的节拍）：H.enter 放骨架，名单按节拍一行一行上来。位置不动的重画传 null：骨架撤掉，行进视口时浮现
  let io = null;
  function reveal(o) {
    if (io) io.disconnect();
    const host = $('#explore');
    if (o) {
      H.enter(host, o);
      return;
    }
    H.enter(host, null);
    const rows = $$('#explore .rv');
    if (!rows.length) return;
    if (H.REDUCE || document.documentElement.classList.contains('no-scrub')) {
      rows.forEach((x) => x.classList.add('in'));
      return;
    }
    if (!io)
      io = new IntersectionObserver(
        (es) =>
          es.forEach((e) => {
            if (e.isIntersecting) {
              e.target.classList.add('in');
              io.unobserve(e.target);
            }
          }),
        { root: $('#explore'), rootMargin: '0px 0px 6% 0px' }
      );
    rows.forEach((x) => io.observe(x));
  }
  // 大切换词是四个页面。原来上面是两个模式（跟上、漫游）、页面缩成小字，四个空间里只有探索这样（走查第 13 条）
  const head = (cur) => {
    const n = {
      briefs: `${DONE().length} 期`,
      worth: `${nf(D.counts.unopened7 || 0)} 没看过`,
      topics: `${TOPICS.length} 个领域`,
      wander: nf(POOL().length) + ' 张卡',
    };
    return `<div class="lib-top in"><h1 class="lib-h">探索</h1></div><nav class="lib-switch in d1" aria-label="探索的四页">${[
      ['briefs', '简报'],
      ['worth', '值得看'],
      ['topics', '按领域'],
      ['wander', '漫游'],
    ]
      .map(
        ([k, l]) =>
          `<a href="#/exp/${k}" class="${cur === k ? 'cur' : ''}"${cur === k ? ' aria-current="page"' : ''}>${l}<i>${n[k]}</i></a>`
      )
      .join('')}</nav>`;
  };
  const subRow = (cur) =>
    `<nav class="lib-views mono" aria-label="探索的四页"><span>探索</span>${[
      ['briefs', '简报'],
      ['worth', '值得看'],
      ['topics', '按领域'],
      ['wander', '漫游'],
    ]
      .map(
        ([k, l]) =>
          `<a href="#/exp/${k}" class="${cur === k ? 'cur' : ''}"${cur === k ? ' aria-current="page"' : ''}>${l}</a>`
      )
      .join('')}</nav>`;
  const BACK = {
    worth: { hash: '#/exp/worth', label: '回到值得看' },
    topics: { hash: '#/exp/topics', label: '回到按领域' },
    wander: { hash: '#/exp/wander', label: '回到漫游' },
  };
  const backAttrs = (b) => (b ? ` data-back-to="${b.hash}" data-back-label="${b.label}"` : '');

  // ── 名单的一行 ────────────────────────────
  // 名单上的条目是接口的轻一行：全文、星标、看过都带；「上了树几张」来自行上的 tree（接口给了才有）
  function rowsHTML(list, back) {
    const out = [];
    let last = '__';
    for (const it of list) {
      const d = it.published_at ? new Date(it.published_at) : null,
        key = d ? `${d.getMonth()}-${d.getDate()}` : '',
        n = inTree(it);
      if (key !== last) {
        last = key;
        out.push(
          `<li class="day mono">${d ? fmtMD(it.published_at) : '日期不明'}${d ? `<span class="wd">星期${WD[d.getDay()]}</span>` : ''}</li>`
        );
      }
      out.push(
        `<li class="row rv"><a href="#/lib/item/${it.id}"${backAttrs(back)}><span class="src mono">${esc(it.source_name)}${it.publisher_name && it.publisher_name !== it.source_name ? `<br>${esc(it.publisher_name)}` : ''}</span><span class="ti">${esc(it.title)}</span><span class="mks mono">${it.first_hand ? '<span class="one">官方</span>' : ''}${n ? `<span class="intree">上了树 ${n} 张</span>` : ''}${it.opened_at ? '' : '<span>没看过</span>'}${L.V.starred.has(it.id) ? '<span class="star">★</span>' : ''}</span></a></li>`
      );
    }
    return out.join('');
  }

  // ── 跟上 › 简报 ────────────────────────────
  // 引用 [n] → 那一期自己的来源表里的第 n 条
  const citeHTML = (iss, text) =>
    H.articleText(text, (line) =>
      esc(line).replace(
        /\[(\d+)\]/g,
        (m, n) => `<button class="cite" data-n="${n}" aria-label="引用 ${n}">${n}</button>`
      )
    );
  // 一期的文章：导语、几节、背景消息，和首页那篇同样的排法
  function articleHTML(iss) {
    const a = iss.article;
    if (!a) return '';
    return `<article><p class="lead-p">${citeHTML(iss, a.lead)}</p>${(a.sections || []).map((s, i) => `<section data-sec="${i}"><h3><span class="no">${i + 1}</span>${esc(s.title)}</h3><p>${citeHTML(iss, s.text)}</p></section>`).join('')}<p class="closing"><b>背景消息</b>${citeHTML(iss, a.closing)}</p></article>`;
  }
  // 没有文章的一期：它写下的摘要（早先的期只有这个），一段一段，引用照样能点
  function digestHTML(iss) {
    const paras = String(iss.digest_full || '')
      .split(/\n{2,}/)
      .map((x) => x.trim())
      .filter((x) => x && !/^#|^>\s*⚠/.test(x));
    return paras.length
      ? `<article>${paras.map((x) => `<p>${citeHTML(iss, x.replace(/^###\s+/, '').replace(/\*\*/g, ''))}</p>`).join('')}</article>`
      : '';
  }
  function renderBriefs() {
    const date = new Date(ISSUE.started_at || Date.now()),
      latestLeads = leadsOf(ISSUE.id, ISSUE.started_at);
    // 往期从第二期起（最新一期在上面）。有标题的一期写成了文章（标题就是文章的题目），给「读这一期」，打开时才读全文；没写成的在行里展开记录，不做一页空的
    const earlier = DONE().filter((i) => i.id !== ISSUE.id),
      scans = ISSUES();
    const rows = earlier
      .map((i) => {
        const d = new Date(i.started_at),
          ls = leadsOf(i.id, i.started_at),
          hd = handledOf(i.id, i.started_at),
          tls = dayLeads(i.id, i.started_at).filter(toTopic),
          open = V.openIssue === i.id;
        return `<li class="row rv"><div class="irow"><span class="src mono">${fmtMD(i.started_at)} 星期${WD[d.getDay()]}<br>${hm(i.started_at)}</span><span class="ti">${i.headline ? `<a class="issue-title" href="#/exp/issue/${esc(i.id)}">${esc(i.headline)}</a>` : '<span class="none">这一期没有标题</span>'}</span><span class="mks mono">${i.items != null ? `收进 ${i.items} 条` : ''}${ls.length ? ` 线索 ${ls.length} 条` : ''}<button class="linkish" data-issue="${i.id}" aria-expanded="${open}">${open ? '收起' : '看记录'}</button></span></div><div class="idetail"${open ? '' : ' hidden'}><p class="mono">这一次扫描${i.items != null ? `收进 ${nf(i.items)} 条` : '没有记收进多少'}，跑了 ${i.total_tokens ? nf(i.total_tokens) + ' token' : '没记'}${i.headline ? '，写成了文章' : ''}。</p>${ls.length ? `<ol class="leads">${ls.map((l) => leadHTML(l, true)).join('')}</ol>` : '<p class="empty">这一天没有留下线索。</p>'}${tls.length ? `<p class="mono">跟成了课题的 ${tls.length} 条：</p><ol class="leads">${tls.map((l) => leadHTML(l, true)).join('')}</ol>` : ''}${hd ? `<p class="mono">${hd} 条你已经处理过${tls.length ? `，其中 ${tls.length} 条跟成了课题` : '：跟了、研究过，或者说了不感兴趣'}。</p>` : ''}</div></li>`;
      })
      .join('');
    $('#explore').innerHTML = `<div class="lib-inner wide">
      ${head('briefs')}
      <div class="lib-meta mono in d2">${fmtDate(ISSUE.finished_at)} 更新　·　${earlier.length} 次往期记录</div>
      ${
        ISSUE.id
          ? `<h3 class="lib-sec in d2"><span>最新一期</span><span class="en">latest</span></h3>
      <div class="latest in d3"><div class="issue-print" aria-hidden="true"><i>No.</i>${D.issues.length}</div><div class="latest-copy"><a class="lt display" href="#" data-go="brief"><span class="inner">${esc(ISSUE.headline)}</span></a>
        ${ISSUE.article?.lead ? `<p class="issue-deck">${esc(ISSUE.article.lead)}</p>` : ''}
        <div class="k mono"><span>${fmtDate(ISSUE.started_at)} 星期${WD[date.getDay()]}</span><span>${ISSUE.counts.card_new} 张新卡 · ${ISSUE.counts.case} 个案例 · ${ISSUE.counts.card_updated} 张更新</span></div>
        <a class="btn" href="#" data-go="brief">读这一期 →</a></div></div>
      ${latestLeads.length ? `<p class="leadline">结尾的线索：${latestLeads.map((l) => `<span class="li"><span class="mono" title="${esc(l.reason)}">${esc(short(l.title, 26))}</span><span class="la mono">${leadActs(l)}</span></span>`).join('')}</p>` : ''}`
          : '<p class="empty">还没有写成一期。</p>'
      }
      <h3 class="lib-sec"><span>往期</span><span class="en">earlier · ${earlier.length} 次</span></h3>
      <ol class="items">${rows}</ol>
      <p class="lib-meta mono in d2 tail">这些期的记录：扫了 ${scans.length} 次 · 完成的 ${DONE().length} 次，其中 ${DONE().filter((i) => i.headline).length} 次写成了文章 · 失败或取消 ${scans.length - DONE().length} 次，在<a href="#" data-common="tasks">任务面板</a>里</p>
    </div>`;
    $('#explore').scrollTop = 0;
    reveal({ rows: 'ol.items > li', step: 45, from: 420, cap: 12 }); // 往期：时间往下滑，一行 45ms
  }
  // 一期：有文章读文章，没文章读它写下的摘要；都没有就只有记录。往期启动时只带了计数和行，打开时读全文（文章、来源表），先写一行正在读
  function renderIssue(id) {
    const i = D.issues_all.find((x) => x.id === id) || null,
      b = D.issues.find((x) => x.id === id) || null;
    const mine = () => (location.hash || '') === '#/exp/issue/' + id;
    const frame = (inner) =>
      `<div class="lib-inner read"><div class="body in">${subRow('briefs')}<a class="back" href="#/exp/briefs">← 回到简报</a><div data-issue="${esc(id)}">${inner}</div></div><aside class="margin"></aside></div>`;
    if (!i) {
      $('#explore').innerHTML = frame('<p class="empty">没有这一期的记录。</p>');
      return;
    }
    if (i.id === ISSUE.id || (b && !b.trimmed)) {
      paintIssue(i, b);
      return;
    }
    $('#explore').innerHTML = frame(`${issueHead(i)}${LOADING}`);
    $('#explore').scrollTop = 0;
    LZ()
      .loadIssue(id)
      .then(
        () => {
          if (mine()) paintIssue(D.issues_all.find((x) => x.id === id) || i, D.issues.find((x) => x.id === id) || null);
        },
        (err) => {
          if (!mine()) return;
          $('#explore').innerHTML = frame(`${issueHead(i)}${errLine(err)}`);
          H.wireRetry($('#explore'), () => renderIssue(id));
        }
      );
  }
  const issueHead = (
    i
  ) => `<div class="k mono"><span>${fmtDate(i.started_at)} 星期${WD[new Date(i.started_at).getDay()]}</span><span>${hm(i.started_at)} 开始</span><span>${STATUS[i.status] || esc(i.status)}</span>${i.items != null ? `<span>收进 ${i.items} 条</span>` : ''}</div>
      <h1 class="lib-h item-h ${i.headline && i.headline.length > 40 ? 's2' : ''}">${i.headline ? esc(i.headline) : i.status === 'completed' ? '这一期没有标题' : '这一期没写成'}</h1>`;
  function paintIssue(i, b) {
    const ls = leadsOf(i.id, i.started_at);
    const body = `${issueHead(i)}
      ${i.id === ISSUE.id ? `<p class="empty">这一期就是首页上那一篇。<a class="mono" href="#" data-go="brief">去读 →</a></p>` : b && b.article ? `<p class="doc-note mono">这一期写成了文章，${fmtDate(b.finished_at)} 完成。</p>${articleHTML(b)}` : b && b.digest_full ? `<p class="doc-note mono">这一期没有写成文章，下面是它写下的摘要。</p>${digestHTML(b)}` : `<p class="empty">这一次扫描${i.items != null ? `收进 ${nf(i.items)} 条` : '没有记收进多少'}，跑了 ${i.total_tokens ? nf(i.total_tokens) + ' token' : '（没记）'}。它没有留下文章。</p>`}
      <h3 class="lib-sec"><span>那一天的线索</span><span class="en">leads · ${ls.length}</span></h3>${ls.length ? `<ol class="leads">${ls.map((l) => leadHTML(l, true)).join('')}</ol>` : '<p class="empty">这一天没有留下线索。</p>'}`;
    $('#explore').innerHTML =
      `<div class="lib-inner read"><div class="body in">${subRow('briefs')}<a class="back" href="#/exp/briefs">← 回到简报</a><div data-issue="${esc(i.id)}">${body}</div></div><aside class="margin"></aside></div>`;
    $('#explore').scrollTop = 0;
    reveal(); // 线索的行要浮现，原来漏了这一步，两条线索透明度一直是 0
  }

  // ── 跟上 › 值得看 ──────────────────────────
  // 两份名单都是服务端翻的：「没看过优先」是这几天没看过的，按值得读排；「低热度高技术价值」是技术含量 4 以上、热度 3 以下的
  function renderWorth(page) {
    const win = V.win;
    if (!WORTH.main || V.winOf !== win) {
      V.winOf = win;
      WORTH.main = pager({ unopened: 1, days: win, sort: 'attention' }, paintWorth);
      WORTH.low = pager({ days: win, min_tech: 4, max_pop: 3, sort: 'attention' }, paintWorth);
    }
    $('#explore').innerHTML = `<div class="lib-inner wide">
      ${head('worth')}
      <div class="lib-meta mono in d2"></div>
      <div class="lib-tools in d2"><div class="seg mono"><button data-win="7" class="${win === 7 ? 'cur' : ''}">7 天</button><button data-win="30" class="${win === 30 ? 'cur' : ''}">30 天</button></div></div>
      <h3 class="lib-sec"><span>没看过优先</span><span class="en"></span></h3>
      <ol class="items" id="worth-main"></ol>
      <h3 class="lib-sec"><span>低热度高技术价值</span><span class="en"></span></h3>
      <ol class="items" id="worth-low"></ol>
      <p class="rule mono">按领域翻：<a href="#/exp/topics">按领域</a></p>
    </div>`;
    $('#explore').scrollTop = 0;
    reset(WORTH.main);
    reset(WORTH.low);
    WORTH.all.total = null;
    const req = ++WORTH.all.req,
      mine = () => (location.hash || '') === '#/exp/worth';
    API.get('/items', { days: win, page_size: 1 }).then(
      (r) => {
        if (req !== WORTH.all.req) return;
        WORTH.all.total = r.total || 0;
        if (mine()) paintWorth();
      },
      () => {}
    );
    WORTH.main.load(1).then(() => {
      if (mine()) {
        paintWorth();
        if (page) reveal({ rows: 'ol.items > li', step: 40, from: 420 });
      }
    }); // 搭一页：名单到了再放骨架
    WORTH.low.load(1).then(() => mine() && paintWorth());
  }
  function paintWorth() {
    if ((location.hash || '') !== '#/exp/worth') return;
    const meta = $('#explore .lib-meta');
    if (meta)
      meta.innerHTML = `最近 ${V.win} 天进了 ${WORTH.all.total == null ? '…' : nf(WORTH.all.total)} 条，其中 ${WORTH.main.total == null ? '…' : nf(WORTH.main.total)} 条没看过。和资料库 › 资料是同一批，这里按没看过、值得读排。<a href="#/lib/items">按日期看 →</a>`;
    const ens = $$('#explore .lib-sec .en');
    if (ens[0]) ens[0].textContent = `unopened first · ${WORTH.main.total == null ? '…' : nf(WORTH.main.total)}`;
    if (ens[1]) ens[1].textContent = `low heat, high tech · ${WORTH.low.total == null ? '…' : nf(WORTH.low.total)}`;
    const main = $('#worth-main'),
      low = $('#worth-low');
    if (!main || !low) return;
    main.innerHTML =
      rowsHTML(WORTH.main.rows, BACK.worth) + tailHTML(WORTH.main) ||
      (WORTH.main.total == null ? `<li>${LOADING}</li>` : '<li class="empty">这几天没有进新东西。</li>');
    low.innerHTML =
      rowsHTML(WORTH.low.rows, BACK.worth) + tailHTML(WORTH.low) ||
      (WORTH.low.total == null
        ? `<li>${LOADING}</li>`
        : '<li class="empty">这个范围里没有热度低而技术含量高的条目。</li>');
    if (!(WORTH.main.loading && !WORTH.main.rows.length)) reveal(null);
    const wire = (host, P) => {
      const b = host.querySelector('[data-pmore]');
      if (b) b.onclick = moreOf(P, paintWorth);
      const a = host.querySelector('.boot [data-retry]');
      if (a) a.onclick = moreOf(P, paintWorth);
    };
    wire(main, WORTH.main);
    wire(low, WORTH.low);
  }

  // ── 跟上 › 按领域 ──────────────────────────
  // 领域来自 /topics；一个领域下的资料问 /items?topic_id=…，按日期排，一页 100 条
  function renderTopics(arg) {
    const cur = arg ? TOPICS.find((t) => t.name === arg) : TOPICS[0]; // 没指定就先看最多的那个
    if (!cur) {
      $('#explore').innerHTML = `<div class="lib-inner wide">${head('topics')}<p class="empty">还没有领域。</p></div>`;
      return;
    }
    // 资料多的领域排在前面；从「全部领域」选中或按链接进入时，为当前领域留一个位置。
    const shortList = TOPICS.slice(0, 5);
    if (!shortList.includes(cur)) shortList[shortList.length - 1] = cur;
    const other = TOPICS.filter((t) => !shortList.includes(t));
    const link = (t) =>
      `<a href="#/exp/topics/${encodeURIComponent(t.name)}" class="tp${cur === t ? ' cur' : ''}"${cur === t ? ' aria-current="page"' : ''}${t.en ? ` title="${esc(t.en)}"` : ''}>${esc(t.name)}<i>${nf(t.n)}</i></a>`;
    const switching = !!document.activeElement?.closest('#explore .topicix');
    if (!TOPIC.list || TOPIC.id !== cur.id) {
      if (TOPIC.list) TOPIC.list.req++;
      TOPIC.list = pager({ topic_id: cur.id, sort: 'newest' }, paintTopic);
      TOPIC.id = cur.id;
    }
    $('#explore').innerHTML = `<div class="lib-inner wide">
      ${head('topics')}
      <nav class="topicix lib-meta in d2" aria-label="领域索引">
        <div class="topic-short">${shortList.map(link).join('')}</div>
        ${
          other.length
            ? `<button type="button" class="mono" aria-expanded="false" aria-controls="topic-other">全部领域</button>
          <div id="topic-other" hidden>${other.map(link).join('')}</div>`
            : ''
        }
      </nav>
      <ol class="items" id="topic-list" aria-label="${esc(cur.name)} 的资料"><li>${LOADING}</li></ol>
    </div>`;
    const toggle = $('#explore .topicix button');
    if (toggle)
      toggle.onclick = () => {
        const rest = $('#topic-other');
        rest.hidden = !rest.hidden;
        toggle.setAttribute('aria-expanded', String(!rest.hidden));
        toggle.textContent = rest.hidden ? '全部领域' : '收起领域';
      };
    $('#explore').scrollTop = 0;
    if (switching) $('#explore .topicix .cur').focus({ preventScroll: true });
    const list = TOPIC.list;
    reset(list);
    const loading = list.load(1),
      req = list.req;
    loading.then(() => {
      if (!switching && req === list.req && (location.hash || '').startsWith('#/exp/topics'))
        reveal({ rows: 'ol.items > li', step: 40, from: 420 });
    });
  }
  function paintTopic() {
    if (!(location.hash || '').startsWith('#/exp/topics')) return;
    const host = $('#topic-list');
    if (!host) return;
    const P = TOPIC.list,
      cur = TOPICS.find((t) => t.id === TOPIC.id) || { name: '' };
    host.innerHTML =
      rowsHTML(P.rows, { hash: '#/exp/topics/' + encodeURIComponent(cur.name), label: '回到按领域' }) + tailHTML(P) ||
      (P.total == null ? `<li>${LOADING}</li>` : '<li class="empty">这个领域下还没有资料。</li>');
    if (!(P.loading && !P.rows.length)) reveal(null);
    const b = host.querySelector('[data-pmore]');
    if (b) b.onclick = moreOf(P, paintTopic);
    const a = host.querySelector('.boot [data-retry]');
    if (a)
      a.onclick = () => {
        P.error = null;
        moreOf(P, paintTopic)();
      };
  }

  // ── 漫游 ──────────────────────────────────
  const KINDS = [
    ['card', '一张没看过的卡'],
    ['paper', '一篇官方文章'],
    ['case', '一个实践案例'],
    ['branch', '一个分支'],
    ['lead', '一条线索'],
    ['day', '回到某一天的简报'],
  ];
  function draw(kind) {
    const ok = (x) => !V.no.has(x.id);
    try {
      if (kind === 'card') {
        const c = pick(POOL().filter((x) => ok(x) && !x.opened_at)) || pick(POOL());
        return {
          kind,
          name: c.name,
          sub: `${X.kindLabel[c.card_kind] || '卡'} · ${pointCount(c)} 条知识点`,
          text: tease(c, 80),
          id: c.id,
        };
      }
      if (kind === 'paper') {
        const it =
          pick(ITEMS.filter((x) => ok(x) && x.first_hand && !x.opened_at)) ||
          pick(ITEMS.filter((x) => ok(x) && x.first_hand));
        return {
          kind,
          name: short(it.title, 70),
          sub: `${it.publisher_name || it.source_name} · ${fmtMD(it.published_at)}`,
          text: short(it.summary || it.snippet || '', 110),
          id: it.id,
        };
      }
      if (kind === 'case') {
        const d = pick(CASES().filter((x) => ok(x)));
        return {
          kind,
          name: short(d.title, 60),
          sub: `${d.team} · ${{ build: '搭建', eval: '测评', bg: '背景' }[d.focus] || ''}`,
          text: short((d.fields && d.fields[0] && d.fields[0].points[0] && d.fields[0].points[0].text) || '', 110),
          id: d.id,
        };
      }
      if (kind === 'branch') {
        const r = pick(BRANCHES);
        return {
          kind,
          name: r.n.name,
          sub: `${r.path.join(' › ')}`,
          text: `${r.n.cards} 卡${r.n.cases ? ` · ${r.n.cases} 案例` : ''}。${r.n.lead}`,
          id: r.n.id,
          path: r.path.concat(r.n.name).join('›'),
        };
      }
      if (kind === 'lead') {
        const l = pick(LEADS().filter(ok));
        return { kind, name: short(l.title, 70), sub: `${fmtMD(l.created_at)} 提出`, text: l.reason, id: l.id };
      }
      if (kind === 'day') {
        const done = DONE();
        const i = pick(done.filter((x) => x.headline && ok(x))) || done[0];
        return {
          kind,
          name: short(i.headline, 70),
          sub: `${fmtMD(i.started_at)} · 收进 ${i.items} 条`,
          text: '',
          id: i.id,
        };
      }
    } catch (e) {
      return { kind, name: '都藏起来了', sub: '', text: '这一类没有剩下的了。', id: '' };
    }
  }
  function entHTML(kind) {
    const e = V.draw[kind] || (V.draw[kind] = draw(kind));
    const label = KINDS.find((k) => k[0] === kind)[1];
    const go =
      kind === 'card'
        ? `<button class="go" data-stroll="${e.id}" data-from="explore">去走走 →</button>`
        : kind === 'paper'
          ? `<a class="go" href="#/lib/item/${e.id}"${backAttrs(BACK.wander)}>读 →</a>`
          : kind === 'case'
            ? `<button class="go" data-case="${e.id}">看案例 →</button>`
            : kind === 'branch'
              ? `<a class="go" href="#/lib/tree/${encodeURIComponent(e.path)}">去这一支 →</a>`
              : kind === 'lead'
                ? `<button class="go" data-lead-follow="${e.id}">跟一跟 →</button>`
                : `<a class="go" href="#/exp/issue/${e.id}">去那一天 →</a>`;
    const name = `<span class="en ${kind === 'card' || kind === 'branch' ? 'display' : ''}">${esc(e.name)}</span>`;
    return `<div class="ent"><div class="et mono">${label}</div>${name}<div class="es mono">${esc(e.sub)}</div>${e.text ? `<p class="etx">${esc(e.text)}</p>` : ''}<div class="ea mono">${go}<button data-shuffle="${kind}">换一个</button><button data-no="${kind}">不感兴趣</button></div></div>`;
  }
  const rotated = () => {
    const all = LEADS(),
      rot = all.length ? new Date().getDate() % all.length : 0;
    return all.slice(rot).concat(all.slice(0, rot));
  };
  const liveLeads = () => rotated().filter((l) => !V.no.has(l.id));
  // 一条线索能做的三件事：跟一跟（建成一个课题，paths.js 先给一张确认底片）、深入了解（研究一次）、不感兴趣（写回接口，能撤销）。已经跟成课题的，只剩「去课题」
  const toTopic = (l) => l.status === 'accepted' && l.target_type === 'topic' && l.target_id;
  const leadActs = (l) =>
    toTopic(l)
      ? `<a class="lt" href="#/topics/${esc(l.target_id)}">去课题 →</a>`
      : `<button data-lead-follow="${l.id}">跟一跟</button><button data-lead-research="${l.id}">深入了解</button><button data-no-lead="${l.id}">不感兴趣</button>`;
  const leadHTML = (l, acts) =>
    `<li class="ld rv" data-lead="${l.id}"><div class="lh"><b>${esc(l.title)}</b><span class="mono">${fmtMD(l.created_at)}</span></div><p>${esc(l.reason)}</p>${acts ? `<div class="la mono">${leadActs(l)}</div>` : ''}</li>`;
  // 不感兴趣：先让这一行淡下去，接口答应了才从名单里下去；没答应就回来，写原因。去向一行带「撤销」，点了放回去
  function dismissLead(id, el) {
    const l = D.leads.find((x) => x.id === id);
    if (!l || l.busy) return;
    l.busy = true;
    const t0 = Date.now(),
      row = el ? el.closest('li, .li') : null;
    if (row && !H.REDUCE) row.classList.add('gone');
    API.send('PATCH', `/leads/${id}`, { status: 'dismissed' }).then(
      () => {
        l.status = 'dismissed';
        l.busy = false;
        setTimeout(
          () => {
            if (/^#\/exp/.test(location.hash || '') && !$('#explore').hidden) rerender();
          },
          H.REDUCE ? 0 : Math.max(0, 280 - (Date.now() - t0))
        );
        H.paths.done(`不感兴趣了：「${short(l.title, 24)}」。`, null, null, null, {
          label: '撤销',
          run: () => restoreLead(id),
        });
      },
      (err) => {
        l.busy = false;
        if (row) row.classList.remove('gone');
        toast(`没记下：${err && err.message ? err.message : err}`);
      }
    );
  }
  function restoreLead(id) {
    API.send('PATCH', `/leads/${id}`, { status: 'new' }).then(
      () => {
        const l = D.leads.find((x) => x.id === id);
        if (l) l.status = 'new';
        if (/^#\/exp/.test(location.hash || '') && !$('#explore').hidden) rerender();
        const here = /^#\/exp\/(wander|briefs)/.test(location.hash || '');
        H.paths.done('放回去了。', here ? null : '#/exp/briefs', here ? '' : '去简报看 →');
      },
      (err) => toast(`没放回去：${err && err.message ? err.message : err}`)
    );
  }
  // 某个作者这个月写的：问接口，一页 100 条
  const AUTHOR = { list: null, key: '' };
  function renderAuthorLens() {
    const list = AUTHORS();
    if (!list.some((x) => x.key === V.author)) V.author = list.length ? list[0].key : '';
    if (!V.author) return '<p class="empty">这个月没有官方作者的新文章。</p>';
    if (!AUTHOR.list || AUTHOR.key !== V.author) {
      AUTHOR.list = pager({ publisher: V.author, first_hand: 1, days: 30, sort: 'newest' }, paintAuthor);
      AUTHOR.key = V.author;
    }
    const a = list.find((x) => x.key === V.author) || { name: '' };
    return `<div class="tprow">${list.map((x) => `<button class="tp mono ${V.author === x.key ? 'cur' : ''}" data-author="${esc(x.key)}">${esc(x.name)}<i>${x.recent}</i></button>`).join('') || '<span class="mono">这个月没有官方作者的新文章。</span>'}</div><h4 class="lib-sec"><span>${esc(a.name)}</span><span class="en">this month · ${AUTHOR.list.total == null ? '…' : nf(AUTHOR.list.total)} 条</span></h4><ol class="items" id="author-list"></ol>`;
  }
  function paintAuthor() {
    if (!entrancesOpen() || V.lens !== 'author') return;
    const host = $('#author-list');
    if (!host) return;
    const P = AUTHOR.list,
      a = AUTHORS().find((x) => x.key === V.author) || { name: '' };
    host.innerHTML =
      rowsHTML(P.rows, BACK.wander) + tailHTML(P) ||
      (P.total == null ? `<li>${LOADING}</li>` : '<li class="empty">这个月没有新的。</li>');
    const en = $('#lens-body h4 .en');
    if (en) en.textContent = `this month · ${P.total == null ? '…' : nf(P.total)} 条`;
    const b = host.querySelector('[data-pmore]');
    if (b) b.onclick = moreOf(P, paintAuthor);
    const x = host.querySelector('.boot [data-retry]');
    if (x) x.onclick = moreOf(P, paintAuthor);
    reveal(null);
  }
  function lensPills() {
    const n = {
      stale: D.tree.counts.stale,
      new: NEW.length,
      author: AUTHORS().reduce((a, x) => a + (x.recent || 0), 0),
      one: LEAVES.filter((x) => x.n.items === 1).length,
      cases: LEAVES.filter((x) => x.n.cases).length,
      stalest: 0,
    };
    const label = {
      stale: '最近被标过时的说法',
      new: '这个月新出现的卡',
      author: '某个官方作者这个月做了什么',
      one: '只有一篇文章撑着的卡',
      cases: '哪张卡被最多案例用到',
      stalest: '哪张卡被标过时最多',
    };
    return Object.keys(label)
      .map(
        (k) =>
          `<button class="lp mono ${V.lens === k ? 'cur' : ''}" data-lens="${k}">${label[k]}<i>${nf(n[k])}${k === 'one' ? ' 张' : k === 'author' && n[k] ? ' 篇' : ''}</i></button>`
      )
      .join('');
  }
  function namesList(rows, extra) {
    return `<ol class="names">${rows.map((r) => `<li class="rv"><a href="#/lib/card/${r.n.id}">${esc(r.n.name)}</a><i class="mono">${extra(r)}</i></li>`).join('')}</ol>`;
  }
  function lensBody() {
    const k = V.lens;
    if (k === 'new') {
      const one = NEW[0];
      return `<p class="rule mono">今天这一期简报里新长的 ${NEW.length} 张，都能走。</p><ol class="items">${NEW.map((c) => `<li class="row rv"><a href="#/lib/card/${c.id}"><span class="src mono">${esc(c.path.join(' › '))}</span><span class="ti">${esc(c.name)}</span><span class="mks mono">${pointCount(c)} 条</span></a></li>`).join('')}</ol>${one ? `<div class="acts"><button class="btn" data-stroll="${one.id}" data-from="explore">从「${esc(short(one.name, 14))}」开始走 →</button></div>` : ''}`;
    }
    if (k === 'one') {
      const rows = LEAVES.filter((x) => x.n.items === 1).slice(0, 14);
      return `<p class="rule mono">全树有 ${nf(LEAVES.filter((x) => x.n.items === 1).length)} 张卡只有一篇来源撑着，下面是前 ${rows.length} 张。只有一篇来源的知识点经不起复现。</p>${namesList(rows, (r) => `${r.n.points} 条 · ${r.n.card_kind_label || ''}`)}<p class="rule mono">名字点开是这张卡在资料库里的整页。</p>`;
    }
    if (k === 'cases') {
      const rows = LEAVES.slice()
        .sort((a, b) => (b.n.cases || 0) - (a.n.cases || 0))
        .slice(0, 8)
        .filter((x) => x.n.cases);
      return `<p class="rule mono">被实践案例用到最多的卡。用得多说明它在真实系统里站得住。</p>${namesList(rows, (r) => `${r.n.cases} 个案例 · ${r.n.items} 篇来源`)}`;
    }
    if (k === 'author') return renderAuthorLens();
    if (k === 'stale') {
      const n = D.tree.counts.stale || 0;
      return `<p class="empty">${n ? `全树标过时的有 ${nf(n)} 条。哪几条、在哪张卡上，这里还没有名单。` : '最近没有被标过时的说法，全树也没有。'}</p>`;
    }
    return '<p class="empty">还没有哪张卡被标过时最多。标过时的说法多了以后，这里按卡排名。</p>';
  }
  function betweenHTML() {
    if (!V.a || !V.b) return '<p class="empty">还没有可对照的卡片。</p>';
    const a = D.cards[V.a],
      b = D.cards[V.b];
    if (!a || !b) return LOADING; // 两张卡的详情按需读，读到了重画
    const ai = cardItems(a),
      bi = cardItems(b),
      shared = bi.filter((i) => ai.some((x) => x.id === i.id));
    const cases = (b.used_in || []).filter((u) => (a.used_in || []).some((x) => x.id === u.id));
    let common = 0;
    while (common < a.path.length && common < b.path.length && a.path[common] === b.path[common]) common++;
    const branchOf = (c) => c.path[c.path.length - 2] || c.path[0];
    return `<dl class="between"><dt>共用来源</dt><dd>${shared.length ? shared.map((i) => `<a href="#/lib/item/${i.id}"${backAttrs(BACK.wander)}>${esc(short(i.title, 44))}</a>`).join('、') : '没有'}</dd><dt>都用在案例</dt><dd>${cases.length ? cases.map((u) => esc(u.title)).join('、') : '没有'}</dd><dt>隔着什么</dt><dd>${common === a.path.length && common === b.path.length ? `同一支「${esc(branchOf(b))}」` : `从「${esc(branchOf(a))}」到「${esc(branchOf(b))}」，${a.path.length + b.path.length - 2 * common} 层`}</dd></dl>`;
  }
  // 两张卡的详情一张一张读（这个接口一张要两秒多），读到了人还在这一页就重画「两张卡之间」
  function loadBetween() {
    LZ()
      .loadCards([V.a, V.b])
      .then(() => {
        if (entrancesOpen()) {
          const el = $('#between');
          if (el) el.innerHTML = betweenHTML();
        }
      });
  }
  function groupHTML() {
    const have = NEW.every((c) => D.cards[c.id]);
    const pairs = [];
    if (have)
      for (let i = 0; i < NEW.length; i++)
        for (let j = i + 1; j < NEW.length; j++) {
          const s = cardItems(NEW[j]).filter((x) => cardItems(NEW[i]).some((y) => y.id === x.id));
          if (s.length) pairs.push({ a: NEW[i], b: NEW[j], s });
        }
    pairs.sort((x, y) => y.s.length - x.s.length);
    if (!have) return `<p class="boot mono">正在读今天的库…</p>`;
    return pairs.length
      ? `<p class="rule mono">今天新长的 ${NEW.length} 张卡，被同一篇来源连起来的有 ${pairs.length} 对。</p><ol class="pairs">${pairs
          .slice(0, 8)
          .map(
            (p) =>
              `<li class="rv"><a href="#/lib/card/${p.a.id}">${esc(short(p.a.name, 18))}</a><span class="lnk mono">共用 ${p.s.length} 篇</span><a href="#/lib/card/${p.b.id}">${esc(short(p.b.name, 18))}</a><i>${esc(short(p.s[0].title, 40))}</i></li>`
          )
          .join('')}</ol>`
      : `<p class="empty">今天新长的 ${NEW.length} 张卡之间还没有共用的来源。</p>`;
  }
  // 今天新长的几张卡的详情一张一张读，读到了重画「一组东西被什么连在一起」
  function loadGroup() {
    LZ()
      .loadCards(NEW.map((c) => c.id))
      .then(() => {
        if (!entrancesOpen()) return;
        const g = $('#group');
        if (!g) return;
        g.innerHTML = groupHTML();
        const h = $('#group-title');
        if (h) h.textContent = `一组东西被什么连在一起 · 今天新长的 ${NEW.length} 张`;
      });
  }
  // 漫游沿用主站阅读层和卡片 ID。正式项目只在首次进入地图时取脚本。
  let wanderAsset;
  function getWanderPage() {
    if (window.HUB_WANDER_PAGE) return Promise.resolve(window.HUB_WANDER_PAGE);
    if (wanderAsset) return wanderAsset;
    wanderAsset = new Promise((resolve, reject) => {
      const script = document.createElement('script');
      script.src = 'wander.js';
      script.onload = () => {
        if (window.HUB_WANDER_PAGE) resolve(window.HUB_WANDER_PAGE);
        else reject(new Error('漫游组件未加载'));
      };
      script.onerror = () => reject(new Error('漫游组件未加载'));
      document.head.append(script);
    }).catch((err) => {
      wanderAsset = null;
      throw err;
    });
    return wanderAsset;
  }
  function renderWander(page) {
    if (location.hash === '#/exp/wander/list') {
      location.hash = '#/exp/wander';
      return;
    } // 列表页退休：地址还在，落到地形图
    const host = $('#explore');
    if ($('#wander-frame', host)) return;
    const empty = !POOL().length;
    host.innerHTML = `<div class="lib-inner wide">
      ${head('wander')}<div class="lib-meta"></div>
      </div><div class="wander-loading" role="status">${
        empty ? '<p>知识树里还没有卡片。</p><a href="#/lib/tree">查看知识树 →</a>' : '<p>正在生成知识地形…</p>'
      }
      </div>`;
    host.scrollTop = 0;
    reveal(page ? { rows: '.wander-entry' } : null);
    if (empty) return;
    const loading = $('.wander-loading', host);
    getWanderPage()
      .then((content) => {
        if (!loading.isConnected || host.hidden || location.hash !== '#/exp/wander') return;
        const frame = document.createElement('iframe');
        frame.id = 'wander-frame';
        frame.title = '漫游 · 知识地形';
        frame.allowFullscreen = true;
        frame.srcdoc = content;
        loading.replaceWith(frame);
      })
      .catch(() => {
        if (!loading.isConnected) return;
        loading.querySelector('p').textContent = '知识地形暂时无法加载。';
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.textContent = '重新加载';
        retry.onclick = () => renderWander(false);
        loading.append(retry);
      });
  }
  // 更多入口：地形图右上角那块面板。列表页退休了（2026-12-31）：不是卡的五个起点和「关联」住在这里，
  // 镜头在地形图左栏，线索在简报和那一期的页上。卡片那张起点就是地形图上的随风和文字页
  const entrancesOpen = () => !$('#sheet').hidden && !!document.querySelector('#sheet .entrances');
  function entrancesHTML() {
    const live = liveLeads();
    const duo = (id, v) =>
      POOL()
        .map((c) => `<option value="${c.id}" ${c.id === v ? 'selected' : ''}>${esc(short(c.name, 24))}</option>`)
        .join('');
    return `<div class="entrances">
      <h3 class="lib-sec"><span>从这里开始 · 五种起点，加时间</span><span class="en">start somewhere</span></h3>
      <div class="ents">${KINDS.filter(([k]) => k !== 'card')
        .map(([k]) => entHTML(k))
        .join('')}</div>
      <h3 class="lib-sec"><span>关联</span><span class="en">connections</span></h3>
      <h4 class="sub4">两张卡之间</h4>
      <div class="duo mono"><label>这张<select id="duo-a">${duo('duo-a', V.a)}</select></label><span>和</span><label>那张<select id="duo-b">${duo('duo-b', V.b)}</select></label></div>
      <div id="between">${betweenHTML()}</div>
      <h4 class="sub4" id="group-title">一组东西被什么连在一起 · 今天新长的 ${NEW.length} 张</h4>
      <div id="group">${groupHTML()}</div>
    </div>`;
  }
  function openEntrances() {
    if (location.hash !== '#/exp/wander') location.hash = '#/exp/wander';
    H.openSheet(
      entrancesHTML(),
      { kind: 'card', id: 'entrances', label: '更多入口' },
      { label: '回到漫游', el: null, scrollY: 0, view: 'explore' }
    );
    if (V.a && V.b && (!D.cards[V.a] || !D.cards[V.b])) loadBetween();
    loadGroup();
  }
  // 面板开着就只重画面板（换一个、不感兴趣），返回 true
  function rerenderEntrances() {
    if (!entrancesOpen()) return false;
    H.rerenderSheet(entrancesHTML());
    return true;
  }

  // 位置不动地重画现在这一页：全局变了（线索处理过、任务跑完了）以后调用，从全局里重新取，不重放进场的动效
  function rerender() {
    const h = location.hash || '';
    if (!h.startsWith('#/exp') || $('#explore').hidden) return;
    const keep = $('#explore').scrollTop,
      p = h.slice(2).split('/'),
      sub = p[1] || 'briefs',
      arg = p[2] ? decodeURIComponent(p[2]) : '';
    if (sub === 'worth') renderWorth(false);
    else if (sub === 'topics') renderTopics(arg);
    else if (sub === 'wander') renderWander(false);
    else if (sub === 'issue') {
      if (!$('#explore [data-retry]')) renderIssue(arg);
    } else renderBriefs();
    $('#explore').scrollTop = keep;
  }
  const runsChanged = () => {
    if (/^#\/exp/.test(location.hash || '') && !$('#explore').hidden) rerender();
  };

  // ── 事件 ──────────────────────────────────
  document.addEventListener('click', (e) => {
    const t = e.target;
    let el;
    if ((el = t.closest('[data-back-to]')) && !e.defaultPrevented) {
      e.preventDefault();
      const from = location.hash,
        to = el.getAttribute('href');
      location.hash = to;
      history.replaceState({ libBack: { hash: from, label: el.dataset.backLabel } }, '');
      return;
    }
    if ((el = t.closest('[data-win]'))) {
      e.preventDefault();
      V.win = +el.dataset.win;
      renderWorth(false);
      return;
    }
    if ((el = t.closest('[data-lens]'))) {
      e.preventDefault();
      V.lens = el.dataset.lens;
      const keep = $('#explore').scrollTop;
      renderWander(false);
      $('#explore').scrollTop = keep;
      return;
    }
    if ((el = t.closest('[data-author]'))) {
      e.preventDefault();
      V.author = el.dataset.author;
      const keep = $('#explore').scrollTop;
      renderWander(false);
      $('#explore').scrollTop = keep;
      return;
    }
    if (
      (el = t.closest('[data-pmore]')) &&
      !el.closest('#worth-main') &&
      !el.closest('#worth-low') &&
      !el.closest('#topic-list')
    )
      return; // 作者镜头下的「更早的」已经接上了（paintAuthor）
    if ((el = t.closest('[data-shuffle]'))) {
      e.preventDefault();
      V.draw[el.dataset.shuffle] = draw(el.dataset.shuffle);
      rerenderEntrances();
      return;
    }
    if ((el = t.closest('[data-no]'))) {
      e.preventDefault();
      const k = el.dataset.no;
      V.no.add(String(V.draw[k] && V.draw[k].id));
      V.draw[k] = draw(k);
      rerenderEntrances();
      toast('藏起来了，这次打开里不再出现。');
      return;
    } // 只记在这次打开里，不写回接口
    if ((el = t.closest('button[data-issue]'))) {
      e.preventDefault();
      const box = el.closest('li').querySelector('.idetail');
      if (!box) return;
      const open = box.hidden;
      box.hidden = !open;
      V.openIssue = open ? el.dataset.issue : '';
      el.textContent = open ? '收起' : '看记录';
      el.setAttribute('aria-expanded', String(open));
      if (open) box.querySelectorAll('.rv').forEach((x) => x.classList.add('in'));
      return;
    } // 只认往期行里那个按钮；一期的正文包在 data-issue 里，引用点下去不归这里
    if ((el = t.closest('[data-no-lead]'))) {
      e.preventDefault();
      dismissLead(el.dataset.noLead, el);
      return;
    }
    if ((el = t.closest('[data-lead-follow]'))) {
      e.preventDefault();
      if (H.paths) H.paths.followLead(el.dataset.leadFollow, el);
      return;
    }
    if ((el = t.closest('[data-lead-research]'))) {
      e.preventDefault();
      const l = D.leads.find((x) => x.id === el.dataset.leadResearch);
      if (l && H.paths)
        H.paths.startResearch({
          q: l.title,
          depth: 'quick',
          why: '来自探索的一条线索。',
          lead: l.id,
          from: el,
          back: '回到探索',
        });
      return;
    }
  });
  document.addEventListener('change', (e) => {
    if (e.target.id === 'duo-a') V.a = e.target.value;
    else if (e.target.id === 'duo-b') V.b = e.target.value;
    else return;
    $('#between').innerHTML = betweenHTML();
    if (V.a && V.b && (!D.cards[V.a] || !D.cards[V.b])) loadBetween();
  });
  window.addEventListener('hashchange', route);
  H.explore = { route, leave, esc: escKey, rerender, runsChanged, entrances: openEntrances };
  route();
})();
