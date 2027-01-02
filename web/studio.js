// studio.js — 成稿（正文在这里读、节标题导航、引用）、报告（正文、引用）、演示（库里真实的页、下载）、回顾（从记录里算的数字）。接在 topics.js 之后，地址以 #/studio 开头。
// 数据从接口来：成稿的节和知识点、报告的全文（启动时读）、演示的页面（按需读 /slides/decks/{id}）。从报告做成演示（做成演示底片 → POST /slides/decks/from-report）、导入成稿是真的；生成回顾是第七批。
(function () {
  const H = window.HUB,
    L = H && H.library;
  if (!H || !L) return;
  const { $, $$, esc, D, S, toast, fmtDate, fmtMD, short, cardPoints, tease, LOADING, errLine } = H;
  const API = H.API,
    LZ = H.L;
  const nf = (n) => n.toLocaleString('zh-CN');
  const d10 = (iso) => (iso || '').slice(0, 10);
  const DEPTH = { quick: '快速研究', standard: '标准研究', deep: '深挖' };
  const DOCS = D.docs.slice().sort((a, b) => b.imported_at.localeCompare(a.imported_at));
  // 导入成稿跑完以后名单换一遍（common.js 在任务面板跟到结束时叫 docsChanged），正开着成稿这一页就重画
  function docsChanged() {
    DOCS.splice(0, DOCS.length, ...D.docs.slice().sort((a, b) => b.imported_at.localeCompare(a.imported_at)));
    if (/^#\/studio\/docs/.test(location.hash)) route();
  }
  const REPORTS = D.reports.slice().sort((a, b) => b.finished_at.localeCompare(a.finished_at));
  const TEXT = window.HUB_DOCS || {}; // 成稿：启动时只有节标题（搜索面板要索引），正文和引用表在打开时读（boot.js 的 loadDoc），读到了 loaded 为真
  const docReady = (id) => !!(TEXT[id] && TEXT[id].loaded);
  const titleOf = (r) => ((r.md ? r.md.split('\n').find((l) => l.trim()) : '') || r.question).replace(/^#+\s*/, '');
  // 来源有几条：真报告的 sources 是自己的来源表（引用要对它），演示报告记的是一个数
  const srcCount = (r) => (r && Array.isArray(r.sources) ? r.sources.length : (r && +r.sources) || 0);
  // 报告归在哪个课题下；没有就是「未归入课题」。r.topic：undefined 是还没读到（owners 读一次 /runs 才知道），null 是读过了、没有
  const owner = (r) => {
    if (r.topic === undefined) return '';
    if (!r.topic) return '<span class="none">未归入课题</span>';
    return `<a class="depth" href="#/topics/${r.topic}">归入课题：${esc(short(H.paths && typeof H.paths.topicName === 'function' ? H.paths.topicName(r.topic) : r.topic, 26))} →</a>`;
  };
  // 每份报告归在哪个课题下：启动时的名单不带这个（boot.js 的 D.reports 没有它），问一次 /runs?type=research 记到 REPORTS 的行上
  let OWNERS = null;
  function owners() {
    if (OWNERS) return Promise.resolve(OWNERS);
    return API.get('/runs', { type: 'research', limit: 100 }).then(
      (r) => {
        OWNERS = {};
        V.ownersDone = true;
        (r.runs || []).forEach((x) => {
          OWNERS[x.id] = x.topic_id || null;
          const row = REPORTS.find((y) => y.id === x.id);
          if (row && row.topic === undefined) row.topic = x.topic_id || null;
        });
        return OWNERS;
      },
      () => {
        OWNERS = {};
        V.ownersDone = true;
        return OWNERS;
      }
    );
  }
  const V = {
    deck: (D.decks[0] || {}).id || '',
    page: 0,
    range: 30,
    docId: null,
    spyKey: null,
    spyRaf: 0,
    anim: 0,
    tocPinned: new Set(),
    tocShut: new Set(),
    citeMap: {},
    docNodes: {},
    report: null,
    saving: false,
    ownersDone: false,
  };
  const deckById = (id) => D.decks.find((d) => d.id === id) || null;

  // ── 路由 ──────────────────────────────────
  function route() {
    const h = location.hash || '',
      host = $('#studio');
    observer?.disconnect();
    stopAnim();
    V.jump = null;
    if (!h.startsWith('#/studio')) {
      if (!host.hidden) leave();
      return;
    }
    if (host.hidden) enter();
    const p = h.slice(2).split('/'),
      sub = p[1] || 'docs',
      arg = p[2] ? decodeURIComponent(p[2]) : '';
    if (sub !== 'doc') V.docId = null;
    if (sub !== 'report') V.report = null;
    if (sub === 'report' && arg) renderReport(arg, p[3]);
    else if (sub === 'doc' && arg) renderDoc(arg, p[3] ? decodeURIComponent(p[3]) : '');
    else if (sub === 'deck' && arg) {
      V.deck = arg;
      V.page = 0;
      renderDecks(true);
    } else if (sub === 'reports') renderReports(true);
    else if (sub === 'decks') renderDecks(true);
    else if (sub === 'review') renderReview(true);
    else renderDocs(true);
    H.navShow(true);
  }
  function enter() {
    if (S.view === 'home' && !document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    S.view = 'studio';
    document.body.dataset.view = 'studio';
    $('#stroll').hidden = true;
    $('#topic').hidden = true;
    $('#library').hidden = true;
    $('#explore').hidden = true;
    $('#topics').hidden = true;
    $('#studio').hidden = false;
    document.body.classList.add('locked');
  }
  function leave() {
    $('#studio').hidden = true;
    V.docId = V.report = null;
    observer?.disconnect();
    stopAnim();
    V.jump = null;
    if ((location.hash || '').startsWith('#/studio'))
      history.replaceState(null, '', location.pathname + location.search);
    S.view = 'home';
    document.body.dataset.view = 'home';
    document.body.classList.remove('locked');
    window.scrollTo(0, S.scrollY);
    H.afterLeave();
  }
  // 从别的空间进来时，历史记录带着回去的地址和说法
  const repBack = () => {
    const b = history.state && history.state.libBack;
    const ok =
      b && (/^#\/(topics|exp)\//.test(b.hash || '') || (b.any && /^#\/(lib|exp|topics|studio)\//.test(b.hash || '')));
    return ok ? b : { hash: '#/studio/reports', label: '回到报告' };
  }; // 从搜索面板来时也带来处
  function escKey() {
    const h = location.hash;
    if (/^#\/studio\/report\//.test(h)) {
      location.hash = repBack().hash;
      return true;
    }
    if (/^#\/studio\/doc\//.test(h)) {
      location.hash = '#/studio/docs';
      return true;
    }
    if (/^#\/studio\/deck\//.test(h)) {
      location.hash = '#/studio/decks';
      return true;
    }
    return false;
  }
  // 演示里左右键翻页
  const flip = (key) => {
    const pages = (D.deck_details[V.deck] || {}).pages || [];
    if (!pages.length) return false;
    if (key === 'ArrowRight' && V.page < pages.length - 1) {
      V.page++;
      renderDecks(false);
      return true;
    }
    if (key === 'ArrowLeft' && V.page > 0) {
      V.page--;
      renderDecks(false);
      return true;
    }
    return false;
  };
  const reveal = () => {
    const rows = $$('#studio .rv');
    const red = H.REDUCE || document.documentElement.classList.contains('no-scrub');
    if (!('IntersectionObserver' in window) || red) {
      rows.forEach((x) => x.classList.add('in'));
      return;
    }
    const io = new IntersectionObserver(
      (es) =>
        es.forEach((e) => {
          if (e.isIntersecting) {
            e.target.classList.add('in');
            io.unobserve(e.target);
          }
        }),
      { root: $('#studio'), rootMargin: '0px 0px 6% 0px' }
    );
    rows.forEach((x) => io.observe(x));
  };
  // 页头。四类后面的是数，搭一页时由 entrance.js 从 0 数一遍。回顾还不能生成
  const head = (cur) => {
    const n = {
      docs: [DOCS.length, ' 篇'],
      reports: [REPORTS.length, ' 份'],
      decks: [D.decks.length, ' 个'],
      review: (D.reviews || []).length ? [(D.reviews || []).length, ' 份'] : null,
    };
    return `<div class="lib-top in"><h1 class="lib-h">成果</h1></div><nav class="lib-switch in d1" aria-label="成果的四类">${[
      ['docs', '成稿'],
      ['reports', '报告'],
      ['decks', '演示'],
      ['review', '回顾'],
    ]
      .map(
        ([k, l]) =>
          `<a href="#/studio/${k}" class="${cur === k ? 'cur' : ''}"${cur === k ? ' aria-current="page"' : ''}>${l}${n[k] ? `<i data-count="${n[k][0]}" data-unit="${n[k][1]}">${n[k][0]}${n[k][1]}</i>` : ''}</a>`
      )
      .join('')}</nav>`;
  };
  // 搭一页：H.enter 放骨架加名单的节拍。位置不动的重画（翻页、换范围、生成）：骨架撤掉，行进视口时浮现
  const arrive = (o) => H.enter($('#studio'), o); // 不能叫 enter：这个文件里 enter() 是进空间
  const viewsRow = (cur) =>
    `<nav class="lib-views mono" aria-label="成果的四类">${[
      ['docs', '成稿'],
      ['reports', '报告'],
      ['decks', '演示'],
      ['review', '回顾'],
    ]
      .map(
        ([k, l]) =>
          `<a href="#/studio/${k}" class="${cur === k ? 'cur' : ''}"${cur === k ? ' aria-current="page"' : ''}>${l}</a>`
      )
      .join('')}</nav>`;

  // ── 成稿 ──────────────────────────────────
  // 成稿和研究报告共享书架。偏好只保存在本机，封面依据文档 ID 生成。
  let mode = 'shelf',
    observer,
    shelf,
    previewTimer;
  const editionKey = 'hub-studio-view';
  try {
    if (localStorage.getItem(editionKey) === 'list') mode = 'list';
  } catch (_) {}
  const serial = (n) => String(n).padStart(2, '0');
  function seedOf(id) {
    let n = 0;
    for (const c of String(id)) n = (n * 31 + c.codePointAt(0)) >>> 0;
    return n;
  }
  // 两种线版，分别从流带与涡心展开。只为视口附近的封面分配画布。
  function engrave(canvas) {
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const n = +canvas.dataset.print,
      curve = n % 2;
    const phase = n * 0.79,
      { sin, cos, PI } = Math;
    canvas.width = 800;
    canvas.height = 560;
    ctx.scale(2, 2);
    ctx.strokeStyle = getComputedStyle(canvas).color;
    for (let j = 0; j < 93; j++) {
      const v = j / 92;
      ctx.beginPath();
      ctx.globalAlpha = 0.65 + 0.27 * cos(19 * v + phase);
      ctx.lineWidth = j % 12 === 0 ? 1.55 : 0.84;
      for (let i = 0; i <= 180; i++) {
        const t = i / 180;
        let x, y;
        if (curve) {
          x = 463 * t - 30 + 25 * sin(6 * t + 3 * v + phase);
          y = 65 + 173 * v + (31 + 39 * (1 - v)) * sin(6 * t + 4 * v + phase) + 27 * sin(11 * t - 1.8 * v + phase);
          y = 140 + (y - 140) * 0.91;
        } else {
          const a = 2 * PI * t,
            r = 42 + 196 * v + 13 * sin(a * 3 + 5 * v + phase) + 9 * cos(5 * a - v + phase);
          x = 188 + r * cos(a) + 39 * sin(4 * v + phase);
          y = 155 + r * (0.62 * sin(a) - 0.26 * cos(a)) + 30 * cos(5 * v + phase);
        }
        const dy = y - 140;
        if (Math.abs(dy) > 100) y = 140 + Math.sign(dy) * (100 + 37 * Math.tanh((Math.abs(dy) - 100) / 37));
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      if (!curve) ctx.closePath();
      ctx.stroke();
    }
  }
  function mountPrints() {
    const canvases = $$('#studio [data-print]');
    if (!('IntersectionObserver' in window)) {
      canvases.forEach(engrave);
      return;
    }
    observer = new IntersectionObserver(
      (es) =>
        es.forEach(({ target, isIntersecting }) => {
          if (!target.isConnected) return;
          if (isIntersecting) engrave(target);
          else target.width = 0;
        }),
      { root: $('#studio'), rootMargin: '250px' }
    );
    canvases.forEach((c) => observer.observe(c));
  }
  const bookUrl = (report, b) => '#/studio/' + (report ? 'report/' : 'doc/') + encodeURIComponent(b.id);
  const bookTitle = (report, b) => (report ? titleOf(b) : b.title);
  function book(report, b, i) {
    const n = seedOf(b.id),
      title = bookTitle(report, b);
    const suffix = title.match(/^(.{2,13})[-—]([a-zA-Z ]{2,14})$/);
    const lines = suffix ? esc(suffix[1]) + '<em>' + esc(suffix[2]) + '</em>' : esc(title);
    const edition = report ? DEPTH[b.depth] || b.depth : b.edition;
    const date = d10(report ? b.finished_at : b.imported_at);
    const weight = Array.from(title).reduce((k, c) => k + (c.charCodeAt(0) > 255 ? 1 : 0.51), 0);
    const size = weight > 26 ? 'small' : weight > 14 && !suffix ? 'medium' : 'large';
    return `<li><a class="publication" href="${bookUrl(report, b)}" data-book="${i}" aria-label="阅读《${esc(title)}》">
      <span class="book-page ink-${n % 4}">
        <span class="book-imprint"><i>${report ? 'Research' : 'Essay'}</i><i>No. ${serial(i + 1)}</i></span>
        <span class="book-title display ${size}">${lines}</span>
        <canvas width="0" height="0" data-print="${n}" aria-hidden="true"></canvas>
        <span class="book-footer"><i>AI Intelligence Hub</i><span class="mono">${esc(date.replaceAll('-', '.'))}</span></span>
      </span>
      <span class="book-label mono">${esc(edition)} · ${nf(b.chars ?? b.report_chars ?? 0)} 字 <span class="goto">↗</span></span>
      ${weight > 36 ? `<span class="full-title">${esc(title)}</span>` : ''}
      ${!report && b.counts.stale ? `<span class="old-source">依据过时 ${b.counts.stale} 处</span>` : ''}
    </a></li>`;
  }
  function showBook(i) {
    const rail = $('#studio .impression');
    if (!rail || !shelf || shelf.active === i) return;
    const { report, rows } = shelf,
      b = rows[i];
    if (!b) return;
    shelf.active = i;
    const url = bookUrl(report, b);
    const sections = report ? reportIndex(b) : TEXT[b.id]?.sections || [];
    const c = b.counts || {};
    const stats = report
      ? b.sources != null
        ? srcCount(b) + ' 条来源'
        : ''
      : `${c.cards} 张卡 · ${nf(c.points || 0)} 条知识点 · ${c.cases} 个案例`;
    const toc = sections
      .slice(0, 5)
      .map(
        (s, j) =>
          `<li><a href="${url}/${encodeURIComponent(report ? s.key : docKey(s, j))}"><span class="mono">${esc(s.no || serial(j + 1))}</span><span>${esc(s.t)}</span></a></li>`
      )
      .join('');
    $$('#studio [data-book]').forEach((a) => a.classList.toggle('chosen', +a.dataset.book === i));
    rail.innerHTML = `<div class="impression-key"><i>No. ${serial(i + 1)}</i><span class="mono">${report ? '研究报告' : '成稿'}${sections.length ? ' · ' + sections.length + ' 节' : ''}</span></div>
      <h2 class="display">${esc(bookTitle(report, b))}</h2>
      ${report ? `<div class="impression-credit mono" data-owner="${i}">${owner(b)}</div>` : ''}
      ${stats ? `<div class="impression-count mono">${stats}</div>` : ''}
      ${toc ? `<ol>${toc}</ol>` : ''}
      <a class="open-book" href="${url}">阅读全文 <span>→</span></a>`;
  }
  function renderBooks(report, page) {
    const host = $('#studio'),
      rows = report ? REPORTS : DOCS;
    const y = page ? 0 : host.scrollTop;
    const order = report ? 'reports' : 'docs';
    const total = report
      ? `${rows.length} 份报告 · <a href="#/topics">前往课题 →</a>`
      : `${rows.length} 篇成稿 · ${nf(rows.reduce((a, b) => a + (b.counts.points || 0), 0))} 条知识点`;
    const tool = (id, name) =>
      `<button type="button" data-arrangement="${id}" aria-pressed="${mode === id}">${name}</button>`;
    const buttons = `<div class="arrange" role="group" aria-label="成果排列">${tool('shelf', '书架')}${tool('list', '列表')}</div>`;
    observer?.disconnect();
    const print = mode === 'shelf' && rows.length;
    shelf = { report, rows, active: -1 };
    const body = print
      ? `<div class="shelf"><ol class="volumes">${rows.map((b, i) => book(report, b, i)).join('')}</ol><aside class="impression" aria-label="选中作品的目录"></aside></div>`
      : rows.length
        ? report
          ? reportList()
          : docList()
        : `<p class="empty">${report ? '暂无报告。可从课题页发起研究。' : '暂无成稿。'}</p>`;
    host.innerHTML = `<div class="lib-inner wide">${head(order)}${report ? '' : `<div class="verbs"><button class="v1" data-import="1">导入成稿</button></div>`}<div class="lib-meta book-toolbar mono in d2"><span>${total}</span>${rows.length ? buttons : ''}</div>${body}</div>`;
    if (print) {
      mountPrints();
      showBook(0);
    }
    page
      ? arrive({ rows: print ? '.volumes > li' : '.tlist > li', step: 100, from: 250, cap: 4, fade: true })
      : (arrive(null), reveal());
    host.scrollTop = y;
    if (report && !V.ownersDone && rows.some((r) => r.topic === undefined))
      owners().then(() => {
        if ($('#studio').hidden || location.hash !== '#/studio/reports') return;
        $$('#studio [data-owner]').forEach((el) => (el.innerHTML = owner(rows[+el.dataset.owner])));
      });
  }
  const renderDocs = (page) => renderBooks(false, page);
  const renderReports = (page) => renderBooks(true, page);
  // 横穿另一册去点右侧目录时保留当前目录。停下才换书，键盘焦点则立即更新。
  $('#studio').addEventListener('pointermove', (e) => {
    clearTimeout(previewTimer);
    const a = e.target.closest('[data-book]');
    if (a && e.pointerType !== 'touch')
      previewTimer = setTimeout(() => {
        if (a.isConnected && a.matches(':hover')) showBook(+a.dataset.book);
      }, 110);
  });
  $('#studio').addEventListener('focusin', (e) => {
    clearTimeout(previewTimer);
    const a = e.target.closest('[data-book]');
    if (a) showBook(+a.dataset.book);
  });
  $('#studio').addEventListener('click', (e) => {
    const button = e.target.closest('[data-arrangement]');
    if (!button || !shelf) return;
    const id = button.dataset.arrangement;
    if (id === mode) return;
    mode = id;
    try {
      localStorage.setItem(editionKey, mode);
    } catch (_) {}
    renderBooks(shelf.report, false);
    $('#studio [data-arrangement="' + id + '"]').focus({ preventScroll: true });
  });
  const docList = () =>
    `<ol class="tlist">${DOCS.map(
      (d) => `<li class="trow rv"><a class="tq display" href="#/studio/doc/${d.id}">${esc(d.title)}</a>
        <div class="tm mono"><span>${esc(d.edition)}</span><span>${d10(d.imported_at)} 导入</span><span>${nf(d.chars)} 字</span><span>${(TEXT[d.id] || { sections: [] }).sections.length || d.counts.sections} 节${TEXT[d.id] && TEXT[d.id].refs ? ` · ${TEXT[d.id].refs.length} 条引用` : ''} · ${d.counts.cards} 张卡 · ${nf(d.counts.points)} 条知识点 · ${d.counts.cases} 个案例</span>${d.counts.stale ? `<span class="chg">依据过时 ${d.counts.stale} 处</span>` : '<span>依据没有过时</span>'}</div>
        <ul class="thead"><li>导入后它的每一条知识点和案例都挂在树上的卡里。正文在这里读，节标题在右边，引用能点开。</li></ul>
        <div class="tacts mono"><a href="#/studio/doc/${d.id}">读 →</a></div></li>`
    ).join('')}</ol>`;
  const reportList = () =>
    `<ol class="tlist">${REPORTS.map(
      (r, i) => `<li class="trow rv"><a class="tq display" href="#/studio/report/${r.id}">${esc(titleOf(r))}</a>
        <div class="tm mono"><span>${DEPTH[r.depth] || r.depth}</span><span>${d10(r.finished_at)} 完成</span><span>${nf(r.report_chars)} 字</span><span>${srcCount(r)} 条来源</span><span data-owner="${i}">${owner(r)}</span></div>
        <ul class="thead"><li>问的是：${esc(r.question)}</li></ul>
        <div class="tacts mono"><a href="#/studio/report/${r.id}">读 →</a></div></li>`
    ).join('')}</ol>`;
  // 成稿的阅读层：按节渲染，右边是节标题导航（跟着滚动高亮、点一下跳过去），地址里带节号 #/studio/doc/<id>/<节号> 能直接到达。
  // 接口给了每一节的标题、层级和导入时读出的知识点（落在哪张卡上），没有给正文：节下面写的是这些知识点
  const docKey = (s, i) => s.no || `i${i}`;
  const isPart = (s) => s.lv === 1 && s.x != null && !s.x.trim() && /^第.+部分/.test(s.t);
  const secHead = (s, i) => {
    const key = docKey(s, i);
    if (isPart(s))
      return {
        key,
        html: `<div class="dpart" data-sec="${key}"><span class="mono part-k">part</span><h2 class="md-h part">${esc(s.t)}</h2></div>`,
      };
    const h = s.lv === 1 ? 'h2' : s.lv === 2 ? 'h3' : 'h4';
    const pts = s.points || [];
    const body =
      s.x != null
        ? s.x.trim()
          ? mdRender(s.x)
          : ''
        : pts.length
          ? `<ol class="gclaims doc-pts">${pts.map((p) => `<li class="rv"><div class="m mono"><span class="nature">${esc(p.facet || '')}</span>${H.stateChip(p.stale ? 'stale' : 'single', p.stale ? '' : '单一来源')}${p.starred ? '<span>★</span>' : ''}</div><p>${esc(p.text)}</p><p class="src mono">来自 <a href="#/lib/card/${esc(p.card && p.card.id)}">${esc(p.card ? p.card.name : '')}</a>${p.quote ? ` · 「${esc(short(p.quote, 60))}」` : ''}</p></li>`).join('')}</ol>`
          : '';
    return {
      key,
      html: `<section class="dsec lv${s.lv}" data-sec="${key}"><${h} class="md-h lv${s.lv}">${s.no ? `<span class="no">${esc(s.no)}</span>` : ''}${esc(s.t)}</${h}>${s.pts ? `<div class="dsec-k mono">导入时读出 ${s.pts} 条知识点${s.cards > 1 ? ` · 落在 ${s.cards} 张卡上` : ''}</div>` : ''}${body}</section>`,
    };
  };
  function renderDoc(id, sec) {
    const d = DOCS.find((x) => x.id === id);
    if (!d) {
      renderDocs(true);
      return;
    }
    const host = $('#studio');
    if (TEXT[id] && V.docId === id && host.querySelector('.doc-body')) {
      scrollToSec(sec || '', 'auto');
      return;
    } // 同一篇只换节号：不重画，只滚
    V.docId = id;
    V.spyKey = null;
    V.tocPinned = new Set();
    V.tocShut = new Set();
    if (!docReady(id)) {
      // 正文按需读：先写一行，读到了人还在这一篇才画
      host.innerHTML = `<div class="lib-inner read"><div class="body in">${viewsRow('docs')}<a class="back" href="#/studio/docs">← 回到成稿</a><div class="k mono"><span>成稿</span><span class="en">essay</span><span>${esc(d.edition)}</span><span>${nf(d.chars)} 字</span></div><h1 class="lib-h item-h">${esc(d.title)}</h1>${LOADING}</div><aside class="margin"></aside></div>`;
      host.scrollTop = 0;
      LZ.loadDoc(id).then(
        () => {
          if ((location.hash || '').startsWith('#/studio/doc/' + id)) renderDoc(id, sec);
        },
        (err) => {
          if (!(location.hash || '').startsWith('#/studio/doc/' + id)) return;
          host.querySelector('.body').innerHTML += errLine(err);
          H.wireRetry(host, () => renderDoc(id, sec));
        }
      );
      return;
    }
    const tx = TEXT[id],
      secs = tx.sections,
      refs = tx.refs || [];
    const figs = secs.reduce((a, s) => a + ((s.x || '').match(/见图 ?\d+/g) || []).length, 0);
    const noText = secs.every((s) => s.x == null); // 接口没有带回正文：只有节标题和读出的知识点
    V.citeMap = {};
    V.docNodes = {};
    const toc = [];
    let c1 = null,
      c2 = null;
    const body = secs
      .map((s, i) => {
        const node = { key: docKey(s, i), s, kids: [] };
        V.docNodes[node.key] = s;
        if (s.lv === 1) {
          toc.push(node);
          c1 = node;
          c2 = null;
        } else if (s.lv === 2) {
          if (!c1) toc.push((c1 = { key: '', s: { t: '', lv: 1, no: '' }, kids: [] }));
          c2 = node;
          c1.kids.push(node);
        } else {
          if (c2 || c1) (c2 || c1).kids.push(node);
          else toc.push(node);
        }
        if (!/参考文献|Reference/.test(s.t)) {
          for (const m of (s.x || '').match(/\[(\d{1,3})\]/g) || []) {
            const n = +m.slice(1, -1);
            (V.citeMap[n] = V.citeMap[n] || []).push(node);
          }
        } // 参考文献那一节自己不算引用处
        return secHead(s, i).html;
      })
      .join('');
    const tocLI = (n) =>
      `<li class="lv${n.s.lv}${n.kids.length ? ' has' : ''}" data-key="${esc(n.key)}">${n.key ? `<a href="#/studio/doc/${id}/${encodeURIComponent(n.key)}" data-sec="${esc(n.key)}">${n.s.no ? `<span class="no">${esc(n.s.no)}</span>` : ''}<span class="tt">${esc(n.s.t)}</span></a>` : ''}${n.kids.length ? `<button class="x mono" data-toc-toggle="${esc(n.key)}" aria-expanded="false" aria-label="展开或收起这一节下面的小节">${n.kids.length}</button><ol>${n.kids.map(tocLI).join('')}</ol>` : ''}</li>`;
    host.innerHTML = `<div class="lib-inner read"><div class="body in">${viewsRow('docs')}
      <a class="back" href="#/studio/docs">← 回到成稿</a>
      <div class="k mono"><span>成稿</span><span class="en">essay</span><span>${esc(d.edition)}</span><span>${d10(d.dated_at)} 定稿，${d10(d.imported_at)} 导入</span><span>${nf(d.chars)} 字</span><span>${secs.length} 节</span>${refs.length ? `<span>${refs.length} 条引用</span>` : ''}<span>依据过时 ${(d.counts || {}).stale || 0} 处</span></div>
      <h1 class="lib-h item-h">${esc(d.title)}</h1>
      <p class="doc-note mono">${noText ? `读的是 ${d10(d.imported_at)} 导入的那一版。接口没有带回正文，下面是节标题和导入时从每一节读出的知识点。` : `读的是 ${d10(d.imported_at)} 导入的那一版。${figs ? `正文里 ${figs} 处写着「见图 n」，图不在导入里。` : ''}`}</p>
      <div class="doc-bar"><span class="now mono"></span><button class="btn ghost" data-toc-open="1">目录</button></div>
      <div class="rtext doc-body">${body}</div>
    </div><aside class="margin doc-margin"><div class="th doc-th"><span>目录</span><span class="pos mono"></span></div><div class="doc-prog"><i></i></div><nav class="doc-toc" aria-label="节标题"><ol>${toc.map(tocLI).join('')}</ol></nav><button class="btn ghost doc-all" data-toc-open="1">全部节标题</button></aside></div>`;
    host.scrollTop = 0;
    $$('#studio .doc-toc li.has').forEach((l) => l.setAttribute('aria-expanded', 'false'));
    scrollToSec(sec || '', 'auto');
    // 带着节号进来时，得意黑换上之后标题的位置会变：字体齐了再落一次
    if (sec && document.fonts && document.fonts.ready) {
      const want = sec;
      document.fonts.ready.then(() => {
        if (V.docId === id && V.spyKey === want) scrollToSec(want, 'auto');
      });
    }
  }
  // 跳到某一节：标题落在顶栏下面 70 像素处（窄屏有目录条时在它下面），和导航高亮的判定线一致。
  // 平滑滚动自己走：Chrome 的平滑滚动改了正文之后还会往旧目标飘，而且长距离要好几秒
  let animNo = 0;
  const stopAnim = () => {
    animNo++;
    if (V.anim) {
      cancelAnimationFrame(V.anim);
      V.anim = 0;
    }
  };
  function scrollToSec(key, behavior) {
    const host = $('#studio');
    let target = null;
    if (key) {
      const blk = $(`#studio :is(.doc-body,.report-body) [data-sec="${CSS.escape(key)}"]`);
      target = blk && (blk.querySelector('.md-h') || blk);
    }
    const smooth = !!behavior && !H.REDUCE && !document.documentElement.classList.contains('no-scrub');
    const bar = $('#studio .doc-bar');
    const off = bar && getComputedStyle(bar).display !== 'none' ? 54 + bar.offsetHeight + 22 : 70; // 窄屏有目录条：标题落在它下面
    const topOf = () =>
      target ? target.getBoundingClientRect().top - host.getBoundingClientRect().top + host.scrollTop - off : 0;
    const first = Math.max(0, Math.min(topOf(), host.scrollHeight - host.clientHeight));
    // 末几节的标题可能无法滚到窗口顶部。跳到页面尽头时仍高亮实际选择的章节。
    V.jump = target ? { key, top: first } : null;
    stopAnim();
    if (smooth) {
      const from = host.scrollTop,
        dist = first - from,
        dur = Math.min(640, 260 + Math.abs(dist) / 25),
        t0 = performance.now(),
        no = animNo;
      const step = (now) => {
        if (no !== animNo) return;
        const t = Math.min(1, (now - t0) / dur);
        host.scrollTop = from + dist * (1 - Math.pow(1 - t, 3));
        if (t < 1) V.anim = requestAnimationFrame(step);
        else {
          V.anim = 0;
          docSpy(true);
        }
      };
      V.anim = requestAnimationFrame(step);
    } else host.scrollTop = first;
    docSpy(true);
    if (!key) return;
    // 刚渲染完字体还在换位：等一帧按新的位置再落一次。节号不存在（地址手敲错了）就停在顶上
    requestAnimationFrame(() => {
      if (!(V.docId || V.report) || !target || !target.isConnected) return;
      const top = Math.max(0, topOf());
      if (Math.abs(top - first) > 1 && !smooth) {
        host.scrollTop = top;
        docSpy(true);
      }
    });
  }
  // 读到一半自己滚走：手上的一次输入就停掉正在走的动画
  ['wheel', 'touchstart', 'pointerdown'].forEach((ev) =>
    $('#studio').addEventListener(ev, stopAnim, { passive: true })
  );
  document.addEventListener('keydown', (e) => {
    if ((V.docId || V.report) && /^(Arrow|Page|Home|End| )/.test(e.key)) stopAnim();
  }); // ← → 在成稿里不翻页，报告、演示的按键不受影响
  // 读到哪里：目录里反白、它所在的章和小节展开、左上角写节号、进度条走；只在这一节变了的时候动 DOM
  function docSpy(force) {
    const host = $('#studio'),
      blks = $$('#studio :is(.doc-body,.report-body) [data-sec]');
    if (!blks.length || !(V.docId || V.report)) return;
    const bar = $('#studio .doc-bar');
    const off = bar && getComputedStyle(bar).display !== 'none' ? 54 + bar.offsetHeight + 22 : 70; // 窄屏有目录条：标题落在它下面
    const line = host.getBoundingClientRect().top + off + 24;
    let cur = blks[0]; // 判定线放宽 24 像素：刚跳过去的节，字体换位之后也算它
    for (const b of blks) {
      if ((b.querySelector('.md-h') || b).getBoundingClientRect().top <= line) cur = b;
      else break;
    }
    if (V.jump && Math.abs(host.scrollTop - V.jump.top) < 2)
      cur = blks.find((b) => b.dataset.sec === V.jump.key) || cur;
    else if (host.scrollTop > 0 && host.scrollTop + host.clientHeight >= host.scrollHeight - 1)
      cur = blks[blks.length - 1];
    const key = cur.dataset.sec;
    if (key === V.spyKey && !force) return;
    V.spyKey = key;
    const idx = blks.indexOf(cur),
      pct = Math.round(((idx + 1) / blks.length) * 100),
      s = V.docNodes[key] || {};
    $$('#studio .doc-toc a[data-sec]').forEach((a) => {
      a.classList.toggle('cur', a.dataset.sec === key);
      if (a.dataset.sec === key) a.setAttribute('aria-current', 'location');
      else a.removeAttribute('aria-current');
    });
    const path = [];
    for (
      let li = $(`#studio .doc-toc li[data-key="${CSS.escape(key)}"]`);
      li;
      li = li.parentElement.closest('li[data-key]')
    )
      path.push(li.dataset.key);
    $$('#studio .doc-toc li.has').forEach((l) => {
      const open = (V.tocPinned.has(l.dataset.key) || path.includes(l.dataset.key)) && !V.tocShut.has(l.dataset.key);
      l.classList.toggle('open', open);
      l.querySelector(':scope > .x').setAttribute('aria-expanded', String(open));
    });
    const sc = $('#studio .doc-toc'),
      a = $('#studio .doc-toc a.cur');
    if (sc && a && (force || path.length)) {
      const sr = sc.getBoundingClientRect(),
        r = a.getBoundingClientRect();
      if (r.top < sr.top + 8 || r.bottom > sr.bottom - 8) sc.scrollTop += r.top - sr.top - sc.clientHeight / 2;
    }
    const name = `${s.no ? s.no + ' ' : ''}${s.t || ''}`;
    const now = $('#studio .doc-bar .now');
    if (now) now.textContent = name;
    const pos = $('#studio .doc-th .pos');
    if (pos) pos.textContent = `${idx + 1} / ${blks.length} · ${pct}%`;
    const prog = $('#studio .doc-prog i');
    if (prog) prog.style.width = pct + '%';
  }
  // 窄屏（右边没有目录栏）和「全部节标题」：底片里一屏列全，点了滚过去
  function openTocSheet(el) {
    if (V.report) {
      const items = V.reportSecs
        .map((s) => `<li><button data-doc-go="${s.key}"><span class="no">${esc(s.no)}</span>${esc(s.t)}</button></li>`)
        .join('');
      H.openSheet(
        `<div class="k">报告目录</div><ol class="doc-jump">${items}</ol>`,
        { kind: 'card', id: 'toc', label: '报告目录' },
        H.originFrom(el, '回到报告')
      );
      return;
    }
    const tx = TEXT[V.docId];
    if (!tx) return;
    const rows = tx.sections
      .map((s, i) =>
        isPart(s)
          ? `<li class="lv1 pt"><span class="display">${esc(s.t)}</span></li>`
          : `<li class="lv${s.lv}"><button data-doc-go="${esc(docKey(s, i))}">${s.no ? `<span class="no">${esc(s.no)}</span>` : ''}${esc(s.t)}</button></li>`
      )
      .join('');
    H.openSheet(
      `<div class="k"><span>目录</span><span class="en">sections</span><span>${tx.sections.length} 节</span></div><ol class="doc-jump">${rows}</ol>`,
      { kind: 'card', id: 'toc', label: '成稿目录' },
      el ? H.originFrom(el, '回到成稿') : null
    );
  }
  // 成稿里的引用 [n] → 底片：这一条的标题、地址、备注，资料库里有没有它，正文里哪几节引了它
  function openDocCite(n, el) {
    const d = DOCS.find((x) => x.id === V.docId),
      tx = d && TEXT[d.id],
      r = tx && tx.refs && tx.refs.find((x) => x.n === n);
    if (!r) {
      toast(tx && tx.refs ? '这篇成稿的引用表里没有这个编号。' : '这篇成稿的引用表还没读到。');
      return;
    }
    const it = r.item ? D.items[r.item] : null,
      where = V.citeMap[n] || [];
    const status = it
      ? it.content_status === 'fulltext'
        ? '资料库里有全文'
        : it.content_status === 'snippet'
          ? '资料库里只有摘要'
          : '资料库里有这条'
      : '';
    H.openSheet(
      `<div class="k"><span>引用</span><span class="en">reference</span><span class="cite">${n}</span><span>${esc(short(d.title, 20))}</span></div>
      <h2><a href="${esc(r.u)}" target="_blank" rel="noopener">${esc(r.t)} ↗</a></h2>
      <div class="sub">${status ? `<span class="depth ${it.content_status === 'fulltext' ? 'full' : ''}">${status}</span><a href="#/lib/item/${esc(r.item)}" data-doc-lib="1">看这条资料 →</a>` : '<span>引用表里的来源，资料库里没有它</span>'}</div>
      ${r.note ? `<p class="doc-cite-note">${esc(r.note)}</p>` : ''}
      ${
        where.length
          ? `<h4>正文里引用它的节 · ${where.length}</h4><div class="doc-where mono">${where
              .slice(0, 10)
              .map((w) => `<button data-doc-go="${esc(w.key)}">${esc(w.s.no || w.s.t)}</button>`)
              .join('')}${where.length > 10 ? `<span>还有 ${where.length - 10} 处</span>` : ''}</div>`
          : ''
      }`,
      { kind: 'source', id: r.item || `ref-${n}`, n, label: `[${n}] ${short(r.t, 30)}` },
      el ? H.originFrom(el, '回到成稿') : null
    );
  }

  // ── 报告 ──────────────────────────────────
  // 报告正文：标题、段落、列表、表格、代码块、分隔线。引用 [n] 变成能点的等宽数字。
  function inline(s) {
    return esc(s)
      .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\[([^\]\[]+)\]\((#\/[^\s)]+)\)/g, '<a href="$2">$1</a>')
      .replace(/\[([^\]\[]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
      .replace(/\[(\d{1,3})\]/g, '<button class="cite" data-rc="$1" aria-label="来源 $1">$1</button>');
  }
  function mdRender(src) {
    const out = [];
    let i = 0,
      para = [],
      list = null,
      code = null,
      table = null;
    const lines = src.split('\n');
    const flushP = () => {
      if (para.length) {
        out.push(`<p>${inline(para.join(' '))}</p>`);
        para = [];
      }
    };
    const flushL = () => {
      if (list) {
        out.push(
          `<${list.tag}${list.start > 1 ? ` start="${list.start}"` : ''}>${list.items.map((x) => `<li>${inline(x)}</li>`).join('')}</${list.tag}>`
        );
        list = null;
      }
    };
    const flushT = () => {
      if (table) {
        out.push(
          `<table><thead><tr>${table.head.map((c) => `<th>${inline(c)}</th>`).join('')}</tr></thead><tbody>${table.rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`
        );
        table = null;
      }
    };
    for (const raw of lines) {
      const t = raw.trim();
      if (t.startsWith('```')) {
        if (code) {
          out.push(`<pre class="mono">${esc(code.join('\n'))}</pre>`);
          code = null;
        } else {
          flushP();
          flushL();
          flushT();
          code = [];
        }
        continue;
      }
      if (code) {
        code.push(raw);
        continue;
      }
      if (!t) {
        flushP();
        flushL();
        continue;
      }
      if (/^(-{3,}|\*{3,})$/.test(t)) {
        flushP();
        flushL();
        flushT();
        out.push('<hr>');
        continue;
      }
      let m;
      if ((m = t.match(/^(#{1,4})\s+(.*)$/))) {
        flushP();
        flushL();
        flushT();
        const lv = Math.max(2, Math.min(4, m[1].length));
        out.push(`<h${lv} class="md-h">${inline(m[2])}</h${lv}>`);
        continue;
      }
      if (t.startsWith('|')) {
        flushP();
        flushL();
        const cells = t
          .split('|')
          .slice(1, -1)
          .map((c) => c.trim());
        if (!table) table = { head: cells, rows: [] };
        else if (!cells.every((c) => /^:?-+:?$/.test(c))) table.rows.push(cells);
        continue;
      }
      if ((m = raw.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/))) {
        flushP();
        flushT();
        const ol = /^\s*\d+\./.test(raw);
        if (!list || list.tag !== (ol ? 'ol' : 'ul')) {
          flushL();
          list = { tag: ol ? 'ol' : 'ul', items: [], start: ol ? +raw.trim().match(/^\d+/)[0] : 1 };
        }
        list.items.push(m[1]);
        continue;
      }
      para.push(t);
    }
    flushP();
    flushL();
    flushT();
    if (code) out.push(`<pre class="mono">${esc(code.join('\n'))}</pre>`);
    return out.join('');
  }
  // 报告里的引用 [n] 对这份报告自己的来源表里的第 n 条（原来错对着首页那一期的来源表）
  const srcOf = (r, n) => (r && Array.isArray(r.sources) ? r.sources : []).find((x) => x.n === n) || null;
  const depthOf = (s) => (s.read_depth === 'fulltext' ? '读了全文' : s.read_depth === 'snippet' ? '只读到摘要' : '');
  // 这一条来源的知识点在树上有几条被标过时：读过的卡里数
  const staleOf = (s) => {
    if (!s || !s.item_id) return 0;
    return Object.values(D.cards)
      .flatMap((c) => (c.facets || []).flatMap((f) => f.points))
      .filter((p) => p.item && p.item.id === s.item_id && p.stale).length;
  };
  function reportArticle(r) {
    const node = document.createElement('div');
    node.innerHTML = mdRender((r.md || '').replace(/^# .*\n/, ''));
    const sections = $$('.md-h', node).map((el, i) => {
      const parts = el.textContent.trim().match(/^(\d+(?:\.\d+)*)(?:[.、])?\s+(.+)$/);
      el.dataset.sec = 's' + i;
      return { t: parts ? parts[2] : el.textContent.trim(), no: parts ? parts[1] : '', key: el.dataset.sec, lv: 1 };
    });
    return { body: node.innerHTML, sections };
  }
  const outlines = new WeakMap();
  function reportIndex(r) {
    if (!r.md) return [];
    const cached = outlines.get(r);
    if (cached?.md === r.md) return cached.sections;
    const { sections } = reportArticle(r);
    outlines.set(r, { md: r.md, sections });
    return sections;
  }
  function renderReport(id, sec, update) {
    const r = REPORTS.find((x) => x.id === id);
    if (!r) {
      renderReports(true);
      return;
    }
    const host = $('#studio'),
      current = V.report === id && host.querySelector('.report-body');
    if (current && !update) {
      scrollToSec(sec || '', true);
      return;
    }
    const keep = current ? host.scrollTop : 0;
    V.report = id;
    V.spyKey = null;
    if (r.md == null) {
      // 全文按需读（启动时读过一份的就在手上）
      $('#studio').innerHTML =
        `<div class="lib-inner read"><div class="body in">${viewsRow('reports')}<a class="back" href="#/studio/reports">← 回到报告</a><div class="k mono"><span>报告</span><span>${DEPTH[r.depth] || r.depth}</span><span>${fmtDate(r.started_at)} 开始，${fmtDate(r.finished_at)} 完成</span><span>${nf(r.report_chars)} 字</span></div><h1 class="lib-h item-h">${esc(r.question)}</h1>${LOADING}</div><aside class="margin"></aside></div>`;
      $('#studio').scrollTop = 0;
      LZ.loadReport(id).then(
        () => {
          if (V.report === id && !host.hidden) renderReport(id, location.hash.split('/')[3]);
        },
        (err) => {
          if (V.report !== id || host.hidden) return;
          $('#studio .body').innerHTML += errLine(err);
          H.wireRetry($('#studio'), () => renderReport(id));
        }
      );
      return;
    }
    const { body, sections: secs } = reportArticle(r);
    V.reportSecs = secs;
    V.docNodes = Object.fromEntries(secs.map((s) => [s.key, s]));
    const nums = [...new Set((r.md.match(/\[(\d{1,3})\]/g) || []).map((x) => +x.slice(1, -1)))];
    const stale = nums.reduce((a, n) => a + staleOf(srcOf(r, n)), 0);
    const toc = secs
      .map(
        (s) =>
          `<li class="lv1" data-key="${s.key}"><a href="#/studio/report/${encodeURIComponent(id)}/${s.key}" data-sec="${s.key}">${s.no ? `<span class="no">${esc(s.no)}</span>` : ''}<span class="tt">${esc(s.t)}</span></a></li>`
      )
      .join('');
    const save = () =>
      r.topic === null ? `<details class="save-report"><summary>存为课题</summary>${saveForm(r)}</details>` : '';
    $('#studio').innerHTML = `<div class="lib-inner read"><div class="body in">${viewsRow('reports')}
      <a class="back" href="${repBack().hash}">← ${repBack().label}</a>
      <div class="k mono"><span>报告</span><span>${DEPTH[r.depth] || r.depth}</span><span>${fmtDate(r.started_at)} 开始，${fmtDate(r.finished_at)} 完成</span><span>${nf(r.report_chars)} 字</span><span>引用 ${nums.length} 处，来自 ${srcCount(r)} 条来源</span><span class="owner-box">${owner(r)}</span></div>
      <h1 class="lib-h item-h ${titleOf(r).length > 40 ? 's2' : ''}">${esc(titleOf(r))}</h1>
      <p class="why">问的是：${esc(r.question)}</p>
      ${stale ? `<p class="stale mono">有 ${stale} 处依据已过时，每一处能点过去。</p>` : ''}
      <div class="verbs"><button class="v1" data-plan="${esc(id)}">做成演示 →</button></div>
      <div class="save-placeholder">${save()}</div>
      ${toc ? '<div class="doc-bar"><span class="now mono"></span><button class="btn ghost" data-toc-open="1">目录</button></div>' : ''}
      <div class="rtext report-body">${body}</div>
      <h3 class="lib-sec"><span>引用</span><span class="en">cited · ${nums.length}</span></h3>
      <ol class="cites">${nums
        .map((n) => {
          const s = srcOf(r, n) || {};
          return `<li class="rv"><button class="cite" data-rc="${n}" aria-label="来源 ${n}">${n}</button><a href="${esc(s.url || '#')}" target="_blank" rel="noopener">${esc(short(s.title || '', 60))}</a><span class="mono">${esc(s.source_name || '')}${s.read_depth ? ` · ${depthOf(s)}` : ''}</span></li>`;
        })
        .join('')}</ol>
    </div>${toc ? `<aside class="margin doc-margin"><div class="th doc-th"><span>目录</span><span class="pos mono"></span></div><div class="doc-prog"><i></i></div><nav class="doc-toc" aria-label="报告目录"><ol>${toc}</ol></nav></aside>` : ''}</div>`;
    host.scrollTop = keep;
    if (!current && sec) scrollToSec(sec, false);
    else docSpy(true);
    reveal();
    // 归属异步到达时只补充署名与操作，正文和目录保持原位。
    if (r.topic === undefined && !V.ownersDone)
      owners().then(() => {
        if (V.report !== id || host.hidden || !host.querySelector('.owner-box')) return;
        const article = host.querySelector('.report-body'),
          offset = article.getBoundingClientRect().top;
        host.querySelector('.owner-box').innerHTML = owner(r);
        host.querySelector('.save-placeholder').innerHTML = save();
        if (offset < 70) host.scrollTop += article.getBoundingClientRect().top - offset;
      });
  }
  // 存为课题：报告成为这个课题的第一份证据。接口建课题的同时就开始从这份报告写第一版研究现状（要调模型；演示模式不写）。问题先填报告问的
  const saveForm = (
    r
  ) => `<form class="fnew" data-save-topic="${r.id}"><div class="fh2 mono">[ 存为课题 · 这份报告成为它的第一份证据。研究现状会从它写第一版，要调模型 ]</div>
    <label>问题<input name="q" type="text" value="${esc(r.question)}" required autocomplete="off"></label>
    <label>为什么<textarea name="why" rows="2" placeholder="一句话：为什么值得长期跟"></textarea></label>
    <div class="acts"><button class="btn acc" type="submit"${V.saving ? ' disabled' : ''}>${V.saving ? '正在存…' : '存为课题 →'}</button></div></form>`;
  // 建好课题：读回课题找到接口排的那次研究现状，任务面板跟着它；人去课题页，带一行去向
  async function saveTopic(f) {
    const id = f.dataset.saveTopic,
      r = REPORTS.find((x) => x.id === id);
    if (!r || V.saving) return;
    const q = (f.q.value || '').trim(),
      why = (f.why.value || '').trim();
    if (!q) {
      toast('先写课题要跟的问题。');
      return;
    }
    V.saving = true;
    const b = f.querySelector('[type=submit]');
    if (b) {
      b.disabled = true;
      b.textContent = '正在存…';
    }
    try {
      const res = await API.send('POST', '/research-topics', { question: q, why, run_id: id });
      const t = res && res.topic;
      if (!t || !t.id) throw new Error('接口没有给课题的编号');
      r.topic = t.id;
      if (OWNERS) OWNERS[id] = t.id;
      if (H.topics && H.topics.remember) H.topics.remember(t);
      const d = await API.get('/research-topics/' + t.id).catch(() => null);
      const run =
        d && (d.runs || []).find((x) => x.type === 'synthesis' && (x.status === 'queued' || x.status === 'running'));
      V.saving = false;
      H.paths.done(
        `存为课题了「${short(t.question, 16)}」。${run ? '研究现状正从这份报告写第一版。' : ''}`,
        '#/topics/' + t.id,
        '去课题页 →'
      );
      location.hash = '#/topics/' + t.id;
      // 面板等地址换了再开：common.js 在地址一变时把开着的面板收起
      if (run && H.common && H.common.followRun) setTimeout(() => H.common.followRun(run.id), 150);
    } catch (e) {
      V.saving = false;
      toast(`没存成：${e && e.message ? e.message : e}`);
      if (b) {
        b.disabled = false;
        b.textContent = '存为课题 →';
      }
    }
  }
  // 报告里的引用 → 底片：来源、读了多深、它进了哪些卡。来源对这份报告自己的表；条目的详情按需读
  function openCite(n, el) {
    const r = REPORTS.find((x) => x.id === (V.report || decodeURIComponent(location.hash.split('/')[3] || ''))),
      s = srcOf(r, n);
    if (!s) {
      toast('来源表里没有这个编号。');
      return;
    }
    const head = `<div class="k"><span>来源</span><span class="en">evidence</span><span class="cite">${n}</span><span>${esc(s.source_name)}</span>${s.published_at ? `<span>${fmtDate(s.published_at)}</span>` : ''}</div>
      <h2><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)} ↗</a></h2>
      <div class="sub"><span class="depth ${s.read_depth === 'fulltext' ? 'full' : ''}">${s.read_depth ? depthOf(s) : '报告只引用了它'}</span><a href="${esc(s.url)}" target="_blank" rel="noopener">在原文里看 ↗</a></div>`;
    const step = { kind: 'source', id: s.item_id || `ref-${n}`, n, label: `[${n}] ${s.source_name}` },
      origin = el ? H.originFrom(el, '回到报告') : null;
    const paint = (html) => {
      if ($('#sheet').hidden) H.openSheet(html, step, origin);
      else H.rerenderSheet(html);
    };
    const it = s.item_id ? D.items[s.item_id] : null;
    paint(head + (it ? citeBody(it) : LOADING));
    if (it || !s.item_id) {
      if (!it)
        paint(
          head +
            '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">来源表里只有它的地址，资料库里没有这一条。</p>'
        );
      return;
    }
    LZ.loadItem(s.item_id).then(
      (d) => {
        if (H.curStep() === step && !$('#sheet').hidden) paint(head + citeBody(d));
      },
      (err) => {
        if (H.curStep() === step && !$('#sheet').hidden) paint(head + errLine(err, false));
      }
    );
  }
  // 这一条来源进了树的哪里：它给每张卡的知识点（条目详情里带着）
  function citeBody(it) {
    const groups = ((it.knowledge && it.knowledge.cards) || []).filter((c) => (c.points || []).length);
    return `${
      groups.length
        ? `<h4>它进了知识树的这些地方</h4>${groups
            .slice(0, 5)
            .map(
              (c) =>
                `<div class="pt"><div class="tx"><span class="display" style="font-size:16px">${esc(c.name)}</span> <span class="mono" style="font-size:11.5px;color:var(--ink-3)">${esc(c.path.join(' › '))}</span><br>${esc(c.points[0].text)}</div><div class="m">${H.stateChip(c.points[0].stale ? 'stale' : 'single', c.points[0].state_label || '单一来源')}${c.points[0].stale ? H.stateChip('stale') : ''}<a href="#/lib/card/${c.id}">看这张卡 →</a></div></div>`
            )
            .join(
              ''
            )}${groups.length > 5 ? `<div class="more mono" style="font-size:12px">还有 ${groups.length - 5} 张卡，在资料库里看</div>` : ''}`
        : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">它的知识点还没有从这一条进树。</p>'
    }
      ${it.analysis && it.analysis.summary ? `<h4>读后的一句话</h4><p>${esc(it.analysis.summary)}</p>` : ''}
      <div class="acts"><a class="btn ghost" href="#/lib/item/${esc(it.id)}" data-doc-lib="1" data-doc-item="1">在资料库里看 →</a></div>`;
  }
  // ── 演示 ──────────────────────────────────
  // 库里真实的几套演示（/slides/decks）。选一套在舞台上看它的页，页按需读（/slides/decks/{id}），图是它的 png。下载是接口给的文件，一条链接，不用 fetch
  // 舞台上一页：标题、要点、图（接口的 png）；图表、表格、流程只写它是什么页
  function stagePage(d, pg, i, n) {
    const sp = pg.spec || {},
      fig = sp.figure || null,
      pts = sp.points || [];
    const kind = sp.label || pg.label || '';
    const img =
      fig && fig.file
        ? `<img class="stage-fig" src="/api/slides/decks/${esc(d.id)}/assets/${esc(fig.file)}" alt="${esc(fig.caption || '')}" loading="lazy">`
        : '';
    const waiting =
      pg.status === 'queued' || pg.status === 'running'
        ? `<div class="stage-r mono">正在生成${pg.status === 'queued' ? '，排队中' : ''}…</div>`
        : '';
    if (waiting)
      return `<div class="pgno mono">${i + 1} <span>/ ${n}</span></div><div class="stage-q display">${esc(pg.q)}</div>${waiting}`; // 还没出来的一页：写正在生成，舞台几秒后再读
    return `<div class="pgno mono">${i + 1} <span>/ ${n}</span></div><div class="stage-q display">${esc(sp.title || pg.q)}</div>${img}${pg.status === 'failed' ? `<div class="stage-r mono">没生成成${pg.err ? '：' + esc(short(pg.err, 80)) : ''}。</div>` : ''}<div class="stage-r">${[kind, esc(sp.takeaway || '')].filter(Boolean).join(' · ')}${pts.length ? '<br>' + pts.map((x) => esc(x)).join('<br>') : ''}${sp.table ? '<br>表格页：一张表' : ''}${sp.chart ? '<br>图表页：一张图' : ''}${sp.flow ? '<br>流程页：一条流程' : ''}</div>`;
  }
  function renderDecks(page) {
    const real = D.decks.slice().sort((a, b) => b.created_at.localeCompare(a.created_at));
    const there = () => /^#\/studio\/decks?/.test(location.hash || ''); // 读回来的时候人还停在这一页才画
    const d = deckById(V.deck) || real[0] || null;
    if (d) V.deck = d.id; // 地址没指定就看库里最新的那套
    if (!d) {
      // 还没有演示：去报告页点「做成演示」
      $('#studio').innerHTML =
        `<div class="lib-inner wide">${head('decks')}<div class="lib-meta mono in d2">演示从一份报告做：一节一页，每页一个问题和一句要求</div><h3 class="lib-sec"><span>演示</span><span class="en">decks</span></h3><p class="lead">还没有演示。在一份写好的报告页上点「做成演示 →」，勾出要的页，一套就排上了。</p><div class="acts">${D.reports.length ? `<a class="btn" href="#/studio/reports">去报告里挑一份 →</a>` : ''}</div></div>`;
      $('#studio').scrollTop = 0;
      page ? arrive({ rows: '.acts', step: 80, from: 400, cap: 1 }) : arrive(null);
      return;
    }
    const ratio = d.ratio || '16:9',
      ar = `--ar:${ratio === '4:3' ? '4 / 3' : '16 / 9'};--arn:${ratio === '4:3' ? '1.3333' : '1.7778'}`;
    let pages = D.deck_details[d.id] ? D.deck_details[d.id].pages : null;
    const pick = `<div class="lib-tools in d2"><label class="sel2 mono">看哪个<select id="deck-pick">${real.map((x) => `<option value="${x.id}" ${x.id === d.id ? 'selected' : ''}>${esc(short(x.title, 28))} · ${x.count} 页</option>`).join('')}</select></label></div>`;
    const meta = `演示 ${real.length} 个 · ${esc(d.template_name)} · ${ratio} · ${pages ? pages.length : d.count} 页`;
    const list = `<h3 class="lib-sec"><span>全部演示</span><span class="en">decks · ${real.length}</span></h3><ol class="tlist">${real.map((x) => `<li class="trow rv"><a class="tq display" href="#/studio/deck/${x.id}">${esc(x.title)}</a><div class="tm mono"><span>${esc(x.template_name)}</span><span>${x.ratio}</span><span>${x.count} 页</span><span>${d10(x.created_at)}</span></div></li>`).join('')}</ol>`;
    if (pages === null) {
      // 页面按需读：先画一页，舞台里写一行；读到了人还在才画页面
      $('#studio').innerHTML =
        `<div class="lib-inner wide">${head('decks')}<div class="lib-meta mono in d2">${meta}</div>${pick}
        <div class="stage in d2" style="${ar}">${LOADING}</div>${list}</div>`;
      $('#studio').scrollTop = 0;
      LZ.loadDeck(d.id).then(
        () => {
          if (there()) renderDecks(false);
        },
        (err) => {
          if (!there()) return;
          $('.stage').innerHTML = errLine(err);
          H.wireRetry($('.stage'), () => renderDecks(false));
        }
      );
      return;
    }
    if (V.page >= pages.length) V.page = Math.max(0, pages.length - 1);
    const pg = pages[V.page];
    const dl = `<a class="btn" href="/api/slides/decks/${esc(d.id)}/download" download>下载 .pptx</a>`; // 接口回文件（Content-Disposition: attachment），浏览器自己下
    $('#studio').innerHTML = `<div class="lib-inner wide">
      ${head('decks')}
      <div class="lib-meta mono in d2">${meta}</div>
      ${pick}
      <div class="stage in d2" style="${ar}">
        ${pg ? stagePage(d, pg, V.page, pages.length) : `<div class="pgno mono">1–${d.count}</div><div class="stage-q display">${esc(d.title)}</div><div class="stage-r">这套演示还没有页面。</div>`}
        <div class="stage-foot mono"><span>${esc(d.title)}</span><span>${d10(d.created_at)}</span></div></div>
      ${
        pg
          ? `<div class="pstrip" id="pstrip">${pages.map((x, i) => `<button class="mono ${i === V.page ? 'cur' : ''}" data-page="${i}" title="${esc(x.q)}"><b>${i + 1}</b>${esc(short(x.q, 16))}</button>`).join('')}</div>
      <div class="acts">${pg.status === 'failed' && pg.run_id ? `<button class="btn" data-redo="${esc(pg.run_id)}">重做这一页 →</button>` : ''}<button class="btn ghost" data-page="${V.page - 1}" ${V.page ? '' : 'disabled'}>← 上一页</button><button class="btn ghost" data-page="${V.page + 1}" ${V.page < pages.length - 1 ? '' : 'disabled'}>下一页 →</button><span class="hint mono">← → 也能翻</span>${dl}</div>`
          : `<div class="acts">${dl}</div>`
      }
      ${list}</div>`;
    const cur = $('.pstrip .cur');
    if (cur) cur.scrollIntoView({ block: 'nearest', inline: 'center' });
    $('#studio').scrollTop = 0;
    page ? arrive({ rows: '.tlist > li', step: 120, from: 380, cap: 4, fade: true }) : (arrive(null), reveal());
    const sel = $('#deck-pick');
    if (sel)
      sel.addEventListener('change', () => {
        location.hash = '#/studio/deck/' + sel.value;
      });
    // 生成中的一页：几秒后重读这套演示，人还在这一页就重画。都出来了就不读
    clearTimeout(V.deckPoll);
    if (pages.some((x) => x.status === 'queued' || x.status === 'running'))
      V.deckPoll = setTimeout(() => {
        refreshStage();
      }, 4000);
  }
  // 有页还在生成：先重读这套演示再画，出来的一页马上换上（任务面板跟着的那一次结束、重试排上以后都走这里）；人不在这一页就只读不画
  function refreshStage(force) {
    const d = deckById(V.deck) || D.decks.slice().sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
    if (!d) {
      renderDecks(false);
      return;
    }
    const det = D.deck_details[d.id],
      open = !!force || (det && det.pages.some((x) => x.status === 'queued' || x.status === 'running')); // force：一次重做刚排上，缓存的页还是失败的，要重读
    const paint = () => {
      if (/^#\/studio\/decks?/.test(location.hash || '')) renderDecks(false);
    };
    if (open) LZ.reloadDeck(d.id).then(paint, paint);
    else paint();
  }

  // ── 做成演示：页面计划 → 勾页、选模板 → 整套生成 ──────
  // 页面计划从报告的节切出来（GET /slides/decks/plan/{id}，不调模型）：每页一个问题和一句要求。模板用库里已有的一套，或者上传一个。
  // 生成走 POST /slides/decks/from-report：每页一个任务，一起排上；舞台跟着看，每页是一次模型调用
  let plan = null;
  const C6 = () => window.HUB_COMMON || { runs: [] };
  const planHere = () => !!plan && !$('#sheet').hidden && !!$('#sheet-body [data-confirm="plan"]');
  const paintPlan = () => {
    if (planHere()) H.rerenderSheet(planHTML());
  };
  function openPlan(el) {
    const id = el.dataset.plan;
    plan = { id, on: [], tpl: '', file: null, busy: false, err: '', loading: true, data: null };
    H.openSheet(
      planHTML(),
      { kind: 'card', id: `plan:${id}`, label: '做成演示' },
      el ? H.originFrom(el, '回到报告') : null
    );
    API.get(`/slides/decks/plan/${id}`).then(
      (p) => {
        if (!plan || plan.id !== id) return;
        plan.data = p;
        plan.on = p.pages.map(() => true);
        plan.tpl = (p.templates[0] || {}).deck_id || '';
        plan.loading = false;
        paintPlan();
      },
      (e) => {
        if (!plan) return;
        plan.loading = false;
        plan.err = `页面计划没读出来：${e && e.message ? e.message : e}`;
        paintPlan();
      }
    );
  }
  function planHTML() {
    const p = plan;
    if (!p) return '';
    const k = `<div class="k"><span>做成演示</span><span class="en">report to deck</span><span>一节一页</span></div>`;
    if (p.loading) return `<div data-confirm="plan">${k}${LOADING}</div>`;
    if (p.err)
      return `<div data-confirm="plan">${k}<p class="boot mono err c-err">${esc(p.err)}。</p><div class="acts"><button class="btn ghost" type="button" data-back="1">先不做</button></div></div>`;
    const pages = p.data.pages,
      on = p.on.filter(Boolean).length,
      tpls = p.data.templates || [],
      ready = on && (p.file || p.tpl) && !p.busy;
    const per =
      H.paths && H.paths.costOf
        ? H.paths.costOf(
            (C6().runs || [])
              .filter((x) => x.type === 'slide')
              .map((x) => ({
                status: x.status,
                tt: x.tt || 0,
                started: x.started_at || x.started,
                finished: x.finished_at || x.finished,
              })),
            '一页演示'
          )
        : '';
    return `<div data-confirm="plan">${k}
      <h2>页面计划 · ${pages.length} 页</h2>
      <p class="mono" style="font-size:12.5px;color:var(--ink-3)">从报告的节切出来：每页一个问题，一句要求。勾掉不要的，选模板，生成。${esc(short(p.data.title, 30))}</p>
      <ol class="plan">${pages.map((pg, i) => `<li class="${p.on[i] ? 'on' : ''}"><button type="button" data-pg="${i}" aria-pressed="${p.on[i]}"><span class="n mono">${i + 1}</span><span class="pq">${esc(pg.question)}</span><span class="pr">${esc(short(String(pg.instruction || '').replace(/^按报告《[^》]*》这一节[^：]*：/, ''), 90))}</span></button></li>`).join('')}</ol>
      <h4>模板</h4><div class="facets mono">${tpls.map((t) => `<button type="button" data-tpl="${esc(t.deck_id)}" class="${!p.file && p.tpl === t.deck_id ? 'cur' : ''}">${esc(t.name.replace(/\.pptx$/, ''))}<i>${esc(t.ratio)}</i></button>`).join('') || '<span style="font-size:12.5px;color:var(--ink-3)">库里还没有模板，下面上传一个</span>'}</div>
      <div class="import-file mono"><label>或者上传一个新模板 <input type="file" id="plan-file" accept=".pptx"></label><span>${p.file ? esc(p.file.name) + '（点它换掉）' : '没有选文件'}</span></div>
      <p>${per} 生成 ${on} 页就是 ${on} 次模型调用，每次几分钟，两个同时跑。</p>${p.err ? `<p class="boot mono err c-err">没排上：${esc(p.err)}。</p>` : ''}
      <div class="acts"><button class="btn acc" type="button" data-gen-deck="1"${ready ? '' : ' disabled'}>${p.busy ? '正在排…' : `生成 ${on} 页 →`}</button><button class="btn ghost" type="button" data-back="1"${p.busy ? ' disabled' : ''}>先不做</button></div></div>`;
  }
  function generateDeck() {
    const p = plan;
    if (!p || p.busy || p.loading || p.err) return;
    const pages = p.data.pages
      .filter((_x, i) => p.on[i])
      .map((x) => ({ question: x.question, instruction: x.instruction || '' }));
    const fd = new FormData();
    fd.append('report_id', p.id);
    fd.append('pages', JSON.stringify(pages));
    if (p.file) fd.append('file', p.file, p.file.name);
    else fd.append('template_deck_id', p.tpl);
    p.busy = true;
    p.err = '';
    paintPlan();
    fetch('/api/slides/decks/from-report', { method: 'POST', body: fd })
      .then(
        (r) => r.json().then((j) => ({ ok: r.ok, j })),
        (e) => ({ ok: false, j: { detail: String(e && e.message ? e.message : e) } })
      )
      .then(({ ok, j }) => {
        if (!plan || plan !== p) return;
        if (!ok) {
          p.busy = false;
          p.err = (j && (j.detail || (Array.isArray(j.detail) && j.detail[0] && j.detail[0].msg))) || '没排上';
          paintPlan();
          return;
        }
        const deck = j.deck;
        D.decks.unshift({
          id: deck.id,
          title: deck.title,
          template_name: deck.template_name,
          ratio: deck.ratio,
          count: (deck.slides || []).length,
          pages: (deck.slides || []).length,
          done: 0,
          created_at: deck.created_at,
          updated_at: deck.updated_at,
        });
        if (LZ.mapDeck) D.deck_details[deck.id] = LZ.mapDeck(deck); // 页面马上有：第一页是排队中
        if (LZ.mapRun)
          (j.runs || []).forEach((r) => {
            if (!C6().runs.some((x) => x.id === r.id)) C6().runs.push(LZ.mapRun(r));
          }); // 新任务马上进任务的名单，重做、看进度都找得到
        plan = null;
        H.closeSheet(true);
        V.deck = deck.id;
        V.page = 0;
        location.hash = '#/studio/deck/' + deck.id; // 不开任务面板：舞台自己跟着看
        toast(`排上了 ${(j.runs || []).length} 页，在舞台上看它们出来。`);
      });
  }

  // ── 回顾 ──────────────────────────────────
  // 记录里的数字从记录里算，不调模型：范围一换就重算。写好的回顾由模型写（POST /reviews，作为一个任务跑，任务面板跟着）：
  // 确认底片先写读多少记录、最近几次的花费；写好的按时间范围各留最新的一份，同一范围再写就换掉
  const RANGES = [
    ['7', '近 7 天'],
    ['30', '近 30 天'],
    ['90', '近 90 天'],
  ];
  const daysLabel = (k) => (RANGES.find((x) => x[0] === String(k)) || ['', `近 ${k} 天`])[1];
  function factsOf(range) {
    const end = Date.now(),
      days = +range,
      home = (D.issues || []).find((i) => i.id === D.home_issue) || D.issues[0] || { counts: {} };
    const issues = D.issues_all.filter((i) => end - new Date(i.started_at) <= days * 864e5),
      done = issues.filter((i) => i.status === 'completed').length,
      written = issues.filter((i) => i.headline);
    const leads = D.leads.filter((l) => end - new Date(l.created_at) <= days * 864e5).length;
    const reps = REPORTS.filter((r) => end - new Date(r.finished_at) <= days * 864e5).length,
      docs = DOCS.filter((d) => end - new Date(d.imported_at) <= days * 864e5).length;
    const c = D.tree.counts,
      ret = c.retired.signal + c.retired.stale + c.retired.empty;
    return [
      [
        '扫描与简报',
        `扫了 ${issues.length} 次，完成 ${done} 次，写成文章 ${written.length} 期${written.length ? `，最近一期「${written[0].headline}」` : ''}。`,
      ],
      [
        '资料库',
        days === 7
          ? `这一周进了 ${nf(D.counts.items_7d)} 条，库里一共 ${nf(D.counts.items)} 条。`
          : `库里一共 ${nf(D.counts.items)} 条。`,
      ],
      [
        '知识树',
        `${c.branches} 个分支，${c.cards} 张卡，${nf(c.points)} 条知识点，${c.cases} 个案例；已归档 ${ret} 张。最新一期新长 ${home.counts.card_new || 0} 张。`,
      ],
      ['线索', `提出 ${leads} 条。`],
      ['研究与成果', `报告 ${reps} 份，导入成稿 ${docs} 篇，演示 ${D.decks.length} 个。`],
      ['我的', `星标 ${D.counts.starred} 条，打开过 ${D.counts.opened} 条。`],
    ];
  }
  let rvw = null;
  const reviewHere = () => !!rvw && !$('#sheet').hidden && !!$('#sheet-body [data-confirm="review"]');
  const paintReview = () => {
    if (reviewHere()) H.rerenderSheet(reviewHTML());
  };
  const writingReview = () =>
    (C6().runs || []).find((r) => r.type === 'review' && (r.status === 'queued' || r.status === 'running')) || null;
  const latestReview = (days) => (D.reviews || []).find((r) => r.days === +days) || null;
  function openReview(el) {
    const p = (rvw = { days: V.range, busy: false, err: '', loading: true, cost: '' });
    H.openSheet(
      reviewHTML(),
      { kind: 'card', id: `review:${V.range}`, label: '写成一份回顾' },
      el ? H.originFrom(el, '回到回顾') : null
    );
    API.get('/reviews/material', { days: p.days }).then(
      (d) => {
        if (rvw !== p) return;
        p.data = d;
        p.loading = false;
        paintReview();
      },
      (e) => {
        if (rvw !== p) return;
        p.loading = false;
        p.err = `材料没读出来：${e && e.message ? e.message : e}`;
        paintReview();
      }
    );
    if (H.paths && H.paths.costOf)
      API.get('/runs', { type: 'review', limit: 20 }).then(
        (r) => {
          if (rvw !== p) return;
          p.cost = H.paths.costOf(
            (r.runs || []).map((x) => ({
              status: x.status,
              tt: x.total_tokens || 0,
              started: x.started_at,
              finished: x.finished_at,
            })),
            '回顾'
          );
          paintReview();
        },
        () => {}
      );
  }
  function reviewHTML() {
    const p = rvw;
    if (!p) return '';
    const k = `<div class="k"><span>写成一份回顾</span><span class="en">a review</span><span>点了开始才调模型</span></div>`;
    if (p.loading) return `<div data-confirm="review">${k}${LOADING}</div>`;
    const d = p.data,
      lines = d && d.lines ? d.lines.length : 0;
    const cost = p.cost || '';
    return `<div data-confirm="review">${k}
      <h2>${daysLabel(p.days)}的学习回顾</h2>
      <p>模型读这段时间的记录${d ? `：${nf(lines)} 行数字、${nf(d.entries)} 条可引用的记录，共 ${nf(d.chars)} 字` : ''}，写成四段：这段时间发生了什么、你做了什么、树上长出了什么和哪里还空、接下来值得做的三件事。每个判断后面标依据，点得过去。</p>
      <p>${esc(cost)}${cost ? ' ' : ''}一次模型调用，一两分钟，写 1200 到 1800 字。写好的放在回顾页，同一段时间再写就换掉上一份。</p>${p.err ? `<p class="boot mono err c-err">${esc(p.err)}。</p>` : ''}
      <div class="acts"><button class="btn acc" type="button" data-review-go="1"${p.busy || !d ? ' disabled' : ''}>${p.busy ? '正在排…' : '开始写 →'}</button><button class="btn ghost" type="button" data-back="1"${p.busy ? ' disabled' : ''}>先不写</button></div></div>`;
  }
  function startReview() {
    const p = rvw;
    if (!p || p.busy || p.loading || !p.data) return;
    p.busy = true;
    p.err = '';
    paintReview();
    API.send('POST', '/reviews', { days: p.days }).then(
      (r) => {
        if (rvw !== p) return;
        const run = r && r.run;
        if (!run || !run.id) {
          p.busy = false;
          p.err = '接口没有给任务的编号';
          paintReview();
          return;
        }
        if (LZ.mapRun && !C6().runs.some((x) => x.id === run.id)) C6().runs.push(LZ.mapRun(run)); // 任务的面板和重试都找得到
        rvw = null;
        H.closeSheet();
        if (/^#\/studio\/review/.test(location.hash || '')) renderReview(false); // 底片后面先写上正在写
        if (H.common && H.common.followRun) H.common.followRun(run.id);
        toast(`排上了，写好放在回顾页。`);
      },
      (e) => {
        if (rvw !== p) return;
        p.busy = false;
        p.err = `没排上：${e && e.message ? e.message : e}`;
        paintReview();
      }
    );
  }
  // 一次任务结束了（写好了、重试排上）：重读写好的回顾，人还在这一页就重画
  function loadReviews() {
    LZ.reloadReviews().then(
      () => {
        if (/^#\/studio\/review/.test(location.hash || '')) renderReview(false);
      },
      () => {}
    );
  }
  const reviewArticle = (rv) =>
    `<div class="review written"><div class="rh mono"><span>${esc(fmtMD(rv.finished_at))} 写成</span><span>${nf(rv.chars)} 字</span><span>引用 ${rv.cited} 处</span><span>${rv.total_tokens ? nf(rv.total_tokens) + ' token' : ''}${rv.secs ? ' · ' + rv.secs + ' 秒' : ''}</span></div><div class="rtext">${mdRender(rv.md)}</div></div>`;
  function renderReview(page) {
    const sec = (t, en, inner) => `<h3 class="lib-sec"><span>${t}</span><span class="en">${en}</span></h3>${inner}`;
    const today = fmtDate(new Date().toISOString());
    const latest = latestReview(V.range),
      writing = (C6().runs || []).some((r) => r.type === 'review' && (r.status === 'queued' || r.status === 'running'));
    $('#studio').innerHTML = `<div class="lib-inner wide">
      ${head('review')}
      <div class="lib-meta mono in d2">一段时间里学到了什么 · 写好的回顾由模型从记录里写；下面的数字从记录里算，不调模型</div>
      <div class="verbs"><button class="v1" data-review="1">${latest ? '再写一版 →' : '让模型写成一份回顾 →'}</button></div>
      ${sec(`时间范围 · 到 ${today}`, 'range', `<div class="seg mono">${RANGES.map(([k, l]) => `<button data-range="${k}" class="${String(V.range) === k ? 'cur' : ''}">${l}</button>`).join('')}</div>${writing ? '<div class="task mono">回顾正在写，写好放在这里。任务面板里能看到进度。</div>' : ''}`)}
      ${sec(`写好的回顾 · ${daysLabel(V.range)}`, 'written', latest ? reviewArticle(latest) : '<p class="empty">还没有。点上面的按钮，一次模型调用，一两分钟。</p>')}
      ${sec(
        `记录里的数字 · ${daysLabel(V.range)}`,
        'facts',
        `<div class="review"><div class="rh mono"><span>${daysLabel(V.range)}</span><span>到 ${today}</span><span>从记录里算</span></div><ol>${factsOf(
          V.range
        )
          .map(([t, x]) => `<li><b>${esc(t)}</b><span>${x}</span></li>`)
          .join('')}</ol></div>`
      )}
    </div>`;
    $('#studio').scrollTop = 0;
    page ? arrive({ rows: '.review', step: 80, from: 400, cap: 6 }) : (arrive(null), reveal());
  }

  function goSection(key) {
    scrollToSec(key, true);
    const blk = $(`#studio :is(.doc-body,.report-body) [data-sec="${CSS.escape(key)}"]`);
    if (blk && !H.REDUCE && !document.documentElement.classList.contains('no-scrub')) {
      (blk.querySelector('.md-h') || blk).animate?.([{ color: 'var(--accent)' }, { color: 'var(--ink)' }], {
        delay: 190,
        duration: 900,
      });
    }
    const route = V.report ? 'report/' + encodeURIComponent(V.report) : 'doc/' + encodeURIComponent(V.docId);
    history.replaceState(history.state, '', '#/studio/' + route + '/' + encodeURIComponent(key));
  }
  // ── 事件 ──────────────────────────────────
  document.addEventListener('click', (e) => {
    {
      const b = e.target.closest && e.target.closest('[data-import]');
      if (b && H.paths && H.paths.importDoc) {
        e.preventDefault();
        H.paths.importDoc(b);
        return;
      }
    } // 成稿页的「导入成稿」：底片在 paths.js
    const t = e.target;
    let el;
    if ((el = t.closest('.cite[data-rc]'))) {
      e.preventDefault();
      if (el.closest('.doc-body')) openDocCite(+el.dataset.rc, el);
      else openCite(+el.dataset.rc, el);
      return;
    }
    if ((el = t.closest('[data-toc-toggle]'))) {
      e.preventDefault();
      const k = el.dataset.tocToggle;
      if (el.closest('li').classList.contains('open')) {
        V.tocShut.add(k);
        V.tocPinned.delete(k);
      } else {
        V.tocShut.delete(k);
        V.tocPinned.add(k);
      }
      docSpy(true);
      return;
    }
    if ((el = t.closest('.doc-toc a[data-sec]'))) {
      e.preventDefault();
      goSection(el.dataset.sec);
      return;
    } // 跳节不进历史，返回键直接回列表
    if ((el = t.closest('[data-toc-open]'))) {
      e.preventDefault();
      openTocSheet(el);
      return;
    }
    if ((el = t.closest('[data-doc-go]'))) {
      e.preventDefault();
      H.closeSheet();
      goSection(el.dataset.docGo);
      return;
    }
    if ((el = t.closest('[data-doc-lib]'))) {
      e.preventDefault();
      const from = location.hash;
      H.closeSheet();
      location.hash = el.getAttribute('href');
      history.replaceState({ libBack: { hash: from, any: true, label: V.docId ? '回到成稿' : '回到报告' } }, '');
      return;
    }
    if ((el = t.closest('[data-page]'))) {
      e.preventDefault();
      const pages = (D.deck_details[V.deck] || {}).pages || [],
        i = +el.dataset.page;
      if (i < 0 || i >= pages.length) return;
      V.page = i;
      renderDecks(false);
      return;
    }
    if ((el = t.closest('[data-range]'))) {
      e.preventDefault();
      V.range = +el.dataset.range;
      renderReview(false);
      return;
    }
    if ((el = t.closest('[data-plan]'))) {
      e.preventDefault();
      openPlan(el);
      return;
    }
    if ((el = t.closest('[data-redo]'))) {
      e.preventDefault();
      if (H.paths && H.paths.retry) H.paths.retry(el.dataset.redo, el);
      return;
    } // 失败的一页：走重试底片
    if ((el = t.closest('[data-review]'))) {
      e.preventDefault();
      openReview(el);
      return;
    }
    if (rvw && reviewHere() && t.closest('[data-review-go]')) {
      e.preventDefault();
      startReview();
      return;
    }
    if (plan && planHere()) {
      // 做成演示的底片：勾页、选模板、生成
      if ((el = t.closest('[data-pg]'))) {
        e.preventDefault();
        const i = +el.dataset.pg;
        plan.on[i] = !plan.on[i];
        paintPlan();
        return;
      }
      if ((el = t.closest('[data-tpl]'))) {
        e.preventDefault();
        plan.tpl = el.dataset.tpl;
        plan.file = null;
        paintPlan();
        return;
      }
      if ((el = t.closest('[data-gen-deck]'))) {
        e.preventDefault();
        generateDeck();
        return;
      }
    }
  });
  document.addEventListener('change', (e) => {
    if (!plan || !planHere() || e.target.id !== 'plan-file') return;
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    plan.file = f;
    paintPlan();
  });
  document.addEventListener('submit', (e) => {
    const f = e.target;
    if (!f.matches || !f.matches('[data-save-topic]')) return;
    e.preventDefault();
    saveTopic(f);
  });
  window.addEventListener('hashchange', route);
  $('#studio').addEventListener(
    'scroll',
    () => {
      if (!(V.docId || V.report) || !$('#studio :is(.doc-body,.report-body)') || V.spyRaf) return;
      V.spyRaf = requestAnimationFrame(() => {
        V.spyRaf = 0;
        docSpy(false);
      });
    },
    { passive: true }
  );
  const rerender = () => {
    const p = location.hash.slice(2).split('/');
    if (p[1] === 'report' && p[2]) renderReport(decodeURIComponent(p[2]), p[3], true);
    else if (p[1] === 'reports') renderReports(false);
    else route();
  }; // 位置不动的重画，不重放进空间的动效
  // 一次任务结束、新的报告到了（boot.js 的 refreshRuns 先 addReport 再调这里）：人停在成果的哪一页，就把那一页重画。位置不动，不重放进空间的动效；在读一篇报告时不打扰
  function runsChanged() {
    if ($('#studio').hidden) return;
    const sub = location.hash.slice(2).split('/')[1] || 'docs';
    if (sub === 'report' || sub === 'doc') return;
    if (sub === 'reports') renderReports(false);
    else if (sub === 'decks' || sub === 'deck') refreshStage();
    else if (sub === 'review') loadReviews();
    else renderDocs(false);
  }
  H.studio = {
    route,
    leave,
    esc: escKey,
    flip,
    rerender,
    runsChanged,
    docsChanged,
    openPlan,
    refreshStage,
    REPORTS,
    addReport: (r) => {
      if (!REPORTS.some((x) => x.id === r.id)) REPORTS.unshift(r);
    },
    titleOf,
    srcCount,
  };
  route();
})();
