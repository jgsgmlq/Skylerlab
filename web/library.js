// library.js — 资料库：资料、知识树、我的；阅读层：条目、卡片。
// 接在 app.js 之后，用它交出来的 window.HUB。数据从接口来（boot.js）：资料这一页的名单是服务端翻的（筛选、搜索都变成 /items 的参数），
// 只在进入详情页时记为看过。预读复用名单里的摘要，缺失时只取一小段原文。
(function () {
  const H = window.HUB;
  if (!H) return;
  const {
    $,
    $$,
    esc,
    D,
    S,
    toast,
    fmtDate,
    fmtMD,
    short,
    KIND,
    nextList,
    cardHTML,
    stateChip,
    L,
    API,
    LOADING,
    errLine,
  } = H;
  const C = window.HUB_COMMON || { topics: [], runs: [] };
  const REDUCE = () => H.REDUCE || document.documentElement.classList.contains('no-scrub');
  // 去向一行：做完一件事说结果在哪，带链接（paths.js 的 done）。paths.js 不在时退到提示
  const done = (text, href, label) => {
    if (H.paths && typeof H.paths.done === 'function') H.paths.done(text, href, label);
    else toast(text);
  };

  // 库里见过的条目：启动时读的几份名单、翻过的名单页、读过的详情都登记在 D.item_index 里（boot.js 的 L.remember），这里按日期排一份。登记多了重排
  const ITEMS = [];
  function syncItems() {
    const m = new Map(
      Object.values(D.item_index)
        .filter((it) => it && it.id)
        .map((it) => [it.id, it])
    );
    Object.values(D.items).forEach((it) => {
      if (it && it.id) m.set(it.id, Object.assign(m.get(it.id) || {}, it));
    });
    const list = [...m.values()].sort(
      (a, b) => (b.published_at ? new Date(b.published_at) : 0) - (a.published_at ? new Date(a.published_at) : 0)
    );
    ITEMS.length = 0;
    ITEMS.push(...list);
    // 接口说的星标、看过、笔记也进 V（这次打开里写过的以 V 为准：写过以后接口回的也是新的）
    list.forEach((it) => {
      if (it.starred) V.starred.add(it.id);
      if (it.opened_at && !V.opened.has(it.id)) V.opened.set(it.id, it.opened_at);
      if (it.user_note && V.notes[it.id] === undefined) V.notes[it.id] = it.user_note;
    });
    return ITEMS;
  }
  H.syncItems = syncItems;
  const byId = (id) => D.item_index[id] || D.items[id] || null;
  const TREE = [];
  const walk = (n, depth, path) => {
    TREE.push({ n, depth, path });
    (n.children || []).forEach((c) => walk(c, depth + 1, path.concat(n.name)));
  };
  D.tree.roots.forEach((r) => walk(r, 0, []));
  // 这一条上了几张卡：名单上的行带 tree（{cards, points, cases}），详情带 knowledge.cards
  const treeN = (it) =>
    it.tree && it.tree.cards ? it.tree.cards : it.knowledge && it.knowledge.cards ? it.knowledge.cards.length : 0;
  const inTree = (it) => treeN(it) > 0;
  const TREE_MARK = (it) => (inTree(it) ? `<span class="intree">上了树 ${treeN(it)} 张</span>` : '');
  const treeCards = (it) => (it.knowledge && it.knowledge.cards) || [];
  const hashIs = (prefix, id) => location.hash === prefix + encodeURIComponent(id) || location.hash === prefix + id; // 读回来的时候人还停在这一页才画

  const KINDS = [
    ['paper', '论文'],
    ['blog', '博客'],
    ['benchmark', '基准'],
    ['engineering_practice', '工程实践'],
    ['model_release', '模型发布'],
    ['repo', '仓库'],
    ['product', '产品更新'],
    ['opinion', '观点'],
    ['other', '其它'],
  ];
  const SRC_TYPES = [
    ['web', '网页'],
    ['blog', '博客'],
    ['news', '新闻'],
    ['paper', '论文'],
  ];
  const FOCUS = { build: '搭建', eval: '测评', background: '背景' };
  const FLAGS = { snippet_only: '机器当时只读了摘要', unverified_benchmark: '基准数字没有第三方复现' };
  const CONF = { high: '把握高', medium: '把握中等', low: '把握低' };
  const STATUS = { fulltext: '有全文', snippet: '只有摘要', none: '没读到' };
  const WD = ['日', '一', '二', '三', '四', '五', '六'];
  const nf = (n) => n.toLocaleString('zh-CN');
  const now = () => {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };
  const NOF = () => ({
    kind: '',
    src: '',
    focus: '',
    topic: '',
    author: '',
    full: false,
    tree: false,
    star: false,
    opened: false,
  });

  // 星标、看过、笔记从服务端来：读到的名单里带着（syncItems 登记进 V）；这次打开里新写进去的也记在这里，各处就一致了
  const V = {
    f: NOF(),
    q: '',
    filtersOpen: false,
    open: null,
    modePicked: null,
    starKind: 'item',
    starred: new Set(),
    opened: new Map(),
    notes: {},
    trail: [],
    openedSent: new Set(),
    counts: null,
    counting: false,
    mineTotals: null,
  };
  syncItems();
  const TOPICS = (C.topics || []).map((t) => [t.id, t.name]).sort((a, b) => a[1].localeCompare(b[1], 'zh')); // 领域筛选：值是领域的 id，名字显示
  const AUTHORS = (D.authors || []).map((a) => [a.key, a.name]); // 官方作者：值是作者的 key（接口的 publisher），名字显示
  const SELECTS = [
    ['src', '来源类型', SRC_TYPES],
    ['focus', '资料侧重', Object.entries(FOCUS)],
    ['topic', '领域', TOPICS],
    ['author', '官方作者', AUTHORS],
  ];
  const hasFilter = () => Object.values(V.f).some((x) => x) || V.q.trim();

  // ── 路由：#/lib/items · #/lib/tree · #/lib/mine · #/lib/item/<id> · #/lib/card/<id> ──
  function route() {
    const h = location.hash || '',
      host = $('#library');
    if ($('#lib-preview[open]')) closePreview(false);
    if (!host.hidden && $('#lib-items')) {
      clearTimeout(qT);
      LIST.req++;
      const id = /^#\/lib\/item\/([^/]+)/.exec(h);
      if (id) saveList(decodeURIComponent(id[1]));
    }
    if (!/^#\/lib\/(?:items$|item\/)/.test(h)) bookmark = null;
    if (!h.startsWith('#/lib')) {
      if (!host.hidden) leave();
      return;
    }
    if (host.hidden) enter();
    const p = h.slice(2).split('/'),
      sub = p[1] || 'items',
      arg = p[2] ? decodeURIComponent(p[2]) : '';
    if (sub === 'item') renderItem(arg);
    else if (sub === 'card') renderCard(arg);
    else if (sub === 'tree') renderTree(arg, true);
    else if (sub === 'mine') renderMine();
    else renderItems();
    H.navShow(true);
  }
  function hideSheet() {
    if ($('#sheet').hidden) return;
    $('#sheet').hidden = true;
    $('#sheet').classList.remove('open');
    $('#scrim').hidden = true;
    $('#scrim').classList.remove('on');
    S.returnTo = null;
  }
  function enter() {
    if (S.view === 'home' && !document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    S.view = 'lib';
    document.body.dataset.view = 'lib';
    hideSheet();
    $('#stroll').hidden = true;
    $('#topic').hidden = true;
    $('#explore').hidden = true;
    $('#topics').hidden = true;
    $('#studio').hidden = true;
    $('#library').hidden = false;
    document.body.classList.add('locked');
  }
  function leave() {
    hideSheet();
    $('#library').hidden = true;
    S.view = 'home';
    document.body.dataset.view = 'home';
    document.body.classList.remove('locked');
    if ((location.hash || '').startsWith('#/lib')) history.replaceState(null, '', location.pathname + location.search);
    window.scrollTo(0, S.scrollY);
    H.afterLeave();
  }
  // 条目的来处：从探索进来时，历史记录带着回去的地址和说法
  const itemBack = () => {
    const b = history.state && history.state.libBack;
    const ok = b && ((b.any && /^#\/(lib|exp|topics|studio)\//.test(b.hash || '')) || /^#\/exp\//.test(b.hash || ''));
    return ok ? b : { hash: '#/lib/items', label: '回到资料' };
  }; // 从搜索面板来时带着来处
  function escKey() {
    const h = location.hash;
    if ($('#lib-preview[open]')) {
      closePreview();
      return true;
    }
    if (V.filtersOpen && $('#lib-advanced')) {
      setFiltersOpen(false);
      $('#lib-filter-toggle').focus();
      return true;
    }
    if (/^#\/lib\/item\//.test(h)) {
      location.hash = itemBack().hash;
      return true;
    }
    if (/^#\/lib\/card\//.test(h)) {
      const id = decodeURIComponent(h.slice('#/lib/card/'.length));
      const c = D.cards[id] || H.poolCard(id),
        r = TREE.find((x) => x.n.id === id);
      location.hash = '#/lib/tree' + (c || r ? '/' + encodeURIComponent((c ? c.path : r.path).join('›')) : '');
      return true;
    }
    return false;
  }
  function visit(label, via) {
    V.trail.push({ label, via, at: now() });
    if (V.trail.length > 40) V.trail.shift();
  }

  // 资料库的三个视图。视图页上是大的切换（得意黑，当前反白），阅读层顶上是一行小的。
  const VIEWS = [
    ['items', '资料'],
    ['tree', '知识树'],
    ['mine', '我的'],
  ];
  const DOT = D.tree.proposals && D.tree.proposals.length ? '<span class="dot" aria-hidden="true"></span>' : '';
  // 星标一共几个：条目的（接口给的总数）、树上的卡里标了的、读过详情的卡里标了的知识点
  const starCount = () =>
    (D.counts.starred || 0) +
    TREE.filter((x) => x.n.kind === 'card' && x.n.starred).length +
    Object.values(D.cards).flatMap((c) => (c.facets || []).flatMap((f) => f.points.filter((p) => p.starred))).length;
  // 页头。切换词里的数带 data-count，搭一页时由 entrance.js 从 0 数一遍
  const head = (cur, meta) => {
    const n = { items: [D.counts.items, ''], tree: [D.tree.counts.cards, ' 卡'], mine: [starCount(), ' 星'] };
    return `<div class="lib-top in"><h1 class="lib-h">资料库</h1></div><nav class="lib-switch in d1" aria-label="资料库的视图">${VIEWS.map(([k, l]) => `<a href="#/lib/${k}" class="${cur === k ? 'cur' : ''}"${cur === k ? ' aria-current="page"' : ''}>${l}<i data-count="${n[k][0]}" data-unit="${n[k][1]}">${nf(n[k][0])}${n[k][1]}</i>${k === 'tree' ? DOT : ''}</a>`).join('')}</nav><div class="lib-meta mono in d2">${meta}</div>`;
  };
  const viewsRow = (cur) =>
    `<nav class="lib-views mono" aria-label="资料库的视图"><span>资料库</span>${VIEWS.map(([k, l]) => `<a href="#/lib/${k}" class="${cur === k ? 'cur' : ''}"${cur === k ? ' aria-current="page"' : ''}>${l}${k === 'tree' ? DOT : ''}</a>`).join('')}</nav>`;
  const notFound = (cur, msg) => {
    $('#library').innerHTML = `<div class="lib-inner wide">${head(cur, '')}<p class="empty">${msg}</p></div>`;
  };

  // 搭一页（kind 写哪一种名单）：H.enter 放骨架，名单按节拍上来（资料一行 40ms，知识树按层：深一层 4 拍、一支 1 拍，一拍 36ms）。
  // 位置不动的重画（筛选、展开分支、换星标的类）传 null：骨架撤掉，行进视口时浮现
  let io = null;
  function reveal(kind) {
    if (io) io.disconnect();
    const host = $('#library');
    if (kind) {
      H.enter(
        host,
        kind === 'tree'
          ? { rows: '.tree > li', by: 'depth', step: 36, depth: 4, from: 420 }
          : { rows: '#lib-items > li', step: 40, from: 420 }
      );
      return;
    }
    H.enter(host, null);
    const rows = $$('#library .rv');
    if (!rows.length) return;
    if (REDUCE()) {
      rows.forEach((r) => r.classList.add('in'));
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
        { root: $('#library'), rootMargin: '0px 0px 6% 0px' }
      );
    rows.forEach((r) => io.observe(r));
  }

  // ── 资料 ──────────────────────────────────
  // 名单是服务端翻的：类型、来源类型、资料侧重、领域、官方作者、有全文、上了树、星标、看过、搜索词都变成 /items 的参数，改一次重新问第一页。
  // 一页 100 条，按日期排、日一组；末尾「更早的」把下一页接上。条数用接口给的 total
  const PAGE = 100;
  const LIST = { rows: [], total: null, page: 0, req: 0, query: '' };
  let bookmark = null;
  // 只保留当前筛选下的一份结果。返回时用条目和它在视口的位置定位，容许阅读期间行高改变。
  function saveList(id) {
    const index = LIST.rows.findIndex((it) => String(it.id) === id);
    const row = index < 0 ? null : $(`#lib-items [data-index="${index}"]`);
    bookmark = row ? { index, id, top: row.getBoundingClientRect().top } : null;
  }
  function restoreList() {
    const mark = bookmark;
    bookmark = null;
    if (!mark || JSON.stringify(queryParams()) !== LIST.query) return false;
    if (V.f.star && !V.starred.has(LIST.rows[mark.index].id)) {
      LIST.rows.splice(mark.index, 1);
      LIST.total--;
      if (!LIST.rows.length) return false;
    }
    paintList(null, true);
    const index = LIST.rows.findIndex((it) => String(it.id) === mark.id);
    const pos = index === -1 ? Math.min(mark.index, LIST.rows.length - 1) : index;
    const row = $(`#lib-items [data-index="${pos}"]`);
    $('#library').scrollTop += row.getBoundingClientRect().top - mark.top;
    row.querySelector('a').focus({ preventScroll: true });
    row.classList.add('back-here');
    return true;
  }
  function queryParams() {
    const f = V.f,
      p = { sort: 'newest' };
    if (f.kind) p.kind = f.kind;
    if (f.src) p.source_type = f.src;
    if (f.focus) p.focus = f.focus;
    if (f.topic) {
      p.topic_id = f.topic;
      p.with_descendants = 1;
    } // 领域连同它下面的
    if (f.author) {
      p.publisher = f.author;
      p.first_hand = 1;
    } // 官方作者：这个作者自己写的（第一手）
    if (f.full) p.has_content = 1;
    if (f.tree) p.on_tree = 1;
    if (f.star) p.starred = 1;
    if (f.opened) p.opened = 1;
    if (V.q.trim()) p.q = V.q.trim();
    return p;
  }
  // 问一页。人已经换了筛选再回来的那一页不要（req 对不上）
  async function fetchPage(no) {
    const req = ++LIST.req;
    try {
      const result = await API.get('/items', { page: no, page_size: PAGE, ...queryParams() });
      return req === LIST.req ? result : null;
    } catch (error) {
      if (req === LIST.req) throw error;
      return null;
    }
  }
  const eyeIcon =
    '<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M1.5 12Q12 -4 22.5 12Q12 28 1.5 12Z"/><circle cx="12" cy="12" r="3.1"/></svg>';
  function rowsHTML(list, more) {
    const rows = [];
    let i = 0,
      last,
      count = 0,
      header = -1;
    function finishDay(partial) {
      if (header >= 0) rows[header] += (partial ? '' : `<span class="n">${count} 条</span>`) + '</li>';
    }
    for (const it of list) {
      const d = it.published_at ? new Date(it.published_at) : null,
        key = d ? d.toDateString() : '';
      if (key !== last) {
        finishDay(false);
        last = key;
        header = rows.length;
        count = 0;
        rows.push(
          `<li class="day mono">${d ? fmtMD(it.published_at) : '日期不明'}${d ? `<span class="wd">星期${WD[d.getDay()]}</span>` : ''}`
        );
      }
      count++;
      const marks = [
        it.content_status === 'fulltext'
          ? '<span>全文</span>'
          : it.content_status === 'snippet'
            ? '<span>摘要</span>'
            : '',
        TREE_MARK(it),
        V.starred.has(it.id) ? '<span class="star">★</span>' : '',
        V.opened.has(it.id) ? `<span>看过 ${fmtMD(V.opened.get(it.id))}</span>` : '',
      ].join('');
      rows.push(`<li class="row rv" data-index="${i++}"><a href="#/lib/item/${encodeURIComponent(it.id)}" aria-keyshortcuts="Space"><span class="src mono">${esc(it.source_name)}${it.publisher_name && it.publisher_name !== it.source_name ? `<br>${esc(it.publisher_name)}` : ''}</span><span class="ti">${esc(it.title || '无标题')}</span><span class="mks mono">${marks}</span></a>
        <button type="button" class="peek" aria-label="预读 ${esc(it.title)}" aria-haspopup="dialog" aria-controls="lib-preview" title="预读（空格）">${eyeIcon}</button></li>`);
    }
    finishDay(more);
    return rows.join('');
  }
  const listMeta = () => {
    if (LIST.total == null) return '正在读取… · ';
    const shown = LIST.rows.length < LIST.total ? `，已显示 ${nf(LIST.rows.length)} 条` : '';
    if (!hasFilter() && LIST.total === D.counts.items) return shown ? `已显示最新 ${nf(LIST.rows.length)} 条 · ` : '';
    return `${hasFilter() ? '符合条件 ' : '共 '}${nf(LIST.total)} 条${shown} · `;
  };
  function paintList(kind, restore = false) {
    const host = $('#lib-items');
    if (!host) return;
    const more = LIST.rows.length < LIST.total;
    host.innerHTML =
      rowsHTML(LIST.rows, more) +
        (more ? `<li class="day more"><button class="more-btn" data-more="1">更早的 →</button></li>` : '') ||
      '<li class="empty">没有符合条件的资料。<button class="clr" data-clr="1">清掉筛选</button></li>';
    $('#lib-result-count').textContent = listMeta();
    if (restore) {
      if (io) io.disconnect();
      H.enter($('#library'), null);
      $$('.rv', host).forEach((el) => el.classList.add('in'));
    } else reveal(kind || null);
  }
  function loadFirst(kind) {
    clearTimeout(qT);
    const host = $('#lib-items');
    if (!host) return;
    LIST.query = JSON.stringify(queryParams());
    LIST.rows = [];
    LIST.total = null;
    LIST.page = 0;
    $('#lib-result-count').textContent = listMeta();
    host.innerHTML = `<li>${LOADING}</li>`;
    fetchPage(1).then(
      (r) => {
        if (!r || !host.isConnected) return;
        LIST.rows = (r.items || []).map(L.remember).filter(Boolean);
        LIST.total = r.total || 0;
        LIST.page = r.page || 1;
        L.sync();
        paintList(kind);
      },
      (err) => {
        if (!host.isConnected) return;
        $('#lib-result-count').textContent = '读取失败 · ';
        host.innerHTML = `<li>${errLine(err)}</li>`;
        H.wireRetry(host, () => loadFirst(kind));
      }
    );
  }
  // 「更早的」：把下一页接在名单后面。没读出来就在它下面写原因
  function loadMore(btn) {
    btn.disabled = true;
    btn.textContent = '正在读今天的库…';
    const bad = btn.parentNode.querySelector('.boot');
    if (bad) bad.remove();
    fetchPage(LIST.page + 1).then(
      (r) => {
        if (!r) return;
        LIST.rows.push(...(r.items || []).map(L.remember));
        LIST.total = r.total || 0;
        LIST.page = r.page;
        L.sync();
        paintList(null);
      },
      (err) => {
        btn.disabled = false;
        btn.textContent = '更早的 →';
        btn.parentNode.insertAdjacentHTML('beforeend', errLine(err));
        H.wireRetry(btn.parentNode, () => loadMore(btn));
      }
    );
  }
  // 切换词上的数：每个条件在库里各有几条。第一次进这一页时各问一次总数，以后沿用
  function loadCounts() {
    if (V.counts || V.counting) return;
    V.counting = true;
    const jobs = KINDS.map(([k]) =>
      API.get('/items', { kind: k, page_size: 1 }).then(
        (r) => {
          V.counts = V.counts || { kind: {} };
          V.counts.kind[k] = r.total;
        },
        () => {}
      )
    );
    [
      ['full', 'has_content'],
      ['tree', 'on_tree'],
      ['star', 'starred'],
      ['opened', 'opened'],
    ].forEach(([k, param]) =>
      jobs.push(
        API.get('/items', { [param]: 1, page_size: 1 }).then(
          (r) => {
            V.counts = V.counts || { kind: {} };
            V.counts[k] = r.total;
          },
          () => {}
        )
      )
    );
    Promise.all(jobs).then(() => {
      V.counting = false;
      paintChipCounts();
    });
  }
  function paintChipCounts() {
    if (!V.counts) return;
    $$('#library .filters .fc').forEach((el) => {
      const k = el.dataset.fk,
        v = el.dataset.fv,
        n = k === 'kind' ? (V.counts.kind || {})[v] : V.counts[k];
      if (n === undefined || n === null) return;
      const i = el.querySelector('i');
      if (i) i.textContent = nf(n);
      else el.insertAdjacentHTML('beforeend', `<i>${nf(n)}</i>`);
    });
  }
  // 修改条件只重画结果和选中摘要；原来的输入框、选择框和按钮不丢焦点。
  function setFiltersOpen(open) {
    V.filtersOpen = open;
    const toggle = $('#lib-filter-toggle');
    toggle.setAttribute('aria-expanded', String(open));
    toggle.textContent = open ? '收起筛选' : '更多筛选';
    $('#lib-advanced').hidden = !open;
    $('#lib-applied').hidden = open || !$('#lib-applied').childElementCount;
  }
  function paintFilters() {
    const f = V.f;
    $$('#library .filters .fc').forEach((el) => {
      const { fk, fv } = el.dataset;
      const on = fk === 'kind' ? f.kind === fv : f[fk];
      el.classList.toggle('on', on);
      el.setAttribute('aria-pressed', String(on));
    });
    $$('#library .filters select').forEach((el) => {
      el.value = f[el.dataset.fk];
    });
    const applied = [['kind', '类型', KINDS], ...SELECTS].filter(([k]) => f[k]);
    $('#lib-applied').innerHTML = applied
      .map(([k, label, options]) => {
        const match = options.find(([v]) => String(v) === String(f[k]));
        const value = esc(match ? match[1] : f[k]);
        return `<button type="button" data-unset="${k}" aria-label="移除${label}筛选 ${value}"><span>${label}</span> ${value} <span aria-hidden="true">×</span></button>`;
      })
      .join('');
    $('#lib-reset').hidden = !hasFilter();
    setFiltersOpen(V.filtersOpen);
  }
  function renderItems() {
    const chip = (k, label, v) =>
      `<button type="button" class="fc" data-fk="${k}"${v ? ` data-fv="${esc(v)}"` : ''}>${label}<i></i></button>`;
    const sel = ([k, label, opts]) =>
      `<label class="sel">${label}<select data-fk="${k}" aria-label="${label}"><option value="">全部</option>${opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('')}</select></label>`;
    $('#library').innerHTML = `<div class="lib-inner wide">
      ${head('items', `<span class="preview-key">${eyeIcon} 空格预读</span>近 7 天新增 ${nf(D.counts.items_7d)} 条 · <span id="lib-result-count" role="status"></span><a href="#/exp/worth">按值得读看 →</a><button type="button" id="lib-reset" data-clr="1" hidden>清空筛选</button>`)}
      <div class="lib-tools filters mono in d2">
        <div class="lib-filter-bar">
          <input class="lib-q" id="lib-q" type="search" placeholder="搜标题、来源、作者" value="${esc(V.q)}" aria-label="搜资料" autocomplete="off">
          <div class="lib-status" role="group" aria-label="状态">
            ${chip('full', '有全文')}${chip('tree', '上了树')}${chip('star', '星标')}${chip('opened', '看过')}
          </div>
          <button type="button" id="lib-filter-toggle" aria-controls="lib-advanced"></button>
        </div>
        <div id="lib-advanced" hidden>
          <div class="lib-kinds" role="group" aria-label="类型">
            <span class="fl">类型</span>${KINDS.map(([k, l]) => chip('kind', l, k)).join('')}
          </div>
          <div class="lib-selects">${SELECTS.map(sel).join('')}</div>
        </div>
        <div id="lib-applied" role="group" aria-label="已选筛选条件" hidden></div>
      </div>
      <ol class="items in d3" id="lib-items"></ol>
    </div>
    <dialog id="lib-preview" aria-labelledby="preview-title">
      <header><span>预读</span><em>Quick read</em><button type="button" data-pclose autofocus>关闭 <kbd>Esc</kbd></button></header>
      <section aria-live="polite" aria-atomic="true"></section>
      <footer>
        <button type="button" data-step="-1" aria-label="上一条" aria-keyshortcuts="ArrowUp">↑ 上一条</button>
        <button type="button" data-step="1" aria-label="下一条" aria-keyshortcuts="ArrowDown">↓ 下一条</button>
        <a class="display" data-detail>打开资料 ↗</a>
      </footer>
    </dialog>`;
    paintFilters();
    paintChipCounts();
    if (!restoreList()) {
      $('#library').scrollTop = 0;
      loadFirst('list');
    }
    loadCounts();
    bindPreview();
  }
  let previewIndex = -1;
  function showPreview(i) {
    const dialog = $('#lib-preview'),
      item = LIST.rows[i];
    if (!item || !dialog) return;
    const selected = $(`#lib-items [data-index="${i}"]`);
    $('#lib-items .reading-now')?.classList.remove('reading-now');
    selected.classList.add('reading-now');
    const bounds = selected.getBoundingClientRect();
    if (bounds.top < 50 || bounds.bottom > innerHeight) selected.scrollIntoView({ block: 'center' });
    const body = $('section', dialog);
    const dir = i < previewIndex ? -1 : 1;
    previewIndex = i;
    const source = [...new Set([item.publisher_name, item.source_name].filter(Boolean))].join(' · ') || '来源未标明';
    const meta = [
      KIND[item.kind],
      item.published_at && fmtDate(item.published_at),
      STATUS[item.content_status] || '全文状态未知',
    ].filter(Boolean);
    const summary = item.summary || item.analysis?.summary;
    const text = summary || item.snippet || item.text || '';
    const canRead = item.content_status === 'fulltext';
    const excerpt = (s) => short(s.replace(/\s+/g, ' ').trim(), 440);
    const topics = (item.topics || []).map((t) => t.name).filter(Boolean);
    body.innerHTML = `<div class="folio"><strong>${String(i + 1).padStart(2, '0')}</strong> <span class="mono">/ ${nf(LIST.rows.length)}</span><span class="mono">${esc(meta.join(' · '))}</span></div>
      <h2 id="preview-title" class="display">${esc(item.title || '无标题')}</h2>
      <p class="preview-origin mono">${esc(source)}</p>
      <div class="preview-excerpt"><h3>${summary ? '读后的一句话' : item.snippet ? '摘要' : canRead ? '原文摘录' : '内容'}</h3>
      <p>${text ? esc(excerpt(text)) : canRead ? '正在读取原文…' : '还没有可用的摘要，打开资料可查看来源。'}</p></div>
      ${topics.length ? `<p class="preview-topics mono">${esc(topics.join('　/　'))}</p>` : ''}`;
    body.scrollTop = 0;
    $('[data-detail]', dialog).href = selected.querySelector('a').href;
    $$('[data-step]', dialog).forEach((b) => (b.disabled = !LIST.rows[i + Number(b.dataset.step)]));
    if (!dialog.open) dialog.showModal();
    if (!REDUCE())
      body.animate(
        [
          { opacity: 0.15, transform: `translateY(${dir * 14}px)` },
          { opacity: 1, transform: 'none' },
        ],
        { duration: 300, easing: 'cubic-bezier(.2,.8,.2,1)' }
      );
    // 不下载整篇。异步结果只写回原段，快速翻阅不会把上一条的摘录塞进新文章。
    if (!text && canRead) {
      const para = $('.preview-excerpt p', body);
      const empty = '暂时无法预读原文，请打开资料查看。';
      API.get('/items/' + encodeURIComponent(item.id) + '/content', { offset: 0, max_chars: 520 }).then(
        (r) => {
          para.textContent = excerpt(r.text || '') || empty;
        },
        () => {
          para.textContent = empty;
        }
      );
    }
  }
  function closePreview(focus = true) {
    const row = $('#lib-items .reading-now');
    $('#lib-preview')?.close();
    previewIndex = -1;
    row?.classList.remove('reading-now');
    if (focus && row) row.querySelector('a').focus({ preventScroll: true });
  }
  function bindPreview() {
    const dialog = $('#lib-preview');
    dialog.addEventListener('cancel', (e) => {
      e.preventDefault();
      closePreview();
    });
    dialog.onclick = (e) => {
      const step = e.target.closest('[data-step]');
      if (step) showPreview(previewIndex + Number(step.dataset.step));
      if (e.target.closest('[data-pclose],[data-detail]')) closePreview();
      if (e.target === dialog) {
        const r = dialog.getBoundingClientRect();
        if (e.clientX < r.left || e.clientY < r.top || e.clientX > r.right || e.clientY > r.bottom) closePreview();
      }
    };
    let start;
    dialog.addEventListener(
      'touchstart',
      (e) => {
        start = e.touches.length === 1 ? e.touches[0] : null;
      },
      { passive: true }
    );
    dialog.addEventListener(
      'touchend',
      (e) => {
        if (!start || !dialog.open) return;
        const dx = e.changedTouches[0].clientX - start.clientX,
          dy = e.changedTouches[0].clientY - start.clientY;
        if (Math.abs(dx) > Math.max(55, Math.abs(dy) * 2)) showPreview(previewIndex + (dx < 0 ? 1 : -1));
        start = null;
      },
      { passive: true }
    );
  }
  document.addEventListener(
    'keydown',
    (e) => {
      if (S.view !== 'lib' || e.defaultPrevented || e.isComposing) return;
      const dialog = $('#lib-preview');
      if (!dialog || !$('#sheet').hidden || $('#palette:not([hidden]), #tasks:not([hidden]), #chat:not([hidden])'))
        return;
      const step = { ArrowUp: -1, ArrowDown: 1 }[e.key];
      if (dialog.open) {
        if (e.key === 'Escape' || (e.key === ' ' && e.target.matches('[data-pclose]'))) closePreview();
        else if (step) showPreview(previewIndex + step);
        else if (!/^[1-5]$/.test(e.key) && !((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k')) return;
        e.preventDefault();
        e.stopImmediatePropagation();
      } else if (!e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey) {
        const row = e.target.closest('#lib-items .row');
        if (step && row) {
          e.preventDefault();
          $(`#lib-items [data-index="${Number(row.dataset.index) + step}"] a`)?.focus();
        } else if (
          e.key === ' ' &&
          (row || e.target === document.body || e.target === $('#library') || e.target.matches('#spaces [data-go=lib]'))
        ) {
          const target =
            row ||
            $$('#lib-items .row').find((el) => {
              const r = el.getBoundingClientRect();
              return r.top >= 46 && r.top < innerHeight;
            });
          if (target) {
            e.preventDefault();
            if (!e.repeat) showPreview(Number(target.dataset.index));
          }
        }
      }
    },
    true
  );
  let qT = 0;
  function applyFilters() {
    paintFilters();
    loadFirst(null);
  }
  // ── 阅读层：条目 ──────────────────────────
  // 轻量的 markdown：标题、图、列表、粗体、行内代码、链接、代码块。只处理正文里出现过的写法。
  function inline(s, marks) {
    let out = esc(s)
      .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    for (const m of marks)
      if (out.includes(m.esc))
        out = out.replace(
          m.esc,
          (x) =>
            `<mark class="qk" data-card="${m.card}">${x}</mark><a class="qchip" href="#/lib/card/${m.card}" title="${esc(m.name)}">${esc(short(m.name, 10))}</a>`
        );
    return out;
  }
  function mdLite(src, marks) {
    const out = [];
    let inCode = false,
      code = [],
      items = [],
      para = [];
    const flushP = () => {
      if (para.length) {
        out.push(`<p>${inline(para.join(' '), marks)}</p>`);
        para = [];
      }
    };
    const flushL = () => {
      if (items.length) {
        out.push(`<ul>${items.map((x) => `<li>${inline(x, marks)}</li>`).join('')}</ul>`);
        items = [];
      }
    };
    for (const raw of src.split('\n')) {
      const t = raw.replace(/\s+$/, '').trim();
      if (t.startsWith('```')) {
        flushP();
        flushL();
        if (inCode) {
          out.push(`<pre class="mono">${esc(code.join('\n'))}</pre>`);
          code = [];
          inCode = false;
        } else inCode = true;
        continue;
      }
      if (inCode) {
        code.push(raw);
        continue;
      }
      if (!t) {
        flushP();
        flushL();
        continue;
      }
      let m;
      if ((m = t.match(/^(#{1,6})\s+(.*)$/))) {
        flushP();
        flushL();
        const lv = Math.min(6, m[1].length + 1);
        if (m[1].length === 1 && out.length <= 1) continue; // 文章自己的大标题，页面标题已经有了
        out.push(`<h${lv} class="md-h">${inline(m[2], marks)}</h${lv}>`);
        continue;
      }
      if ((m = t.match(/^!\[(.*?)\]\((\S+?)\)$/))) {
        flushP();
        flushL();
        out.push(
          `<figure class="md-fig"><img src="${esc(m[2])}" alt="${esc(m[1])}" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.classList.add('broken')"><figcaption class="mono">${esc(m[1])}</figcaption></figure>`
        );
        continue;
      }
      if ((m = t.match(/^(?:[-*•]|\d+\.)\s+(.*)$/))) {
        flushP();
        items.push(m[1]);
        continue;
      }
      if (/^图\s*\d+[:：]/.test(t) && out.length && /<\/figure>$/.test(out[out.length - 1])) continue; // 图下面重复的一行说明
      para.push(t);
    }
    flushP();
    flushL();
    return out.join('');
  }
  function marksFor(id) {
    const out = [];
    Object.values(D.cards).forEach((c) =>
      c.facets.forEach((f) =>
        f.points.forEach((p) => {
          if (p.item && p.item.id === id && p.quote && p.quote.length > 12)
            out.push({ esc: esc(p.quote.replace(/\s+/g, ' ').slice(0, 36)), card: c.id, name: c.name });
        })
      )
    );
    return out;
  }
  function relHTML(r) {
    const o = byId(r.target_id),
      ls = D.latest_sources.find((x) => x.item_id === r.target_id);
    if (o) return `<li><a href="#/lib/item/${o.id}">${esc(short(o.title, 44))}<i>${esc(r.reason)}</i></a></li>`;
    if (ls)
      return `<li><a href="${esc(ls.url)}" target="_blank" rel="noopener">${esc(short(ls.title, 44))} ↗<i>${esc(r.reason)}</i></a></li>`;
    return '';
  }
  function nextFrom(it, cards) {
    const out = [],
      others = ITEMS.filter((o) => o.id !== it.id);
    const add = (why, href, title, cls) =>
      out.push(
        `<li><a href="${href}"><span class="why">${esc(why)}</span><span class="ti ${cls || ''}">${esc(title)}${/^http/.test(href) ? ' ↗' : ''}</span></a></li>`
      );
    const src = it.publisher_name || it.source_name;
    const sameSrc = it.publisher_name && others.find((o) => (o.publisher_name || o.source_name) === src);
    if (sameSrc) add(`同一来源：${src}`, '#/lib/item/' + sameSrc.id, sameSrc.title);
    const t0 = (it.topics || [])[0];
    const sameTopic = t0 && others.find((o) => (o.topics || []).some((t) => t.id === t0.id));
    if (sameTopic) add(`同一领域：${t0.name}`, '#/lib/item/' + sameTopic.id, sameTopic.title);
    for (const r of (it.relations || []).slice(0, 3)) {
      const o = others.find((x) => x.id === r.target_id),
        ls = D.latest_sources.find((x) => x.item_id === r.target_id);
      if (o) add('和它相关：' + r.reason, '#/lib/item/' + o.id, o.title);
      else if (ls) add('和它相关：' + r.reason, ls.url, ls.title);
    }
    if (cards[0]) add('看它的知识点', '#/lib/card/' + cards[0].id, cards[0].name, 'display');
    return out.slice(0, 5).join('') || '<li class="empty">附近暂时没有别的条目。</li>';
  }
  // 「下一站」里同一来源、同一领域的几条：在库里所有的条目里找，不只这次读过的名单
  function loadAround(it) {
    const jobs = [];
    if (it.publisher)
      jobs.push(
        API.get('/items', { publisher: it.publisher, page_size: 3, sort: 'newest' }).then(
          (r) => (r.items || []).forEach(L.remember),
          () => {}
        )
      );
    if ((it.topics || [])[0])
      jobs.push(
        API.get('/items', { topic_id: it.topics[0].id, page_size: 3, sort: 'newest' }).then(
          (r) => (r.items || []).forEach(L.remember),
          () => {}
        )
      );
    return Promise.all(jobs).then(() => L.sync());
  }
  // 看过：到了这一页就告诉接口（每条每次打开只说一次），它回的 opened_at 记下来，名单上、「我的」里就一致了
  function markOpened(id) {
    if (V.openedSent.has(id)) return;
    V.openedSent.add(id);
    API.send('POST', `/items/${id}/open`).then(
      (r) => {
        if (r && r.opened_at) setOpened(id, r.opened_at);
      },
      () => V.openedSent.delete(id)
    );
  }
  function setOpened(id, at) {
    V.opened.set(id, at);
    if (D.item_index[id]) D.item_index[id].opened_at = at;
    if (D.items[id]) D.items[id].opened_at = at;
  }
  // 「获取全文」：没读到正文的资料，让服务端去读原文（POST /items/{id}/fetch，不调模型）。读到了就重新取一遍
  // 这一条的详情和正文，先给人看原文；没读到把原因写在那一行下面，按钮还在，可以再试
  async function fetchText(id, el) {
    if (el.classList.contains('busy')) return;
    const err = $('#fetch-err'),
      say = (m) => {
        if (err) {
          err.textContent = m ? `没读到：${m}` : '';
          err.hidden = !m;
        }
      };
    const label = el.textContent;
    el.classList.add('busy');
    el.setAttribute('aria-busy', 'true');
    el.textContent = '正在读原文…';
    say('');
    try {
      const had = ((D.items[id] || {}).text || '').length;
      await API.send('POST', `/items/${id}/fetch`);
      if (typeof L.forgetItem === 'function') L.forgetItem(id);
      const fresh = await L.loadItem(id);
      if (!hashIs('#/lib/item/', id)) return;
      // 读到了全文就先给人看原文；读了原网页却还是不算全文（视频页、要脚本才画出来的论坛），照实说拿到了多少字，按钮留着
      if (fresh.content_status === 'fulltext') {
        V.modePicked = { id, mode: 'text' };
        renderItem(id, true);
        return;
      }
      renderItem(id, true);
      const line = $('#fetch-err'),
        got = (fresh.text_info && fresh.text_info.total_chars) || (fresh.text || '').length;
      if (line) {
        line.hidden = false;
        line.textContent =
          got > had ? `读了原网页，只拿到 ${got} 字，还不算全文。` : `读了原网页，还是只拿到 ${got} 字，不算全文。`;
      }
    } catch (e) {
      const why = (e && e.message) || String(e);
      if (el.isConnected) {
        el.classList.remove('busy');
        el.removeAttribute('aria-busy');
        el.textContent = label;
        say(why);
      } else toast(`没读到原文：${why}`);
    }
  }
  // 星标：先照点的改，再写回接口；接口回的详情用来更新本地。没写上退回去，在按钮下面写一行
  function toggleStar(id, el) {
    const on = !V.starred.has(id),
      apply = (v) => {
        v ? V.starred.add(id) : V.starred.delete(id);
        if (D.item_index[id]) D.item_index[id].starred = v;
        if (D.items[id]) D.items[id].starred = v;
        const line = el && el.isConnected ? el : $(`[data-star="${id}"]`);
        if (line) line.textContent = v ? '★ 已星标' : '☆ 星标';
      };
    apply(on);
    D.counts.starred = Math.max(0, (D.counts.starred || 0) + (on ? 1 : -1));
    const at = D.starred.findIndex((x) => x.id === id);
    if (on && at < 0 && D.item_index[id]) D.starred.unshift(L.light(D.item_index[id]));
    if (!on && at >= 0) D.starred.splice(at, 1);
    const err = el && el.parentNode ? el.parentNode.querySelector('.star-err') : null;
    API.send('PATCH', `/items/${id}`, { starred: on }).then(
      (d) => {
        if (d && d.id) {
          L.absorb(d);
          apply(!!d.starred);
          V.starred[d.starred ? 'add' : 'delete'](id);
        }
        if (err) {
          err.hidden = true;
          err.textContent = '';
        }
        if (d && d.starred) done('标了星。', '#/lib/mine', '去我的 →');
      },
      (e) => {
        apply(!on);
        D.counts.starred = Math.max(0, (D.counts.starred || 0) + (on ? -1 : 1));
        if (err) {
          err.hidden = false;
          err.textContent = `没标上：${e && e.message ? e.message : e}。`;
        }
      }
    );
  }
  // 条目的领域：胶囊上的 × 去掉一个，下拉里挑一个加上，都是立刻存（POST /items/{id}/topics，接口回详情）。机器归的和人改的在一起，人改的接口记成 origin=user
  function fieldChips(id, topics) {
    const have = new Set(topics.map((t) => t.id));
    const options = (C.topics || [])
      .filter((t) => t.status === 'active' && !have.has(t.id))
      .sort((a, b) => a.name.localeCompare(b.name, 'zh'));
    return `<div class="chips x" id="item-topics">${topics.map((t) => `<span class="chip">${esc(t.name)}<button type="button" data-field-rm="${id}" data-rm="${t.id}" aria-label="去掉领域 ${esc(t.name)}">×</button></span>`).join('') || '<span class="tp none">未分类</span>'}</div>
      <form class="field-add" data-field-form="${id}"><select class="mono" data-field-add="${id}" aria-label="加一个领域"${options.length ? '' : ' disabled'}><option value="">${options.length ? '+ 加一个领域…' : '没有别的领域可加'}</option>${options.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join('')}</select></form>
      <p class="boot mono err field-err" id="field-err" hidden></p>`;
  }
  function changeFields(id, add, remove) {
    const it = D.items[id],
      before = (it && it.topics) || []; // 没写上就退回这一份
    const paint = (topics) => {
      const host = $('#item-field-host');
      if (!host) return;
      if (it) it.topics = topics;
      host.innerHTML = fieldChips(id, topics || []);
    };
    const fail = (e) => {
      paint(before);
      const el = $('#field-err');
      if (el) {
        el.hidden = false;
        el.textContent = `领域没改成：${e && e.message ? e.message : e}。`;
      }
    };
    const name = (tid) => (C.topics || []).find((t) => t.id === tid);
    paint(
      add.length
        ? before.concat(
            add
              .filter((tid) => !before.some((t) => t.id === tid) && name(tid))
              .map((tid) => ({ id: tid, name: name(tid).name }))
          )
        : before.filter((t) => !remove.includes(t.id))
    );
    API.send('POST', `/items/${id}/topics`, { add, remove }).then((d) => {
      if (d && d.id) {
        L.absorb(d);
        paint(d.topics || []);
        if (typeof L.forgetItem === 'function') L.forgetItem(id);
      }
    }, fail);
  }
  function toggleCardStar(id, el) {
    const c = D.cards[id],
      row = TREE.find((x) => x.n.id === id),
      starred = () => !!(c ? c.starred : row && row.n.starred),
      on = !starred();
    const apply = (v) => {
      if (c) c.starred = v;
      if (row) row.n.starred = v;
      const line = el && el.isConnected ? el : $(`[data-star-card="${id}"]`);
      if (line) {
        line.textContent = v ? '★ 已标星' : '☆ 给这张卡标星';
        line.setAttribute('aria-pressed', String(v));
      }
    };
    apply(on);
    const err = el && el.parentNode ? el.parentNode.querySelector('.star-err') : $(`.lib-aside .star-err`);
    API.send('PATCH', `/kb/nodes/${id}`, { starred: on }).then(
      (d) => {
        apply(!!(d && d.starred));
        if (err) {
          err.hidden = true;
          err.textContent = '';
        }
        if (d && d.starred)
          done(`给「${short((c || {}).name || (row ? row.n.name : ''), 24)}」标了星。`, '#/lib/mine', '去我的 →');
      },
      (e) => {
        apply(!on);
        if (err) {
          err.hidden = false;
          err.textContent = `没标上：${e && e.message ? e.message : e}。`;
        }
      }
    );
  }
  // 知识点的星标：PATCH /kb/points/{id}，接口回这一条。知识点在卡的详情里（D.cards）；同一条可能画在几处（卡页、底片、漫步），一起换
  const findPoint = (id) => {
    for (const c of Object.values(D.cards))
      for (const f of c.facets || []) {
        const x = (f.points || []).find((y) => y.id === id);
        if (x) return x;
      }
    return null;
  };
  function togglePointStar(id, el) {
    const p = findPoint(id);
    const on = !(p ? p.starred : el.classList.contains('on'));
    const paint = (v) => {
      if (p) p.starred = v;
      $$(`[data-star-point="${id}"]`).forEach((b) => {
        b.classList.toggle('on', v);
        b.setAttribute('aria-pressed', String(v));
        b.setAttribute('aria-label', v ? '取消这条知识点的星标' : '给这条知识点标星');
        b.textContent = v ? '★' : '☆';
      });
    };
    paint(on);
    API.send('PATCH', `/kb/points/${id}`, { starred: on }).then(
      (d) => {
        paint(!!(d && d.starred));
        if (d && d.starred) done('给一条知识点标了星。', '#/lib/mine', '去我的 →');
      },
      (e) => {
        paint(!on);
        toast(`没标上：${e && e.message ? e.message : e}。`);
      }
    );
  }
  // 笔记：停 500 毫秒没再打字就写回接口，写上了底下的「已保存」是真的；没写上换一行墨色，字还在框里
  function bindNote(id) {
    const note = $('#item-note');
    if (!note) return;
    let t = 0;
    const say = (text, bad) => {
      const el = $('#note-saved');
      if (!el) return;
      el.className = 'saved mono' + (bad ? ' err' : '');
      el.textContent = text;
    };
    const save = () => {
      const v = note.value;
      API.send('PATCH', `/items/${id}`, { user_note: v }).then(
        (d) => {
          if (d && d.id) {
            L.absorb(d);
            V.notes[id] = d.user_note || '';
          }
          if ($('#item-note') === note && note.value === v) say(v ? `已保存 ${now()}` : '');
        },
        (e) => {
          if ($('#item-note') === note)
            say(`没存上：${e && e.message ? e.message : e}。字还留着，再改一下会再存。`, true);
        }
      );
    };
    note.addEventListener('input', () => {
      clearTimeout(t);
      V.notes[id] = note.value;
      say('');
      t = setTimeout(save, 500);
    });
  }
  // 「沉淀一句」从条目进来：候选句子从正文和摘要里切（一句 12 到 160 字，最多 8 句），证据就是这一条，挑中的那句作原话
  function sinkFromItem(id, el) {
    const it = D.items[id] || D.item_index[id];
    if (!it) return;
    // 正文是 markdown：先去掉图片和链接（只留链接文字）、标题和引用的记号，再按换行和句号切；作者、链接、表格这类行不要
    const raw = (it.text || it.snippet || '')
      .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
      .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
      .replace(/^\s*(#{1,6}|>)\s+/gm, '')
      .replace(/^(\|.*\|\s*)+$/gm, '')
      .replace(/```[\s\S]*?```/g, '');
    const picks = raw
      .split(/\n+|(?<=[。！？!?])[\s」』）)]*/)
      .map((x) =>
        x
          .replace(/[*_`]+/g, '')
          .replace(/\s+/g, ' ')
          .replace(/^["'”’,:;\s]+/, '')
          .trim()
      )
      .filter(
        (x) =>
          x.length >= 18 &&
          x.length <= 160 &&
          /^[A-Z\u4e00-\u9fff0-9]/.test(x) &&
          !/[\[\]()]|https?:\/\/|^[-*]\s|^\d+\.\s/.test(x) &&
          (/[。！？.!?]$|[\u4e00-\u9fff]/.test(x) || x.length >= 30)
      )
      .slice(0, 8); // 只要像句子的：有句读，或是中文，或够长；作者、日期、按钮文字这类短语不要
    H.paths.sink(
      {
        text: '',
        picks,
        evidence: {
          item_id: id,
          quote: '',
          pickIsQuote: true,
          label: `条目《${short(it.title, 34)}》 · ${it.source_name || ''}`,
        },
        from: { label: '条目' },
        back: '回到这篇',
      },
      el
    );
  }
  function renderItem(id, again) {
    const it = D.items[id];
    if (!it) {
      // 详情按需读：先画一页写着正在读；读到了人还在这一页才画整页，没有这一条就说没有
      $('#library').innerHTML =
        `<div class="lib-inner read"><div class="body in">${viewsRow('items')}<a class="back" href="${itemBack().hash}">← ${itemBack().label}</a>${LOADING}</div><aside class="margin lib-aside in d2"></aside></div>`;
      $('#library').scrollTop = 0;
      L.loadItem(id)
        .then((d) =>
          Promise.all([L.loadIndex((d.relations || []).map((r) => r.target_id)), loadAround(d)]).then(() => d)
        )
        .then(
          (d) => {
            if (hashIs('#/lib/item/', id)) renderItem(id, false);
          },
          (err) => {
            if (!hashIs('#/lib/item/', id)) return;
            if (err && err.status === 404) return notFound('items', '库里没有这一条资料。');
            $('#library .body').innerHTML =
              `${viewsRow('items')}<a class="back" href="${itemBack().hash}">← ${itemBack().label}</a>${errLine(err)}`;
            H.wireRetry($('#library'), () => renderItem(id, false));
          }
        );
      return;
    }
    if (!again) {
      visit(short(it.title, 26), '资料');
      markOpened(id);
    }
    const cards = treeCards(it),
      kp = (it.analysis && it.analysis.key_points) || [],
      rels = (it.relations || []).slice(0, 5).map(relHTML).join('');
    const conf = it.analysis ? CONF[it.analysis.confidence] || it.analysis.confidence || '把握未知' : '';
    const ai = `
      <h4 class="lib-sec"><span>机器的判断</span><span class="en">verdict</span></h4>
      ${it.analysis && it.analysis.ai_analysis ? `<p class="verdict">${esc(it.analysis.ai_analysis)}</p><div class="flags mono"><span>${esc(conf)}</span>${(it.analysis.flags || []).map((f) => `<span>${esc(FLAGS[f] || f)}</span>`).join('')}</div>` : `<p class="empty">机器还没有读这一条${it.analysis_status === 'pending' ? '，它排在待分析里' : it.analysis_status === 'failed' ? '，上次没读成' : ''}，所以没有判断。</p>`}
      ${it.summary ? `<h4 class="lib-sec"><span>读后的一句话</span><span class="en">in one sentence</span></h4><p class="lib-lead">${esc(it.summary)}</p>` : ''}
      ${kp.length ? `<h4 class="lib-sec"><span>要点</span><span class="en">key points · ${kp.length}</span></h4><ol class="kp">${kp.map((k) => `<li>${esc(k)}</li>`).join('')}</ol>` : ''}
      <h4 class="lib-sec"><span>进了哪几张卡</span><span class="en">on the tree · ${cards.length}</span></h4>${cards.length ? `<ul class="cardchips">${cards.map((c) => `<li><a href="#/lib/card/${c.id}"><span class="display">${esc(c.name)}</span><span class="mono">${esc(c.path.join(' › '))} · ${c.point_count} 条</span></a></li>`).join('')}</ul>` : '<p class="empty">还没有知识点从这一条进树。</p>'}
      ${cards[0] ? `<div class="acts" style="margin:14px 0 4px"><button class="btn" data-gowander="${cards[0].id}">去漫游 · 落到它的知识点「${esc(short(cards[0].name, 16))}」→</button></div>` : ''}
      <h4 class="lib-sec"><span>下一站</span><span class="en">where to next</span></h4><ul class="next2">${nextFrom(it, cards)}</ul>`;
    const text = it.text
      ? `<div class="ftext">${mdLite(it.text, marksFor(id))}</div>`
      : `<p class="empty">${STATUS[it.content_status] || '没读到'}，这里没有正文。 <a class="mono" href="${esc(it.url)}" target="_blank" rel="noopener">在原文里看 ↗</a></p>${it.snippet ? `<blockquote class="snip">${esc(it.snippet)}</blockquote>` : ''}`;
    // 先看哪一页：机器没读过的条目先给人看原文，不给一块空的「AI 解读」。人自己点过哪一格就照人点的，按这一条记
    const mode = V.modePicked && V.modePicked.id === id ? V.modePicked.mode : it.analysis || !it.text ? 'ai' : 'text';
    // 标题下的两个动词走 common.js：「让 AI 解读」打开对话栏带着这一条，没有讲解就直接写（explain）；「问这一篇」带着这一条问
    const explain = !!(H.common && typeof H.common.explain === 'function');
    $('#library').innerHTML = `<div class="lib-inner read">
      <div class="body in">${viewsRow('items')}<a class="back" href="${itemBack().hash}">← ${itemBack().label}</a>
        <div class="k mono"><span>${esc(it.source_name)}</span>${it.published_at ? `<span>${fmtDate(it.published_at)}</span>` : ''}<span>${KIND[it.kind] || esc(it.kind)}</span>${it.author ? `<span>${esc(it.author)}</span>` : ''}<span>${FOCUS[it.focus] || ''}${it.first_hand ? ' · 官方' : ''}</span><span class="depth ${it.content_status === 'fulltext' ? 'full' : ''}">${STATUS[it.content_status] || '没读到'}</span></div>
        <h1 class="lib-h item-h ${it.title.length > 110 ? 's3' : it.title.length > 50 ? 's2' : ''}">${esc(it.title)}</h1>
        <div class="verbs">${explain ? `<button class="v1" data-explain="${it.id}">让 AI 解读</button>` : ''}<button class="vx" data-chat="1">问这一篇</button>${H.paths && H.paths.sink ? `<button class="vx" data-sink-item="${it.id}">沉淀一句</button>` : ''}</div>
        <div class="seg mono"><button data-mode="ai" class="${mode === 'ai' ? 'cur' : ''}">AI 解读</button>${it.text ? `<button data-mode="text" class="${mode === 'text' ? 'cur' : ''}">原文</button>` : it.content_status === 'fulltext' ? `<button data-mode="text" class="${mode === 'text' ? 'cur' : ''}" disabled>原文</button>` : ''}${it.content_status !== 'fulltext' ? `<button class="fetch" data-fetch="${it.id}" aria-label="读取这篇文章的全文">获取全文</button>` : ''}<a href="${esc(it.url)}" target="_blank" rel="noopener">在原文里看 ↗</a></div>
        <p class="boot mono err fetch-err" id="fetch-err" hidden></p>
        ${mode === 'text' && it.text ? text : ai}
      </div>
      <aside class="margin lib-aside in d2">
        <div class="acts"><button class="btn ghost" data-star="${it.id}">${V.starred.has(it.id) ? '★ 已星标' : '☆ 星标'}</button></div>
        <p class="boot mono err star-err" hidden></p>
        <div class="th">领域</div><div id="item-field-host">${fieldChips(it.id, it.topics || [])}</div>
        <div class="th">笔记 · 自动保存</div><div class="nb"><textarea id="item-note" placeholder="写一句…" data-note="${it.id}" aria-label="笔记">${esc(V.notes[it.id] || '')}</textarea><span class="saved mono" id="note-saved">${V.notes[it.id] ? '已保存' : ''}</span></div>
        ${rels ? `<div class="th">相关的条目</div><ul class="rel">${rels}</ul>` : ''}
      </aside></div>`;
    $('#library').scrollTop = 0;
    bindNote(id);
  }

  // ── 阅读层：卡片 ──────────────────────────
  // 卡页。详情按需读：先画一页写着正在读，读到了人还在这一页才画整页；没读到（或它不是卡）就只有树上的信息
  function renderCard(id) {
    const r = TREE.find((x) => x.n.id === id),
      c = D.cards[id];
    if (
      !c &&
      !r &&
      !(H.paths && typeof H.paths.renderNewCard === 'function' && H.paths.renderNewCard(id, viewsRow('tree')))
    ) {
      askCard(id, null);
      return;
    } // 沉淀时新建的卡在 paths.js 里（有才认）；别的按 id 问接口
    if (c) return paintCard(c, r, null);
    $('#library').innerHTML =
      `<div class="lib-inner read"><div class="body in">${viewsRow('tree')}<a class="back" href="#/lib/tree">← 回到知识树</a>${LOADING}</div><aside class="margin lib-aside in d2"></aside></div>`;
    $('#library').scrollTop = 0;
    askCard(id, r);
  }
  function askCard(id, r) {
    H.loadCard(id).then(
      (c) => {
        if (hashIs('#/lib/card/', id)) paintCard(c, r || TREE.find((x) => x.n.id === id), null);
      },
      (err) => {
        if (!hashIs('#/lib/card/', id)) return;
        if (!r) return notFound('tree', err && err.status === 404 ? '树上没有这张卡。' : '这张卡没读出来。');
        paintCard(null, r, err);
      }
    );
  }
  function paintCard(c, r, err) {
    const id = c ? c.id : r.n.id;
    const path = c ? c.path : r.path;
    visit(c ? c.name : r.n.name, '知识树');
    const pathHTML = `<div class="path mono">${path.map((p, i) => `<a href="#/lib/tree/${encodeURIComponent(path.slice(0, i + 1).join('›'))}">${esc(p)}</a>`).join('<span>›</span>')}</div>`;
    const starred = !!(c ? c.starred : r.n.starred); // 标没标星：读过的详情或树上的那一行
    const mine = H.paths && typeof H.paths.cardHTML === 'function' ? H.paths.cardHTML(id) : ''; // paths.js 里记着的「我确认的知识点」，有才画
    let body;
    if (c)
      body = `<div class="cardpage">${cardHTML(c, { inStroll: true, noPath: true, verbs: `<div class="verbs"><button class="v1" data-stroll="${c.id}">去漫游 →</button><button class="vx" data-chat="1">问这张卡</button>${H.paths && H.paths.sink ? `<button class="vx" data-sink-card="${c.id}">记一句</button>` : ''}</div>` })}</div>
      ${mine}
      <h4 class="lib-sec"><span>下一站</span><span class="en">where to next</span></h4><div class="next"><ol>${nextList(H.neighbours(c))}</ol></div>`;
    else {
      const sib = TREE.filter((x) => x.n.kind === 'card' && x.path.join('›') === r.path.join('›') && x.n.id !== id);
      body = `<div class="k mono"><span>${esc(r.n.card_kind_label || '卡')}</span><span>${r.n.points} 条知识点</span><span>${r.n.items || 0} 篇来源</span>${r.n.new ? '<span class="new">今天新长</span>' : ''}</div><h1 class="lib-h item-h">${esc(r.n.name)}</h1>
        <p class="empty">这张卡的详情没读出来，先只有树上的信息。</p>${err ? errLine(err) : ''}
        <h4 class="lib-sec"><span>同一支里的卡</span><span class="en">siblings · ${sib.length}</span></h4><ul class="rel">${sib.map((x) => `<li><a href="#/lib/card/${x.n.id}">${esc(x.n.name)}<i>${x.n.points} 条 · ${esc(x.n.card_kind_label || '')}</i></a></li>`).join('')}</ul>`;
    }
    const sib = TREE.filter((x) => x.n.kind === 'card' && x.path.join('›') === r.path.join('›') && x.n.id !== id);
    const side = `<aside class="margin lib-aside in d2"><div class="acts"><button class="btn ghost" data-star-card="${id}" aria-pressed="${starred}">${starred ? '★ 已标星' : '☆ 给这张卡标星'}</button></div><p class="boot mono err star-err" hidden></p><div class="th">同一支 · ${sib.length + 1} 张</div><ul class="sib">${TREE.filter(
      (x) => x.n.kind === 'card' && x.path.join('›') === r.path.join('›')
    )
      .map(
        (x) =>
          `<li class="${x.n.id === id ? 'cur' : ''}"><a href="#/lib/card/${x.n.id}">${esc(x.n.name)}<i>${x.n.points}</i></a></li>`
      )
      .join('')}</ul></aside>`;
    $('#library').innerHTML =
      `<div class="lib-inner read"><div class="body in">${viewsRow('tree')}<a class="back" href="#/lib/tree/${encodeURIComponent(path.join('›'))}">← 回到知识树</a>${pathHTML}${body}</div>${side}</div>`;
    $('#library').scrollTop = 0;
    if (err) H.wireRetry($('#library'), () => renderCard(id));
  }

  // ── 知识树 ────────────────────────────────
  const SIZE = ['48px', '30px', '24px', '20px', '19px'];
  function isOpen(r, focus, openSet) {
    const key = r.path.concat(r.n.name).join('›');
    if (
      focus &&
      r.path.length <= focus.length &&
      focus.slice(0, r.path.length).every((p, i) => p === r.path[i]) &&
      (r.path.length === focus.length || focus[r.path.length] === r.n.name)
    )
      return true; // 只开 focus 这一条路上的
    if (openSet === null) return r.depth < 1;
    return openSet.has(key);
  }
  function renderTree(focusRaw, page) {
    const focus = focusRaw ? focusRaw.split('›') : null,
      openSet = V.open,
      rows = [],
      live = new Set();
    for (const r of TREE) {
      if (r.depth && !live.has(r.path.join('›'))) continue;
      const ind = `padding-left:${r.depth * 34}px`,
        key = r.path.concat(r.n.name).join('›'),
        n = r.n;
      if (n.kind === 'branch') {
        const open = isOpen(r, focus, openSet);
        if (open) live.add(key);
        rows.push(
          `<li class="br d${r.depth} rv" style="${ind}"><button class="tg" data-tg="${n.id}" aria-expanded="${open}"><span class="chev mono">${open ? '−' : '+'}</span><span class="nm" style="font-size:${SIZE[r.depth]}">${esc(n.name)}</span></button><span class="cnt mono">${n.cards ? `${n.cards} 卡` : ''}${n.cases ? `${n.cards ? ' · ' : ''}${n.cases} 案例` : ''}${n.has_new ? ' · <b class="new">有新</b>' : ''}</span>${n.lead || n.definition ? `<span class="lead">${esc(n.lead || n.definition)}</span>` : ''}</li>`
        );
      } else if (n.kind === 'card')
        rows.push(
          `<li class="cd d${r.depth} rv" style="${ind}"><a href="#/lib/card/${n.id}">${esc(n.name)}</a><span class="cnt mono">${n.points} 条 · ${esc(n.card_kind_label || '')}${n.new ? ' · <b class="new">新</b>' : ''}</span></li>`
        );
      else
        rows.push(
          `<li class="cs d${r.depth} rv" style="${ind}"><button data-case="${n.id}">${esc(n.name)}</button><span class="cnt mono">案例</span></li>`
        );
    }
    const c = D.tree.counts,
      ret = c.retired.signal + c.retired.stale + c.retired.empty,
      roots = TREE.filter((r) => r.depth === 0).length,
      br = TREE.filter((r) => r.n.kind === 'branch').length;
    $('#library').innerHTML = `<div class="lib-inner wide">
      ${head('tree', `${roots} 根 · ${br} 分支 · ${c.cards} 卡 · ${nf(c.points)} 知识点 · ${c.cases} 案例 · 已归档 ${ret} · 待整理的建议 ${D.tree.proposals.length} 条`)}
      <ol class="tree in d2" id="tree">${rows.join('')}</ol>
      <h3 class="lib-sec"><span>已归档的卡 · ${ret}</span><span class="en">archived</span></h3>
      <p class="rule mono">信号门槛拦下 ${c.retired.signal} 张，标为过时 ${c.retired.stale} 张，清空 ${c.retired.empty} 张。这里只有数，没有名单。</p>
    </div>`;
    reveal(page ? 'tree' : null);
  }
  function toggle(id) {
    const r = TREE.find((x) => x.n.id === id);
    if (!r) return;
    if (V.open === null) {
      V.open = new Set();
      const live = new Set();
      for (const x of TREE) {
        if (x.depth && !live.has(x.path.join('›'))) continue;
        if (x.n.kind === 'branch' && isOpen(x, null, null)) live.add(x.path.concat(x.n.name).join('›'));
      }
      V.open = live;
    }
    const key = r.path.concat(r.n.name).join('›');
    if (V.open.has(key)) V.open.delete(key);
    else V.open.add(key);
    const keep = $('#library').scrollTop;
    renderTree(null, false);
    $('#library').scrollTop = keep;
  }

  // ── 我的 ──────────────────────────────────
  // 星标、看过、笔记三份名单从接口读（各读到 100 条），读到了人还在这一页就重画。这次打开里写过的在 V 里，一起算
  function loadMine() {
    const jobs = [
      ['starred', 1],
      ['opened', 1],
      ['has_note', 1],
    ].map(([k, v]) =>
      API.get('/items', { [k]: v, page_size: 100, sort: 'newest' }).then(
        (r) => {
          (r.items || []).forEach(L.remember);
          return [k, r.total || 0];
        },
        () => null
      )
    );
    return Promise.all(jobs).then((rs) => {
      L.sync();
      V.mineTotals = Object.fromEntries(rs.filter(Boolean));
    });
  }
  // 我的：绝大多数内容来自库。足迹只记在这次打开里。
  function renderMine() {
    const stars = ITEMS.filter((i) => V.starred.has(i.id)),
      seen = ITEMS.filter((i) => V.opened.has(i.id)).sort((a, b) =>
        String(b.opened_at || '').localeCompare(String(a.opened_at || ''))
      ),
      notes = Object.entries(V.notes).filter(([, v]) => v.trim());
    const ptStars = Object.values(D.cards).flatMap((c) =>
      (c.facets || []).flatMap((f) => f.points.filter((p) => p.starred).map((p) => ({ c, p })))
    );
    const cardStars = TREE.filter((x) => x.n.kind === 'card' && (x.n.starred || (D.cards[x.n.id] || {}).starred)); // 树上每一张卡都带着标没标星，名单是全的
    const caseStars = [...Object.values(D.case_details), ...D.cases].filter(
      (c, i, a) => c.starred && a.findIndex((x) => x.id === c.id) === i
    );
    const walk = S.trail
      .filter((t) => t.step.kind !== 'brief')
      .map((t) => ({ label: t.step.label, via: t.via ? t.via.label : '' }));
    const lib = V.trail,
      steps = walk.length + lib.length;
    const itemRow = (i) =>
      `<li class="row"><a href="#/lib/item/${i.id}"><span class="src mono">${esc(i.source_name)}</span><span class="ti">${esc(i.title)}</span><span class="mks mono">${TREE_MARK(i)}${i.content_status === 'fulltext' ? '<span>全文</span>' : ''}</span></a></li>`;
    // 名单比读到的长：说还有几条，给去向
    const rest = (k, list, what) => {
      const t = V.mineTotals && V.mineTotals[k];
      return t > list.length
        ? `<p class="rule mono">还有 ${nf(t - list.length)} 条${what}没列出来。<a href="#/lib/items">去资料里按条件看 →</a></p>`
        : '';
    };
    const kinds = [
      ['item', '条目', stars.length],
      ['card', '卡片', cardStars.length],
      ['point', '知识点', ptStars.length],
      ['case', '案例', caseStars.length],
    ];
    let starBody = '';
    if (V.starKind === 'item')
      starBody =
        (stars.length
          ? `<ul class="mine wide">${stars.map(itemRow).join('')}</ul>`
          : '<p class="empty">还没有标过星。条目右边的「星标」。</p>') + rest('starred', stars, '标过星的');
    else if (V.starKind === 'card')
      starBody = cardStars.length
        ? `<ul class="mine wide">${cardStars.map((x) => `<li class="row"><a href="#/lib/card/${x.n.id}"><span class="src mono">${esc(x.path.join(' › '))}</span><span class="ti">${esc(x.n.name)}</span><span class="mks mono">${x.n.points} 条知识点</span></a></li>`).join('')}</ul>`
        : '<p class="empty">还没有给卡片标过星。打开一张卡，右边有「给这张卡标星」。</p>';
    else if (V.starKind === 'point')
      starBody = ptStars.length
        ? `<ul class="mine wide">${ptStars.map(({ c, p }) => `<li class="row"><a href="#/lib/card/${c.id}"><span class="src mono">${esc(c.name)}</span><span class="ti">${esc(p.text)}</span><span class="mks mono">${stateChip(p.state || 'single', p.state_label)}</span></a></li>`).join('')}</ul>`
        : '<p class="empty">还没读到标过星的知识点。知识点右边有星。</p>';
    else
      starBody = caseStars.length
        ? `<ul class="mine wide">${caseStars.map((c) => `<li class="row"><a href="#" data-case="${c.id}"><span class="src mono">${esc(c.team || '')}</span><span class="ti">${esc(c.title)}</span></a></li>`).join('')}</ul>`
        : '<p class="empty">还没读到标过星的案例。</p>';
    const sec = (t, en, inner) => `<h3 class="lib-sec"><span>${t}</span><span class="en">${en}</span></h3>${inner}`;
    const line = (arr, start, withWhy) =>
      arr.length
        ? `<div class="trailline"><span class="st start">${start}</span>${arr.map((s) => `${withWhy && s.via ? `<span class="why">${esc(short(s.via, 18))}</span>` : '<span class="sep">›</span>'}<span class="st">${esc(short(s.label, 30))}</span>`).join('')}</div>`
        : '';
    const noteRow = ([id, v]) => {
      const it = byId(id);
      return it
        ? `<li class="row"><a href="#/lib/item/${id}"><span class="src mono">${esc(it.source_name)}</span><span class="ti">${esc(v)}</span><span class="mks mono">写在 ${esc(short(it.title, 26))}</span></a></li>`
        : '';
    };
    const nStar =
        (V.mineTotals && V.mineTotals.starred != null ? Math.max(V.mineTotals.starred, stars.length) : stars.length) +
        ptStars.length +
        cardStars.length,
      nOpen = V.mineTotals && V.mineTotals.opened != null ? Math.max(V.mineTotals.opened, seen.length) : seen.length;
    $('#library').innerHTML = `<div class="lib-inner wide">
      ${head('mine', `星标 ${nStar} · 看过的 ${nOpen} · 笔记 ${notes.length} · 这次打开走过的 ${steps} 站`)}
      ${sec('星标 · 四类', 'stars', `<div class="seg mono">${kinds.map(([k, l, n]) => `<button data-sk="${k}" class="${V.starKind === k ? 'cur' : ''}">${l}<i>${k === 'item' ? nStar - ptStars.length - cardStars.length : n}</i></button>`).join('')}</div>${starBody}`)}
      ${sec('看过的', 'opened', seen.length ? `<ul class="mine wide">${seen.map((i) => itemRow(i)).join('')}</ul>` : '<p class="empty">还没有打开过。</p>' + rest('opened', seen, '看过的'))}
      ${H.paths && H.paths.trailsHTML ? sec('足迹', 'trails · 保存的留下，别的 30 天', (steps ? line(walk, '今天的简报', true) + line(lib, '资料库', false) : '') + H.paths.trailsHTML()) : steps ? sec('本次足迹', 'trails', line(walk, '今天的简报', true) + line(lib, '资料库', false)) : ''}
      ${H.paths && H.paths.mineHTML ? sec('沉淀的句子', 'sunk by you', H.paths.mineHTML()) : ''}
      ${H.common && H.common.conversationsHTML ? sec('对话', 'talks', H.common.conversationsHTML()) : ''}
      ${sec('笔记 · 自动保存', 'notes', notes.length ? `<ul class="mine wide">${notes.map(noteRow).join('')}</ul>` : '<p class="empty">还没有笔记。在条目的右边写，自动保存。</p>')}
    </div>`;
    $('#library').scrollTop = 0;
    if (!V.mineLoaded) {
      V.mineLoaded = true;
      loadMine().then(() => {
        if ((location.hash || '') === '#/lib/mine') renderMine();
      });
    }
  }

  // ── 事件 ──────────────────────────────────
  document.addEventListener('click', (e) => {
    const t = e.target;
    let el;
    if ((el = t.closest('#lib-items .peek'))) {
      showPreview(Number(el.closest('.row').dataset.index));
      return;
    }
    if (t.closest('#lib-filter-toggle')) {
      setFiltersOpen(!V.filtersOpen);
      return;
    }
    if ((el = t.closest('#library .fc'))) {
      const { fk, fv } = el.dataset;
      V.f[fk] = fk === 'kind' ? (V.f.kind === fv ? '' : fv) : !V.f[fk];
      applyFilters();
      return;
    }
    if ((el = t.closest('#lib-applied [data-unset]'))) {
      const i = $$('#lib-applied button').indexOf(el);
      V.f[el.dataset.unset] = '';
      applyFilters();
      const remaining = $$('#lib-applied button');
      (remaining[i] || remaining[i - 1] || $('#lib-filter-toggle')).focus();
      return;
    }
    if (t.closest('#library [data-clr]')) {
      V.f = NOF();
      V.q = '';
      $('#lib-q').value = '';
      applyFilters();
      $('#lib-q').focus();
      return;
    }
    if ((el = t.closest('[data-tg]'))) {
      e.preventDefault();
      toggle(el.dataset.tg);
      return;
    }
    if ((el = t.closest('[data-sk]'))) {
      e.preventDefault();
      V.starKind = el.dataset.sk;
      renderMine();
      return;
    }
    if ((el = t.closest('[data-fetch]'))) {
      e.preventDefault();
      fetchText(el.dataset.fetch, el);
      return;
    }
    if ((el = t.closest('[data-star]'))) {
      e.preventDefault();
      toggleStar(el.dataset.star, el);
      return;
    }
    if ((el = t.closest('[data-star-card]'))) {
      e.preventDefault();
      toggleCardStar(el.dataset.starCard, el);
      return;
    }
    if ((el = t.closest('[data-star-point]'))) {
      e.preventDefault();
      togglePointStar(el.dataset.starPoint, el);
      return;
    }
    if ((el = t.closest('[data-field-rm]'))) {
      e.preventDefault();
      changeFields(el.dataset.fieldRm, [], [el.dataset.rm]);
      return;
    }
    if ((el = t.closest('[data-sink-item]'))) {
      e.preventDefault();
      sinkFromItem(el.dataset.sinkItem, el);
      return;
    }
    if ((el = t.closest('[data-sink-card]'))) {
      e.preventDefault();
      H.paths.sink(
        { text: '', picks: [], evidence: null, from: { label: '卡片' }, card: el.dataset.sinkCard, back: '回到这张卡' },
        el
      );
      return;
    }
    if ((el = t.closest('[data-explain]'))) {
      e.preventDefault();
      if (H.common && typeof H.common.explain === 'function') H.common.explain(el.dataset.explain);
      return;
    }
    if ((el = t.closest('[data-more]'))) {
      e.preventDefault();
      loadMore(el);
      return;
    }
    if ((el = t.closest('[data-toast]'))) {
      e.preventDefault();
      toast(el.dataset.toast);
      return;
    } // 资料库自己的页面已经没有点了只弹提示的按钮；别的空间（课题）还有，留着给它们用
    if ((el = t.closest('[data-mode]'))) {
      e.preventDefault();
      if (el.disabled) return;
      const mid = decodeURIComponent(location.hash.slice('#/lib/item/'.length));
      V.modePicked = { id: mid, mode: el.dataset.mode };
      renderItem(mid, true);
      return;
    }
    if ((el = t.closest('.md-fig img'))) {
      e.preventDefault();
      const lb = document.createElement('div');
      lb.className = 'lightbox';
      lb.innerHTML = `<figure><img src="${el.src}" alt=""><figcaption class="mono">${esc(el.alt)} · 点任意处关掉</figcaption></figure>`;
      lb.addEventListener('click', () => lb.remove());
      document.body.appendChild(lb);
      return;
    }
    if ((el = t.closest('.qchip'))) {
      e.preventDefault();
      location.hash = '#/lib/card/' + el.closest('[data-card]').dataset.card;
      return;
    }
    if ((el = t.closest('mark.qk'))) {
      e.preventDefault();
      location.hash = '#/lib/card/' + el.dataset.card;
      return;
    }
  });
  document.addEventListener('change', (e) => {
    const pick = e.target.closest('[data-field-add]');
    if (pick) {
      if (pick.value) changeFields(pick.dataset.fieldAdd, [pick.value], []);
      return;
    } // 条目的领域：挑一个就加上
    const el = e.target.closest('#library select[data-fk]');
    if (!el) return;
    V.f[el.dataset.fk] = el.value;
    applyFilters();
  });
  document.addEventListener('submit', (e) => {
    if (e.target.closest('[data-field-form]')) e.preventDefault();
  }); // 下拉本身就是表单，回车不该提交页面
  // 中英文输入法均在完成输入 200ms 后请求，并忽略上次搜索未返回的结果。
  function searchItems(e) {
    if (e.target.id !== 'lib-q') return;
    V.q = e.target.value;
    $('#lib-reset').hidden = !hasFilter();
    clearTimeout(qT);
    LIST.req++;
    if (!e.isComposing)
      qT = setTimeout(() => {
        if (e.target.isConnected && !$('#library').hidden) loadFirst(null);
      }, 200);
  }
  document.addEventListener('input', searchItems);
  document.addEventListener('compositionend', searchItems);
  window.addEventListener('hashchange', route);
  H.library = {
    route,
    leave,
    esc: escKey,
    ITEMS,
    TREE,
    V,
    syncItems,
    loadMine,
    setOpened,
    toggleStar,
    toggleCardStar,
    togglePointStar,
  };
  route();
})();
