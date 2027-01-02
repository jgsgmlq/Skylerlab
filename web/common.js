// common.js — 通用能力：搜索 ⌘K、对话、任务面板、偏好设置，顶栏的入口和快捷键。接在 studio.js 之后。
// 搜索和任务是浮在页面上的面板；对话是右边的栏；偏好设置是一页（#/settings/…），和别的空间共用 .lib 的容器。
// 都是走接口的：偏好改一下存一下（PUT /preferences），订阅源和领域增删改都是真的，任务面板跟真的运行（/system/status 轮询、/runs/{id}/events 轮询），
// 对话带着一条资料时最全（讲解 /items/{id}/explainer、问答 /items/{id}/tutor/messages）；不带资料问整个资料库，或带着一张卡、
// 一个课题、一份报告、一篇成稿问，走 /conversations（services/conversations.py）。「我的 › 对话」列出谈过的对话，点一条回到它（openConversation）。
(function () {
  const H = window.HUB,
    L = H && H.library;
  if (!H || !L) return;
  const { $, $$, esc, D, S, toast, short, fmtMD, REDUCE } = H;
  const C = Object.assign(
    {
      prefs: {},
      feeds: [],
      presets: [],
      runs: [],
      events: {},
      calls: [],
      topics: [],
      proposals: { counts: [], recent: [] },
      backups: [],
    },
    window.HUB_COMMON || {}
  );
  const TEXT = window.HUB_DOCS || {};
  const LZ = H.LZ || H.L,
    API = H.API;
  const nf = (n) => (n || 0).toLocaleString('zh-CN');
  const hm = (t) => (t || '').slice(11, 16);
  const d10 = (t) => (t || '').slice(0, 10);
  const md = (t) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(t || '');
    return m ? `${+m[2]} 月 ${+m[3]} 日` : '';
  };
  const TYPE = {
    radar: '扫描',
    research: '研究',
    slide: '做演示',
    synthesis: '研究现状',
    import: '导入成稿',
    review: '回顾',
  };
  // 失败的运行能不能在这里重试：深挖、报告、研究现状、一页演示都能；每日扫描由日程自己重跑（ADR 0009）
  const retriable = (a) =>
    !!a &&
    ['radar', 'research', 'synthesis', 'slide', 'review'].includes(a.type) &&
    !(a.type === 'radar' && (a.scope || 'industry') === 'industry');
  const SCOPE = { industry: '行业', agent: 'Agent' };
  const STATUS = { queued: '排队中', running: '进行中', completed: '完成', failed: '失败', cancelled: '取消' };
  const KINDS = {
    analysis: '分析',
    radar: '扫描',
    research: '研究',
    slide: '演示',
    explainer: '解读',
    tutor: '对话',
    review: '回顾',
  };
  const V = {
    tab: 'run',
    run: null,
    active: [],
    pollS: 0,
    pollE: 0,
    evs: {},
    ignored: new Set(),
    chat: null,
    idx: null,
    q: '',
    sel: 0,
    rows: [],
    prefs: JSON.parse(JSON.stringify(C.prefs)),
    saving: {},
    topicQ: '',
    sec: 'focus',
    sys: null,
    models: null,
    check: null,
    seen: {},
  };
  let open = null;
  const TODAY = (() => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  })(); // 真的今天（本地日子）
  // 接口没答应时的一句原因（ApiError 的 message 是服务端的 detail；pydantic 的 422 是一串 JSON，取每个错的位置和话）
  const why = (e) => {
    let m = (e && e.message) || String(e);
    if (/^\[\{/.test(m)) {
      try {
        const a = JSON.parse(m);
        m =
          (Array.isArray(a) ? a : [a])
            .map((x) => `${(x.loc || []).filter((k) => k !== 'body').join('.') || ''} ${x.msg || ''}`.trim())
            .join('；') || m;
      } catch (err) {
        /* 不是 JSON，照原样 */
      }
    }
    return m;
  };
  const nowHM = () => {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };
  const on = (id) => open === id; // 面板还开着才重画
  // 接口的 UTC 时间串 → 本地「YYYY-MM-DD HH:MM:SS」（boot.js 的 local 是同一个换算，这里自己带一份）
  const local = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d)) return String(iso);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  };
  V.prefs = C.prefs; // 偏好就是全局那一份：存了接口回整份，原地换掉，别的模块读到的也是新的

  // ── 面板的开关 ─────────────────────────────
  function show(id) {
    if (open && open !== id) hide(true);
    open = id;
    const p = $(id);
    if (!p) {
      open = null;
      return;
    }
    p.hidden = false;
    $('#cscrim').hidden = id === '#chat';
    if (id === '#palette') {
      V.idx = null;
      V.sel = 0;
      renderPalette();
    }
    if (id === '#tasks') {
      if (V.tab === 'run' && !V.run && !V.active.length) V.tab = 'today';
      renderTasks();
      startStatus();
    }
    if (id === '#chat') {
      V.chat = V.chat || { ctx: null, dropped: false, msgs: [], busy: false };
      refreshCtx();
      renderChat();
    }
    requestAnimationFrame(() => {
      p.classList.add('open');
      if (id === '#chat') {
        const c = $('#chat .cbody');
        c.scrollTop = $('#chat-pick:not([hidden])') ? 0 : c.scrollHeight;
      }
      const f = $(id + ' input');
      if (f) {
        f.focus();
        if (id === '#palette') f.select();
      }
    });
    syncNav();
  }
  function hide(quiet) {
    if (!open) return;
    const was = open,
      p = $(was);
    open = null;
    p.classList.remove('open');
    $('#cscrim').hidden = true;
    setTimeout(
      () => {
        if (open !== was) p.hidden = true;
      },
      REDUCE || quiet ? 0 : 280
    );
    stopStatus();
    syncNav();
  }
  const toggle = (id) => (open === id ? hide() : show(id));
  // 这一页是什么（页面上的上下文）。一条资料、一张卡能带着问；课题、报告、成稿的页面还不能，按不带资料问。
  // 人点 × 去掉的是「这一页」，换了别的页就重新带着那一页。loadedKey 是最后一次读进来的上下文，同一页再打开不重读
  function refreshCtx() {
    const ch = V.chat;
    if (!ch || ch.busy || ch.writing) return;
    if (ch.pin) {
      if (location.hash === ch.pin.hash) return;
      ch.pin = null;
    } // 从「我的」点开的那一段：人还在这一页就一直是它，换了页再跟着页走
    const page = context();
    const key = page ? page.k + ':' + page.id : '';
    if (ch.dropped) {
      if (key && key !== ch.pageKey) ch.dropped = false;
      else {
        ch.pageKey = key;
        if (ch.ctx) {
          ch.ctx = null;
          ch.turns = [];
        }
        if (!ch.conv || ch.conv.key !== '') loadConv(null);
        else if (on('#chat')) renderChat();
        return;
      } // 还在原来那一页上：接着不带，问整个资料库
    }
    if (ch.pageKey === key && ch.ctx?.k === 'item') return;
    ch.pageKey = key;
    const c = page;
    const ck = c ? c.k + ':' + c.id : '';
    if (ch.loadedKey !== ck) chatLoad(c);
    else ch.ctx = c;
  }
  function syncNav() {
    $$('#spaces [data-c]').forEach((b) => b.setAttribute('aria-pressed', String(open === b.dataset.c)));
    const t = $('#nav-tasks');
    if (t) t.textContent = V.active.length ? '任务 · 进行中' : '任务';
  }

  // ── 搜索 ────────────────────────────────
  function buildIndex() {
    const ix = { pages: [], items: [], cards: [], topics: [], studio: [] };
    ix.pages = [
      { t: '首页 · 今日简报', meta: '页面', k: '首页 简报 继续 星图', go: 'home' },
      { t: '探索 › 简报', meta: '页面', k: '跟上 往期 最新一期 每天扫描', href: '#/exp/briefs' },
      { t: '探索 › 值得看', meta: '页面', k: '没看过 值得读 7 天 30 天', href: '#/exp/worth' },
      { t: '探索 › 按领域', meta: '页面', k: '领域 索引 进了什么', href: '#/exp/topics' },
      {
        t: '探索 › 漫游',
        meta: '页面',
        k: '走走 地形 地图 地貌 入口 知识索引 3D 漂流 wander stroll',
        href: '#/exp/wander',
      },
      { t: '漫游', meta: '地形图', k: '地貌 镜头 随风 卡片 足迹', href: '#/exp/wander' },
      { t: '课题', meta: '页面', k: '列表 新建 快速研究 归档', href: '#/topics' },
      { t: '资料库 › 资料', meta: '页面', k: '条目 搜索 筛选', href: '#/lib/items' },
      { t: '资料库 › 知识树', meta: '页面', k: '树 分支 卡片 案例', href: '#/lib/tree' },
      { t: '资料库 › 我的', meta: '页面', k: '星标 看过 足迹 笔记 对话', href: '#/lib/mine' },
      { t: '成果 › 成稿', meta: '页面', k: '成稿 导入', href: '#/studio/docs' },
      { t: '成果 › 报告', meta: '页面', k: '报告 研究', href: '#/studio/reports' },
      { t: '成果 › 演示', meta: '页面', k: '演示 幻灯片 页面', href: '#/studio/decks' },
      { t: '成果 › 回顾', meta: '页面', k: '回顾 一段时间', href: '#/studio/review' },
      { t: '任务面板', meta: '操作', k: '任务 扫描 进行中 重试 失败 待处理', panel: '#tasks' },
      { t: '对话', meta: '操作', k: '问 对话 上下文', panel: '#chat' },
      { t: '偏好设置', meta: '操作', k: '设置 关注 扫描 信息源 领域 模型 数据 token', href: '#/settings/focus' },
      {
        t: '偏好设置 › 关注',
        meta: '页面',
        k: '关注的公司 关注点 排序 权重 半衰期 探索比例 时间范围',
        href: '#/settings/focus',
      },
      {
        t: '偏好设置 › 每日扫描',
        meta: '页面',
        k: '自动扫描 几点 门槛 检索源 提供方 星 引用',
        href: '#/settings/scan',
      },
      { t: '偏好设置 › 信息源与订阅', meta: '页面', k: '订阅源 rss 加 检查 拉 停用 删除', href: '#/settings/feeds' },
      { t: '偏好设置 › 领域管理', meta: '页面', k: '领域 改名 退役 恢复 合并', href: '#/settings/fields' },
      { t: '偏好设置 › 模型与接口', meta: '页面', k: '模型 接口 测试连接 模型列表', href: '#/settings/model' },
      { t: '偏好设置 › 数据', meta: '页面', k: 'token 按日 备份 示例数据', href: '#/settings/data' },
      { t: '快速研究…', meta: '操作', k: '快速研究 问一句', quick: true },
      { t: '新建课题', meta: '操作', k: '新建 课题 立项', form: 'new' },
      { t: '导入一篇成稿', meta: '操作', k: '导入 成稿 地址', imp: true },
      { t: '切换亮纸 / 暗纸', meta: '操作', k: '暗纸 亮纸 主题', theme: true },
    ];
    L.ITEMS.forEach((it) =>
      ix.items.push({
        t: it.title || '',
        meta: [it.source_name, (it.analysis && it.analysis.summary) || ''].join(' '),
        href: '#/lib/item/' + it.id,
      })
    );
    L.TREE.forEach((r) => {
      if (r.n.kind !== 'card') return;
      const c = D.cards[r.n.id];
      const pts = c ? c.facets.flatMap((f) => f.points.map((p) => p.text)) : [];
      ix.cards.push({ t: r.n.name, meta: pts.join(' '), href: '#/lib/card/' + r.n.id });
    });
    ((H.topics && H.topics.list) || []).forEach((t) =>
      ix.topics.push({
        t: t.q,
        meta:
          t.status === 'archived'
            ? '课题 · 已归档'
            : t.version
              ? `课题 · 研究现状第 ${t.version.number} 版`
              : '课题 · 还没有研究现状',
        href: '#/topics/' + t.id,
      })
    );
    D.reports.forEach((r) => ix.studio.push({ t: r.question, meta: '报告', href: '#/studio/report/' + r.id }));
    D.decks.forEach((k) => ix.studio.push({ t: k.title, meta: '演示', href: '#/studio/deck/' + k.id }));
    D.docs.forEach((d) => {
      const tx = TEXT[d.id];
      ix.studio.push({ t: d.title, meta: '成稿 · ' + d.edition, href: '#/studio/doc/' + d.id });
      if (tx)
        tx.sections.forEach((s, i) => {
          if (s.t && s.no)
            ix.studio.push({
              t: `${s.no} ${s.t.replace(/`/g, '')}`,
              meta: d.title.replace('怎么做好评测-', '') + ' 的成稿小节' + (s.pts ? ` · ${s.pts} 条知识点` : ''),
              href: '#/studio/doc/' + d.id + '/' + encodeURIComponent(s.no),
            });
        });
    });
    V.idx = ix;
    return ix;
  }
  function search(q) {
    const ix = V.idx || buildIndex();
    q = q.trim().toLowerCase();
    if (!q) return [];
    const terms = q.split(/\s+/).filter(Boolean);
    const hit = (r) => {
      const t = (r.t + ' ' + (r.k || '') + ' ' + (r.meta || '')).toLowerCase();
      if (!terms.every((w) => t.includes(w))) return 0;
      const ttl = r.t.toLowerCase();
      return ttl.startsWith(q) ? 3 : ttl.includes(q) ? 2 : 1;
    };
    const GN = { pages: '页面和操作', items: '资料', cards: '卡片和知识点', topics: '课题', studio: '成果' };
    // 标题对得上的组排前面（页面和操作永远第一）
    return ['pages', 'items', 'cards', 'topics', 'studio']
      .map((g) => ({
        g,
        label: GN[g],
        best: 0,
        rows: ix[g]
          .map((r) => [hit(r), r])
          .filter((x) => x[0])
          .sort((a, b) => b[0] - a[0] || (a[1].t || '').length - (b[1].t || '').length)
          .slice(0, g === 'pages' ? 5 : 6)
          .map((x) => {
            return x[1];
          }),
      }))
      .filter((x) => x.rows.length)
      .map((x) => {
        const g = ix[x.g];
        const rows = x.rows.map((r) => hit(r));
        x.best = Math.max(...rows);
        return x;
      })
      .sort((a, b) => (a.g === 'pages' ? -1 : b.g === 'pages' ? 1 : b.best - a.best));
  }
  const rowHTML = (r, i) =>
    `<li><button class="pr${r.fast ? ' fast' : ''}${i === V.sel ? ' cur' : ''}" data-ri="${i}"><span class="pt">${esc(r.t)}</span><span class="pm mono">${esc(r.meta || '')}</span></button></li>`;
  function renderPalette() {
    if (open !== '#palette') return;
    const groups = search(V.q),
      flat = [];
    const pagesAll = (V.idx || buildIndex()).pages; // 没打字时分两组：页面、操作
    (V.q.trim()
      ? groups
      : [
          { label: '页面', rows: pagesAll.filter((r) => r.meta === '页面') },
          { label: '操作', rows: pagesAll.filter((r) => r.meta !== '页面') },
        ]
    ).forEach((g) => g.rows.forEach((r) => flat.push(r)));
    if (V.q.trim()) flat.push({ fast: true, t: '快速研究：' + V.q.trim(), meta: '问一句，到课题页发起' });
    V.rows = flat;
    if (V.sel >= flat.length) V.sel = Math.max(0, flat.length - 1);
    // 只更新结果，保留输入法组合文字、光标和选区。
    const first = !$('#pal-q');
    if (first)
      $('#palette .cbody').innerHTML =
        `<div class="pin"><input id="pal-q" type="text" placeholder="搜索资料、课题或页面" autocomplete="off" spellcheck="false" aria-label="搜索"><span class="pcount mono" aria-live="polite"></span></div>
      <ol class="prows"></ol><div class="pfoot mono"><span>↑ ↓ 选择</span><span>回车 打开</span><span>Esc 关闭</span></div>`;
    $('#palette .pcount').textContent = V.q.trim() ? `${flat.length - 1} 条` : '页面和操作';
    const rows = $('#palette .prows');
    rows.innerHTML = V.q.trim()
      ? groups
          .map((g) => `<li class="pg">${g.label}</li>${g.rows.map((r) => rowHTML(r, flat.indexOf(r))).join('')}`)
          .join('') + rowHTML(flat[flat.length - 1], flat.length - 1)
      : flat.map(rowHTML).join('');
    rows.scrollTop = 0;
    if (!first) return;
    const inp = $('#pal-q');
    inp.value = V.q;
    const query = (e) => {
      if (e.isComposing || V.q === inp.value) return;
      V.q = inp.value;
      V.sel = 0;
      renderPalette();
    };
    inp.addEventListener('compositionend', query);
    inp.addEventListener('input', query);
    inp.addEventListener('keydown', (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const n = V.rows.length;
        if (!n) return;
        V.sel = (V.sel + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
        $$('#palette .pr').forEach((b) => b.classList.toggle('cur', +b.dataset.ri === V.sel));
        const c = $(`#palette .pr[data-ri="${V.sel}"]`);
        if (c) c.scrollIntoView({ block: 'nearest' });
      } else if (e.key === 'Enter') {
        e.preventDefault();
        const r = V.rows[V.sel];
        if (r) openRow(r);
      }
    });
  }
  function openRow(r) {
    hide();
    if (r.fast) {
      goQuick(V.q.trim());
      return;
    }
    if (r.panel) {
      show(r.panel);
      return;
    }
    if (r.quick) {
      goQuick('');
      return;
    }
    if (r.form) {
      H.topics.openForm('new');
      return;
    }
    if (r.imp) {
      to('#/studio/docs');
      setTimeout(() => {
        const b = $('[data-import]');
        if (b) b.click();
      }, 420);
      return;
    }
    if (r.theme) {
      const t = S.theme === 'dark' ? 'light' : 'dark';
      if (H.setTheme) H.setTheme(t, true);
      else {
        S.theme = t;
        document.documentElement.dataset.theme = t;
      }
      toast(t === 'dark' ? '暗纸。' : '亮纸。');
      return;
    }
    if (r.go === 'home') {
      leaveSettings();
      $('#spaces [data-go="home"]').click();
      return;
    }
    to(r.href);
  }
  // 从这里去别处：原来是哪个空间记进历史，阅读层的「回到刚才」才认得来处
  function to(hash) {
    const from = location.hash || '';
    const isSpace = (h) => /^#\/(lib|exp|topics|studio)\//.test(h);
    leaveSettings();
    location.hash = hash;
    if (isSpace(from) && isSpace(hash) && hash !== from)
      history.replaceState({ libBack: { hash: from, label: fromLabel(from), any: true } }, '');
  }
  // 来处叫什么：读的人看到「← 回到值得看」比「回到刚才」清楚
  function fromLabel(h) {
    if (h === '#/exp/wander/list') return '回到漫游';
    const o = [
      ['#/lib/items', '回到资料'],
      ['#/lib/tree', '回到知识树'],
      ['#/lib/mine', '回到我的'],
      ['#/lib/card', '回到那张卡'],
      ['#/exp/wander', '回到漫游'],
      ['#/exp/briefs', '回到简报'],
      ['#/exp/worth', '回到值得看'],
      ['#/exp/topics', '回到按领域'],
      ['#/exp/issue', '回到那一期'],
      ['#/exp/', '回到探索'],
      ['#/topics', '回到课题'],
      ['#/studio/doc', '回到成稿'],
      ['#/studio/report', '回到报告'],
      ['#/studio/deck', '回到演示'],
      ['#/studio/review', '回到回顾'],
      ['#/studio/docs', '回到成稿'],
      ['#/studio/', '回到成果'],
    ];
    const hit = o.find(([p]) => h.startsWith(p));
    return hit ? hit[1] : '回到刚才';
  }
  // 搜索面板的「快速研究」：课题列表上开着表单，问题先填好。列表是接口读出来再画的，所以交给 topics.js 开表单
  function goQuick(q) {
    hide();
    leaveSettings();
    H.topics.openForm('quick', q || '');
  }

  // ── 任务 ────────────────────────────────
  // 进行中的来自 /system/status（面板开着、或者有任务在跟的时候每 4 秒问一次）；跟着的那一次的步骤来自 /runs/{id}/events（先整份读，再每 1.5 秒带着 after 问新的）
  const runsOf = (day) => C.runs.filter((r) => d10(r.started) === day);
  const days = () => [...new Set(C.runs.map((r) => d10(r.started)))];
  const dur = (r) => {
    if (!r.started || !r.finished) return '';
    const s = (new Date(r.finished.replace(' ', 'T')) - new Date(r.started.replace(' ', 'T'))) / 1000;
    return s >= 60
      ? `${Math.floor(s / 60)} 分 ${String(Math.round(s % 60)).padStart(2, '0')} 秒`
      : `${Math.round(s)} 秒`;
  };
  const OPEN = (st) => st === 'queued' || st === 'running';
  // 那一次扫描写下了什么：事件记录读过了看「完成」那一条，没读过用运行记录里的摘要
  const briefOf = (r) => {
    const e = (C.events[r.id] || []).find((x) => x[0] === 'done');
    return e ? e[1].replace(/^扫描完成：/, '').replace(/。$/, '') : (r.digest || '').replace(/。$/, '');
  };
  function runLine(r) {
    let link = '';
    if (r.status === 'completed')
      link = D.issues_all.some((i) => i.id === r.id)
        ? `<a href="#/exp/issue/${r.id}" data-cto="1">简报 →</a>`
        : D.reports.some((x) => x.id === r.id)
          ? `<a href="#/studio/report/${r.id}" data-cto="1">报告 →</a>`
          : r.type === 'radar'
            ? '<a href="#/exp/briefs" data-cto="1">看往期 →</a>'
            : r.type === 'slide'
              ? '<a href="#/studio/decks" data-cto="1">演示 →</a>'
              : '';
    const acts =
      r.status === 'failed' && !V.ignored.has(r.id)
        ? `<span class="tacts mono">${retriable(r) ? `<button data-retry="${r.id}">重试</button>` : ''}<button data-ignore="${r.id}">忽略</button></span>`
        : `<span class="tacts mono">${link}</span>`;
    const extra =
      r.status === 'failed'
        ? `<span class="re mono">${esc(r.err)}</span>`
        : r.status === 'completed' && r.type === 'radar'
          ? `<span class="re mono">${r.searches != null ? `${r.searches} 次检索，读了 ${r.reads} 篇` : ''}${briefOf(r) ? `${r.searches != null ? '；' : ''}${esc(briefOf(r))}` : ''}</span>`
          : '';
    return `<li class="rl ${r.status}${r.status === 'failed' && V.ignored.has(r.id) ? ' ignored' : ''}"><span class="rt mono">${hm(r.started)}</span><span class="rk">${TYPE[r.type] || r.type}${r.scope ? ' · ' + (SCOPE[r.scope] || r.scope) : ''}${r.depth === 'quick' ? ' · 快速' : ''}</span><span class="rq">${esc(short(r.q || (r.type === 'slide' ? '做成演示' : ''), 48))}</span><span class="rs mono">${STATUS[r.status] || r.status}${dur(r) ? ' · ' + dur(r) : ''}${r.tt ? ' · ' + nf(r.tt) + ' token' : ''}</span>${acts}${extra}</li>`;
  }
  // ── 跟着一次运行 ─────────────────────────
  // followRun：别的模块排上一次任务后叫它（paths.js 的研究、深挖）。刚排上的那一次任务的名单里还没有，先问一次 /runs/{id} 拿它是什么；
  // 面板开在那一次上，步骤活着更新（pollEvents），它结束以后重读任务的名单（refreshAfter → H.LZ.refreshRuns，各页的 runsChanged 被叫到）
  const liveRow = (id) => V.active.find((a) => a.id === id) || C.runs.find((x) => x.id === id) || V.seen[id] || {};
  function followRun(id) {
    if (!id) return;
    if (V.run && V.run !== id) {
      clearTimeout(V.pollE);
      V.pollE = 0;
    } // 换跟别的了，前一次不再问
    V.run = id;
    V.tab = 'run';
    V.evs[id] = V.evs[id] || { rows: [], seq: 0, status: '', error: '', at: '' };
    if (!C.runs.some((x) => x.id === id))
      API.get('/runs/' + id).then(
        (d) => {
          V.seen[id] = {
            id,
            type: d.type,
            scope: d.scope,
            depth: d.depth,
            q: d.question,
            status: d.status,
            started: local(d.started_at || d.created_at),
            trigger: d.trigger,
            tt: d.total_tokens,
            topic: d.topic_id || '',
          };
          if (on('#tasks')) renderTasks();
        },
        () => {}
      );
    show('#tasks');
    startStatus();
    pollEvents(id);
  }
  function idle() {
    const last = C.runs.find((r) => r.type === 'radar' && r.status === 'completed');
    return `<div class="run idle"><p class="cnote mono">现在没有在跑的。${last ? `最近一次完成的扫描是 ${md(last.started)} ${hm(last.started)}，跑了 ${dur(last)}${last.tt ? `，${nf(last.tt)} token` : ''}。` : ''}</p><div class="acts"><button class="btn ghost" data-tab="todo">看待处理</button></div></div>`;
  }
  const TRIGGER = {
    scheduled: '按日程',
    manual: '手动',
    catchup: '补做',
    api: '接口',
    scheduler: '按日程',
    dig: '深挖之后',
    report: '报告之后',
    weekly: '每周',
  };
  // 跟着的那一次：标题、步骤、进度。步骤没到以前写一行正在读
  function runBlock(id) {
    const a = liveRow(id),
      e = V.evs[id] || { rows: [], seq: 0, status: '', error: '' };
    const rows = e.rows,
      ns = rows.filter((x) => x[0] === 'search').length,
      nr = rows.filter((x) => x[0] === 'read').length,
      nw = rows.filter((x) => x[0] === 'warn' || x[0] === 'error').length;
    const st = e.status || a.status || 'running';
    const label = TYPE[a.type] || a.type || '任务';
    const where = a.scope ? `${SCOPE[a.scope] || a.scope}${label}` : label;
    const started = a.started || (a.started_at ? local(a.started_at) : '');
    const head = rows.find((x) => x[0] === 'status');
    const end = !OPEN(st),
      failed = st === 'failed',
      ok = st === 'completed';
    const acts = end
      ? `<div class="acts">${ok ? `<a class="btn acc" href="${doneHref(a)}" data-cto="1">${doneLabel(a)} →</a>` : ''}${failed && retriable(a) ? `<button class="btn acc" data-retry="${a.id}">重试</button>` : ''}<button class="btn ghost" data-run-clear="1">知道了</button></div>`
      : V.confirmCancel
        ? `<p class="cnote mono">确定取消这一次？做到一半的就不算了。</p><div class="acts"><button class="btn acc" data-cancel-yes="1">确定取消</button><button class="btn ghost" data-cancel-no="1">先不</button></div>`
        : `<div class="acts"><button class="btn ghost" data-run-hide="1">收起来，在顶栏看</button>${st === 'queued' ? '' : '<button class="btn ghost" data-run-cancel="1">取消</button>'}</div>`;
    const tt = a.tt || 0;
    return `<div class="run ${end ? 'done' : ''}"><div class="k mono"><span>${STATUS[st] || esc(st)}</span><span class="en">${end ? 'done' : 'running'}</span><span>${esc(where)}${a.depth === 'quick' ? ' · 快速' : a.depth === 'deep' ? ' · 深入' : ''}</span><span>${started ? md(started) + ' ' + hm(started) : ''}${a.trigger ? ' · ' + (TRIGGER[a.trigger] || esc(a.trigger)) : ''}</span></div>
      <h3 class="rq display">${esc(head ? head[1].replace(/^(开始扫描|开始研究|开始)：/, '') : a.q || a.question || '')}</h3>
      <div class="rnums mono"><span>检索 ${ns}</span><span>读取 ${nr}</span>${nw ? `<span>没读成 ${nw}</span>` : ''}<span>步骤 ${rows.length}</span>${end && tt ? `<span>${nf(tt)} token</span>` : ''}</div>
      ${end ? '' : '<div class="rprog ind"><i></i></div>'}
      ${failed ? `<p class="rtx mono">没成：${esc(e.error || a.error || a.err || '原因接口没有给')}。</p>` : ''}
      ${ok ? `<p class="rtx">${esc(endLine(a, { ns, nr }))}</p>` : ''}
      <ol class="rlog">${rows
        .slice(-9)
        .map((x) => `<li class="${x[0]}"><span class="mono">${hm(x[2])}</span>${esc(short(x[1], 120))}</li>`)
        .join('')}</ol>
      ${!rows.length && !end ? `<p class="boot mono">正在读这一步…</p>` : ''}${acts}</div>`;
  }
  // 完成了去哪看：研究的报告、扫描那一期、演示；课题上的研究现状回课题页
  const doneHref = (a) =>
    a.type === 'research'
      ? `#/studio/report/${a.id}`
      : a.type === 'radar'
        ? `#/exp/issue/${a.id}`
        : a.type === 'import'
          ? '#/studio/docs'
          : a.type === 'review'
            ? '#/studio/review'
            : a.type === 'synthesis' && a.topic
              ? `#/topics/${a.topic}`
              : '#/studio/decks';
  const doneLabel = (a) =>
    a.type === 'research'
      ? '看报告'
      : a.type === 'radar'
        ? '看那一期简报'
        : a.type === 'import'
          ? '去成稿看'
          : a.type === 'review'
            ? '去看回顾'
            : a.type === 'synthesis'
              ? '去课题页'
              : '看演示';
  // 结束了那一句：扫描写检索了几次、读了几篇；研究写报告写好了；研究现状写第几版；别的只写完成
  const endLine = (a, c) => {
    const t = TYPE[a.type] || a.type || '任务';
    if (a.type === 'radar') {
      const b = briefOf(a);
      return `${t}完成。${c.ns} 次检索，读了 ${c.nr} 篇${b ? `。${b}` : ''}。`;
    }
    if (a.type === 'research') return `${t}完成，报告写好了。`;
    if (a.type === 'synthesis') return `${t}写好了，在课题页的研究现状里。`;
    return `${t}完成。`;
  };

  // 进行中那一栏：进行中的每一次都列出来。跟着的那一次带步骤，别的只带一行「看这一次」。跟的那一次刚结束（名单里已经是完成或失败）也留在这里，让人看到结果
  function runTab() {
    const followed = V.active.find((a) => a.id === V.run);
    const row = V.run ? C.runs.find((x) => x.id === V.run) : null;
    const parts = [];
    if (followed || (V.run && !row && !ended.has(V.run))) parts.push(runBlock(V.run)); // 状态名单还没到的时候也先画着那一次
    V.active
      .filter((a) => a.id !== V.run)
      .forEach((a) =>
        parts.push(
          `<div class="run other"><div class="k mono"><span>${STATUS[a.status] || a.status}</span><span class="en">running</span><span>${esc(TYPE[a.type] || a.type)}${a.scope ? ' · ' + (SCOPE[a.scope] || a.scope) : ''}</span><span>${hm(local(a.started_at || a.created_at))}</span></div><h3 class="rq display">${esc(short(a.question || '', 60))}</h3><p class="cnote mono">${a.last_event ? esc(short(a.last_event.message, 100)) : '排队中，还没开始'}</p><div class="acts"><button class="btn ghost" data-follow="${a.id}">看这一次 →</button></div></div>`
        )
      );
    if (!followed && row && !OPEN(row.status) && V.evs[V.run]) parts.push(runBlock(V.run)); // 刚结束的那一次
    return parts.length ? parts.join('') : idle();
  }
  function renderTasks() {
    const nTodo = todo().length;
    const tabs = [
      ['run', '进行中', V.active.length],
      ['today', '今天的扫描'],
      ['week', '最近 7 天'],
      ['todo', '待处理', nTodo],
    ];
    let body = '';
    if (V.tab === 'run') body = runTab();
    if (V.tab === 'today')
      body = `<p class="cnote mono">今天是 ${md(TODAY)}。这一天跑了 ${runsOf(TODAY).length} 次。</p><ol class="rlist">${runsOf(TODAY).map(runLine).join('')}</ol>`;
    if (V.tab === 'week')
      body = days()
        .slice(0, 7)
        .map(
          (d, i) =>
            `<h3 class="cday"><span>${md(d)}</span><span class="mono">${d === TODAY ? '今天 · ' : i === 1 ? '昨天 · ' : ''}${runsOf(d).length} 次，失败 ${runsOf(d).filter((x) => x.status === 'failed').length}</span></h3><ol class="rlist">${runsOf(d).map(runLine).join('')}</ol>`
        )
        .join('');
    if (V.tab === 'todo') body = todoHTML();
    $('#tasks .cbody').innerHTML =
      `<nav class="lib-switch ttabs" aria-label="任务的四类">${tabs.map(([k, l, n]) => `<button class="${V.tab === k ? 'cur' : ''}" data-tab="${k}"${V.tab === k ? ' aria-current="page"' : ''}>${l}${n ? `<i>${n}</i>` : ''}</button>`).join('')}</nav>${body}`;
    syncNav();
  }
  // ── 轮询 ────────────────────────────────
  // 状态：/system/status 的 active_runs 就是进行中的名单。面板开着、或者有任务在跟，每 4 秒问一次。
  // 有任务从排队或进行中变成了别的（status 里不见了，或者事件接口说它结束了），重读一遍任务的名单（refreshAfter，一次结束只做一遍）
  const ended = new Set(); // 这次打开里已经重读过名单的运行
  async function pollStatus() {
    const before = V.active.map((a) => a.id);
    try {
      const r = await API.get('/system/status');
      V.sys = r;
      V.active = (r.active_runs || []).slice();
      for (const id of before)
        if (!V.active.some((a) => a.id === id)) {
          if (V.run === id) await pollEvents(id, true);
          else await refreshAfter(id);
        } // 有一次不见了：跟着的那一次先把最后几步读回来；别的那一次直接重读名单
      if (on('#tasks')) renderTasks();
    } catch (e) {
      if (on('#tasks')) taskErr(e);
    }
    syncNav();
  }
  const followedOpen = () =>
    !!V.run && !ended.has(V.run) && (OPEN((V.evs[V.run] || {}).status) || !V.evs[V.run].status); // 刚排上、步骤还没读到的时候也当它在跑
  function startStatus() {
    clearInterval(V.pollS);
    V.pollS = setInterval(pollStatus, 4000);
    pollStatus();
  }
  function stopStatus() {
    clearInterval(V.pollS);
    V.pollS = 0;
    if (followedOpen()) V.pollS = setInterval(pollStatus, 4000);
  } // 面板收起了还在跟一次：状态接着问，顶栏的标记才对
  // 跟着的那一次的步骤：/runs/{id}/events?after=序号，第一次整份读，之后每 1.5 秒只问新的
  async function pollEvents(id, once) {
    const e = V.evs[id];
    if (!e) return;
    try {
      const r = await API.get(`/runs/${id}/events`, { after: e.seq });
      const fresh = (r.events || []).filter((x) => x.seq > e.seq); // 第一次 after 是 0，整份都来，带着序号
      fresh.forEach((x) => e.rows.push([x.kind, x.message, local(x.created_at)]));
      if (fresh.length) e.seq = fresh[fresh.length - 1].seq;
      e.status = r.status;
      e.error = r.error || '';
      e.at = nowHM();
      if (on('#tasks')) renderTasks();
      if (!OPEN(r.status)) {
        await refreshAfter(id);
        return;
      }
    } catch (err) {
      if (on('#tasks')) taskErr(err);
    }
    if (!once) {
      clearTimeout(V.pollE);
      V.pollE = setTimeout(() => pollEvents(id, false), 1500);
    }
  }
  // 一次结束了：读一遍任务的名单（新的报告进成果，各页的 runsChanged 被叫到），面板重画，顶栏的标记跟着变。失败也写一行，不吞。
  // 名单没读出来时也让课题页重读它自己那一份（课题页看着任务的 watch 在 topics.js，这里不加第二个轮询）
  async function refreshAfter(id) {
    if (ended.has(id)) return;
    ended.add(id);
    clearTimeout(V.pollE);
    V.pollE = 0;
    let failed = false;
    try {
      await LZ.refreshRuns();
    } catch (err) {
      failed = true;
      if (on('#tasks')) taskErr(err);
    }
    if (failed && H.topics && typeof H.topics.runsChanged === 'function') H.topics.runsChanged();
    // 导入成稿跑完了：成稿的名单换一遍，成果页重画
    const a = (C.runs || []).find((x) => x.id === id) || V.seen[id];
    if (a && a.type === 'import' && a.status === 'completed')
      API.get('/kb/docs').then(
        (r) => {
          D.docs.splice(0, D.docs.length, ...(r.docs || []));
          if (H.studio && H.studio.docsChanged) H.studio.docsChanged();
        },
        () => {}
      );
    if (on('#tasks')) renderTasks();
    syncNav();
  }
  const taskErr = (err) => {
    const b = $('#tasks .cbody');
    if (!b) return;
    const old = b.querySelector('.cerr');
    if (old) old.remove();
    b.insertAdjacentHTML('beforeend', H.errLine(err, false).replace('class="boot', 'class="boot cerr'));
  };
  // 别的模块叫的：任务的名单换了（refreshRuns 之后）。从全局重读，面板开着就重画
  function runsChanged() {
    V.prefs = C.prefs;
    if (on('#tasks')) renderTasks();
  }

  // 待处理：失败的扫描、读不到的订阅源、还没定的整理建议。只有你能定的
  function todo() {
    const out = [];
    C.runs
      .filter((r) => r.status === 'failed' && !V.ignored.has(r.id))
      .forEach((r) =>
        out.push({
          k: 'run',
          id: r.id,
          type: r.type,
          scope: r.scope,
          at: r.started,
          title: `${TYPE[r.type] || r.type}「${short(r.q, 30)}」${md(r.started)} ${hm(r.started)} 失败`,
          why: r.err,
          what: '要忽略还是重试',
        })
      );
    C.feeds
      .filter((f) => f.status === 'error' && f.enabled)
      .forEach((f) =>
        out.push({
          k: 'feed',
          id: f.id,
          at: f.fetched,
          title: `订阅源「${f.name}」读不到`,
          why: f.error,
          what: '要订正地址还是先停用',
        })
      );
    (D.tree.proposals || []).forEach((p) =>
      out.push({
        k: 'proposal',
        id: p.id,
        at: p.created_at ? local(p.created_at) : '',
        title: esc(p.title),
        why: p.why || '',
        what: 'AI 提的整理建议',
        kind: p.kind,
      })
    );
    return out.sort((a, b) => (b.at || '').localeCompare(a.at || ''));
  }
  function todoHTML() {
    const list = todo(),
      recent = C.proposals.recent || [];
    const applied = recent.length ? `机器自动应用了 ${recent.length} 条整理建议。` : '';
    return `<p class="cnote mono">只有你能定的 ${list.length} 件事。${applied}</p>
      <ol class="tlist tl">${list.map((x) => `<li class="trow ttodo ${x.k}" data-todo="${x.id}"><div class="tq display">${x.k === 'proposal' ? x.title : esc(x.title)}</div><div class="tm mono"><span>${esc(x.what)}${x.kind ? ' · ' + ({ merge: '合并', split: '拆分', rename: '改名', remove: '移除' }[x.kind] || x.kind) : ''}</span></div><ul class="thead"><li>${esc(x.why)}</li></ul><div class="tacts mono">${x.k === 'run' ? `<button data-ignore="${x.id}">忽略</button>${retriable(x) ? `<button data-retry="${x.id}">重试</button>` : ''}` : x.k === 'feed' ? `<button data-fixfeed="${x.id}">${newUrl(x.id) ? '改成错误里给的新地址' : '订正地址'} →</button><button data-feedoff="${x.id}">先停用</button>` : `<button data-apply="${x.id}">应用</button><button data-dismiss="${x.id}">放下</button>`}</div></li>`).join('') || '<li class="empty">没有要你定的事。</li>'}</ol>
      <h3 class="cday"><span>已经应用过的</span><span class="mono">${recent.length} 条</span></h3>
      <ol class="rlist">${recent.map((p) => `<li class="rl slim"><span class="rt mono">${hm(p.at)} ${d10(p.at)}</span><span class="rq">${esc(p.t)}</span><span class="rs mono">${{ merge: '合并', split: '拆分', rename: '改名', remove: '移除' }[p.k] || esc(p.k)}</span></li>`).join('') || '<li class="empty">还没有应用过整理建议。</li>'}</ol>`;
  }
  // 「订阅地址已移动到 https://…，请在偏好设置里更新」里把新地址取出来；只有路径的就接在原地址上
  function newUrl(id) {
    const f = C.feeds.find((x) => x.id === id);
    if (!f) return '';
    const m = /https?:\/\/[^\s，。、]+/.exec(f.error || '');
    if (m) return m[0];
    const r = /移动到 (\/[^\s，。、]+)/.exec(f.error || '');
    if (r) {
      try {
        return new URL(r[1], f.url).href;
      } catch (e) {
        return '';
      }
    }
    return '';
  }

  // ── 对话 ────────────────────────────────
  // 带着一条资料：讲解（/items/{id}/explainer）和问答（/items/{id}/tutor/messages）都是真的，接口同步等模型，可能要几分钟；
  // 模型连不上时接口回 502，这里写一行原因和「再试一次」。
  // 不带资料（问整个资料库）或带着一张卡：/conversations，读这一类里最近的一段对话，没有就新开一段；也都同步等模型。
  function context() {
    const h = location.hash || '';
    let m;
    if ((m = h.match(/^#\/lib\/item\/([a-zA-Z0-9_-]+)/))) {
      const it = L.ITEMS.find((i) => i.id === m[1]) || D.items[m[1]];
      return it
        ? { k: 'item', id: it.id, label: short(it.title, 34) }
        : D.item_index[m[1]]
          ? { k: 'item', id: m[1], label: short(D.item_index[m[1]].title, 34) }
          : null;
    }
    if ((m = h.match(/^#\/lib\/card\/([a-zA-Z0-9_-]+)/))) {
      const r = L.TREE.find((x) => x.n.id === m[1] && x.n.kind === 'card');
      return r ? { k: 'card', id: m[1], label: short(r.n.name, 34) } : null;
    }
    if ((m = h.match(/^#\/studio\/report\/([a-zA-Z0-9_-]+)/))) {
      const r = D.reports.find((x) => x.id === m[1]);
      return r ? { k: 'report', id: m[1], label: short(r.question, 34) } : null;
    }
    if ((m = h.match(/^#\/studio\/doc\/([a-zA-Z0-9_-]+)/))) {
      const d = D.docs.find((x) => x.id === m[1]);
      return d ? { k: 'doc', id: m[1], label: short(d.title, 34) } : null;
    }
    const tl = (H.topics && H.topics.list) || [];
    if ((m = h.match(/^#\/topics\/([a-zA-Z0-9_-]+)/))) {
      const t = tl.find((x) => x.id === m[1]);
      return t ? { k: 'topic', id: t.id, label: short(t.q, 34) } : null;
    } // 课题的编号是大写的 ULID
    return null;
  }
  const CTX = { item: '资料', card: '卡', report: '报告', doc: '成稿', topic: '课题' };
  // 还没问过时的一句话；输入框里的提示
  const EMPTY_NOTE = {
    '': '不带资料，直接问。回答来自知识树和资料库，带着出处。',
    card: '这张卡还没有问过。问一句，回答先从这张卡知道的说起。',
    topic: '这个课题还没有问过。问一句，回答先从研究现状和它的证据说起。',
    report: '这份报告还没有问过。问一句，回答先从报告说起。',
    doc: '这篇成稿还没有问过。问一句，回答先从成稿说起。',
  };
  const ASK_HINT = {
    '': '问一句整个资料库，回答带着出处',
    card: '问这张卡什么，回答带着出处',
    topic: '问这个课题什么，回答带着出处',
    report: '问这份报告什么，回答带着出处',
    doc: '问这篇成稿什么，回答带着出处',
  };
  // 在资料索引内选择，不提交检索词，也不自动发问。
  function bindSourcePicker() {
    const field = $('#choose-source'),
      list = $('#chat .source-picks');
    function update() {
      const q = field.value.trim().toLowerCase();
      const matches = L.ITEMS.filter(
        (it) => !q || [it.title, it.source_name, it.publisher_name].join(' ').toLowerCase().includes(q)
      ).slice(0, 7);
      list.innerHTML =
        matches
          .map(
            (it, i) =>
              `<button type="button" data-pick="${i}"><i>${String(i + 1).padStart(2, '0')}</i><span>${esc(it.title || '无标题')}<small>${esc(it.source_name || it.publisher_name || '')}</small></span></button>`
          )
          .join('') || '<p class="cnote">没有找到资料，试试其他关键词。</p>';
      list.onclick = (e) => {
        const btn = e.target.closest('[data-pick]');
        if (!btn) return;
        const it = matches[+btn.dataset.pick],
          ch = V.chat;
        ch.ctx = { k: 'item', id: it.id, label: short(it.title || '无标题', 34) };
        ch.dropped = false;
        chatLoad(ch.ctx);
        renderChat();
        $('#chat-in').focus();
      };
    }
    field.addEventListener('input', update);
    field.addEventListener('keydown', (e) => {
      if (!e.isComposing && e.key === 'Enter') list.querySelector('button')?.click();
    });
    update();
  }
  // 引用表：讲解和回答的 citations 是 [{n, title, url, …}]，也认 markdown 末尾「参考来源：」里的 [n]
  const citeRows = (cs) =>
    (cs || [])
      .map((c) => (typeof c === 'object' ? c : { title: '', url: String(c) }))
      .filter((c) => c && (c.url || c.title));
  const citeNo = (c, i) => c.n ?? c.number ?? i + 1; // 接口的引用号在 n 里
  const citeList = (cs) => {
    const rows = citeRows(cs);
    return rows.length
      ? `<div class="csources mono"><span>来源</span>${rows.map((c, i) => (c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noopener">[${citeNo(c, i)}] ${esc(short(c.title || c.url, 48))} ↗</a>` : `<span>[${citeNo(c, i)}] ${esc(short(c.title, 48))}</span>`)).join('')}</div>`
      : '';
  };

  // 轻量的 markdown：标题、列表、粗体、行内代码、链接、[n] 引用号。讲解和回答是模型写的 markdown
  function mdLite(src, cites) {
    src = String(src || '').replace(/\n+参考来源：\s*\n(?:- \[\d+\][^\n]*\n?)*\s*$/, ''); // 模型末尾那串「参考来源」和引用表重复，来源在下面一行画
    const byNo = new Map((cites || []).map((c, i) => [citeNo(c, i), c])); // 引用号 → 那一条来源（号码在 n 里，不一定从 1 连着）
    const inline = (s) =>
      esc(s)
        .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
        .replace(/\[(\d+)\]/g, (m, n) =>
          byNo.has(+n) && byNo.get(+n).url
            ? `<a class="cite" href="${esc(byNo.get(+n).url)}" target="_blank" rel="noopener" title="${esc(short(byNo.get(+n).title, 60))}">${n}</a>`
            : `<span class="cite">${n}</span>`
        );
    const out = [];
    let items = [],
      para = [];
    const flushP = () => {
      if (para.length) {
        out.push(`<p>${inline(para.join(' '))}</p>`);
        para = [];
      }
    };
    const flushL = () => {
      if (items.length) {
        out.push(`<ul>${items.map((x) => `<li>${inline(x)}</li>`).join('')}</ul>`);
        items = [];
      }
    };
    for (const raw of String(src || '').split('\n')) {
      const t = raw.trim();
      if (!t) {
        flushP();
        flushL();
        continue;
      }
      let m;
      if ((m = t.match(/^(#{1,4})\s+(.*)$/))) {
        flushP();
        flushL();
        out.push(`<p class="mono m chead-line"><b>${inline(m[2])}</b></p>`);
        continue;
      }
      if ((m = t.match(/^(?:[-*•]|\d+\.)\s+(.*)$/))) {
        flushP();
        items.push(m[1]);
        continue;
      }
      if (t.startsWith('>')) {
        flushP();
        flushL();
        out.push(`<p class="cnote mono">${inline(t.replace(/^>\s?/, ''))}</p>`);
        continue;
      } // 引用块：模型用它写「材料依据说明」，按小字写
      para.push(t);
    }
    flushP();
    flushL();
    return out.join('');
  }
  // 对话里的一行错：写明是哪一步没成，带「再试一次」（retry 是再做一遍的那段代码）
  const chatErr = (what, msg) =>
    `<p class="boot mono err">${esc(what)}：${esc(msg)}。<a href="#" data-chat-retry="1">再试一次</a></p>`;
  // 换了上下文（或者第一次带着一条资料打开）：读这条资料存过的对话和讲解。读到了栏还开着就重画
  function chatLoad(c) {
    const ch = V.chat;
    ch.loaded = '';
    ch.turns = [];
    ch.exForce = false;
    ch.ex = undefined;
    ch.exErr = '';
    ch.tErr = '';
    ch.writeFail = '';
    ch.fail = '';
    ch.pending = '';
    ch.busy = false;
    ch.picking = false;
    ch.ctx = c;
    ch.loadedKey = c ? c.k + ':' + c.id : '';
    if (!c || c.k !== 'item') return loadConv(c);
    const id = c.id;
    ch.loaded = 'loading';
    return Promise.all([
      API.get(`/items/${id}/tutor/messages`).then(
        (r) => ({ ok: true, msgs: r.messages || [] }),
        (e) => ({ ok: false, e })
      ),
      API.get(`/items/${id}/explainer`).then(
        (r) => ({ ok: true, ex: r.explainer || null }),
        (e) => ({ ok: false, e })
      ),
    ]).then(([t, x]) => {
      if (ch.ctx?.k !== 'item' || ch.ctx.id !== id) return; // 人已经换到别的资料上了
      ch.loaded = 'done';
      ch.tErr = t.ok ? '' : why(t.e);
      ch.turns = t.ok ? t.msgs : [];
      ch.exErr = x.ok ? '' : why(x.e);
      ch.ex = x.ok ? x.ex : undefined;
      if (on('#chat')) {
        renderChat();
        const cb = $('#chat .cbody');
        cb.scrollTop = cb.scrollHeight;
      }
    });
  }
  // 不带资料（问整个资料库）或带着一张卡：读这一类里最近的一段对话（/conversations/current），没有就是空的，问第一句时再开
  function loadConv(c) {
    const ch = V.chat,
      key = c ? c.k + ':' + c.id : '',
      q = c ? `?context_type=${c.k}&context_id=${encodeURIComponent(c.id)}` : '';
    ch.fail = '';
    ch.failQ = '';
    ch.pending = '';
    ch.picking = false;
    ch.conv = { key, id: null, title: '', turns: [], loaded: 'loading', err: '' };
    return API.get(`/conversations/current${q}`).then(
      (r) => {
        if (!ch.conv || ch.conv.key !== key) return; // 人已经换到别的上下文了
        ch.conv.id = r.conversation ? r.conversation.id : null;
        ch.conv.title = r.conversation ? r.conversation.title : '';
        ch.conv.turns = r.messages || [];
        ch.conv.loaded = 'done';
        if (on('#chat')) {
          renderChat();
          const cb = $('#chat .cbody');
          cb.scrollTop = cb.scrollHeight;
        }
      },
      (e) => {
        if (!ch.conv || ch.conv.key !== key) return;
        ch.conv.loaded = 'done';
        ch.conv.err = why(e);
        if (on('#chat')) renderChat();
      }
    );
  }
  // 一轮存过的对话：用户的一句话，模型的一段回答，带它的引用
  // 一段回答说完，下面有「沉淀一句」：答案里的段落和条目拿来挑，带着这一条资料作证据（paths.js 的 sink）
  const turnHTML = (m, i) =>
    m.role === 'user'
      ? `<div class="cm you"><div class="who mono">你</div><div class="ct">${esc(m.content)}</div></div>`
      : `<div class="cm ai"><div class="who mono">答</div><div class="ct rtext chat-text">${mdLite(m.content, citeRows(m.citations))}</div>${citeList(m.citations)}${H.paths && H.paths.sink ? `<div class="cacts mono"><button class="linkish" data-sink-chat="${i}">沉淀一句</button></div>` : ''}</div>`;
  function renderChat() {
    if (open !== '#chat') return;
    const ch = V.chat,
      c = ch.ctx,
      item = c && c.k === 'item';
    const cv = ch.conv || { turns: [], loaded: '', err: '' }; // 不带资料、带着一张卡的对话；带着资料时用的是 ch.turns
    let body = '';
    if (!item) {
      const parts = [];
      if (cv.err) parts.push(chatErr('对话没读出来', cv.err));
      cv.turns.forEach((m, i) => parts.push(turnHTML(m, i)));
      if (!ch.busy && !ch.fail && cv.turns.length && cv.turns[cv.turns.length - 1].role === 'user')
        parts.push('<p class="cnote mono">这一句上次没有答上来，可以再问一遍。</p>');
      if (ch.pending)
        parts.push(
          `<div class="cm you"><div class="who mono">你</div><div class="ct">${esc(ch.pending)}</div></div><div class="cm ai thinking"><div class="who mono">答</div><div class="ct"><p class="boot mono">正在查知识树和资料库，可能要几分钟…</p></div></div>`
        );
      if (ch.fail)
        parts.push(
          `<div class="cm ai"><div class="who mono">答</div><div class="ct">${chatErr('没答上来', ch.fail)}</div></div>`
        );
      if (cv.loaded === 'loading' && !parts.length) parts.push('<p class="boot mono">正在读对话…</p>');
      if (cv.loaded === 'done' && !parts.length) parts.push(`<p class="cnote mono">${EMPTY_NOTE[c ? c.k : '']}</p>`);
      // 带上一篇资料再问是可选的：点开才有搜索框
      parts.push(
        `<div class="cacts mono">${ch.picking ? '' : '<button class="linkish" data-chat-pick="1">带上一篇资料再问</button>'}</div><div id="chat-pick"${ch.picking ? '' : ' hidden'}><label class="source-label display" for="choose-source">选一篇资料，带着它问</label><input type="search" id="choose-source" placeholder="搜索标题、作者或来源" autocomplete="off"><div class="source-picks"></div></div>`
      );
      body = parts.join('');
    } else {
      const parts = [];
      // 讲解
      if (ch.exErr)
        parts.push(
          `<div class="cm ai"><div class="who mono">讲解</div><div class="ct">${chatErr('讲解没读出来', ch.exErr)}</div></div>`
        );
      else if (ch.ex === null)
        parts.push(
          `<div class="cm ai"><div class="who mono">讲解</div><div class="ct"><p>这一条还没有讲解。</p>${ch.writing ? '<p class="boot mono">正在写讲解，要等模型，可能一分钟…</p>' : ch.writeFail ? chatErr('讲解没写成', ch.writeFail) : ''}<div class="cacts mono">${ch.writing ? '' : '<button class="linkish" data-chat-explain="1">写一份讲解</button>'}</div></div></div>`
        );
      else if (ch.ex)
        parts.push(
          `<div class="cm ai"><div class="who mono">讲解 · ${hm(local(ch.ex.created_at))} ${md(local(ch.ex.created_at))}${ch.ex.basis === 'snippet' ? ' · 只读到摘要' : ''}${ch.ex.generated_by === 'demo' ? ' · 演示模式写的' : ''}</div>${ch.writing ? '<div class="ct"><p class="boot mono">正在重写讲解，要等模型，可能一分钟…</p></div>' : ch.writeFail ? `<div class="ct">${chatErr('重写没成', ch.writeFail)}</div><div class="ct rtext chat-text">${mdLite(ch.ex.markdown, citeRows(ch.ex.citations))}</div>` : `<div class="ct rtext chat-text">${mdLite(ch.ex.markdown, citeRows(ch.ex.citations))}</div>`}${citeList(ch.ex.citations)}<div class="cacts mono"><button class="linkish" data-chat-rewrite="1"${ch.writing || ch.busy ? ' disabled' : ''}>重写讲解</button></div></div>`
        );
      // 存过的问答
      if (ch.tErr) parts.push(chatErr('这条资料的对话没读出来', ch.tErr));
      ch.turns.forEach((m, i) => parts.push(turnHTML(m, i)));
      if (!ch.busy && !ch.fail && ch.turns.length && ch.turns[ch.turns.length - 1].role === 'user')
        parts.push('<p class="cnote mono">这一句上次没有答上来，可以再问一遍。</p>');
      // 正在等的那一句
      if (ch.pending)
        parts.push(
          `<div class="cm you"><div class="who mono">你</div><div class="ct">${esc(ch.pending)}</div></div><div class="cm ai thinking"><div class="who mono">答</div><div class="ct"><p class="boot mono">正在想，带着这条资料查知识库，可能要几分钟…</p></div></div>`
        );
      if (ch.fail)
        parts.push(
          `<div class="cm ai"><div class="who mono">答</div><div class="ct">${chatErr('没答上来', ch.fail)}</div></div>`
        );
      if (ch.loaded === 'loading' && !parts.length) parts.push('<p class="boot mono">正在读这条资料的对话…</p>');
      if (ch.loaded === 'done' && !ch.turns.length && !ch.ex && !ch.pending && !ch.fail)
        parts.push('<p class="cnote mono">这条资料还没有问过。问一句，回答会带着出处。</p>');
      body = parts.join('');
    }
    const busy = !!(ch.busy || ch.writing),
      waiting = !item && cv.loaded !== 'done'; // 对话还没读出来时先不能问
    $('#chat-form').hidden = false;
    $('#chat .ctx').hidden = false;
    $('#chat .ctx').innerHTML =
      item || c
        ? `<span class="lb">上下文</span><span class="tag mono">[ ${CTX[c.k]} ]</span><span class="ttl">${esc(c.label)}</span>${item ? '' : cv.turns.length ? '<button class="linkish" data-conv-new="1">新对话</button>' : ''}<button class="cx" data-ctx-drop="1" aria-label="去掉上下文">×</button>`
        : `<span class="lb">上下文</span><span class="tag mono none">[ 不带 ]</span><span class="ttl sub">问整个资料库</span>${cv.turns.length ? '<button class="linkish" data-conv-new="1">新对话</button>' : ''}`;
    $('#chat .cbody').innerHTML = body;
    const f = $('#chat-in'),
      b = $('[data-chat-send]');
    if (f) {
      f.disabled = busy || waiting;
      f.placeholder = busy
        ? '正在等回答…'
        : waiting
          ? '正在读对话…'
          : item
            ? '问这一条什么，回答带着出处'
            : ASK_HINT[c ? c.k : ''];
    }
    if (b) {
      b.disabled = busy || waiting;
      b.textContent = busy ? '等着' : '问';
    }
    if (!item) bindSourcePicker();
    const dx = $('[data-ctx-drop]');
    if (dx) dx.disabled = busy;
    const cb = $('#chat .cbody');
    cb.scrollTop = ch.picking ? 0 : cb.scrollHeight;
  }
  // 「再试一次」：哪一步没成就再做哪一步。回答没答上来重发那一句；讲解没写成再写；没读出来再读
  function retryChat() {
    const ch = V.chat;
    if (ch.busy || ch.writing) return;
    if (ch.fail) {
      const v = ch.failQ;
      ch.fail = '';
      ch.failQ = '';
      if (v) sendChat(v);
      return;
    }
    if (ch.writeFail) {
      ch.writeFail = '';
      ch.exForce = !!ch.ex;
      writeExplain();
      return;
    }
    ch.exErr = '';
    ch.tErr = '';
    chatLoad(ch.ctx);
  }
  // 「写一份讲解」：POST /items/{id}/explainer，接口同步等模型。等的时候写一行；没写成写原因和再试一次
  async function writeExplain() {
    const ch = V.chat,
      c = ch.ctx;
    if (!c || c.k !== 'item' || ch.writing || ch.busy) return;
    ch.writing = true;
    ch.exErr = '';
    ch.writeFail = '';
    renderChat();
    try {
      const r = await API.send('POST', `/items/${c.id}/explainer${ch.exForce ? '?force=1' : ''}`, {
        force: !!ch.exForce,
      });
      ch.ex = r.explainer || null;
      ch.exForce = false;
      ch.writing = false;
      renderChat();
      if (ch.ex) {
        H.paths.done('讲解写好了，在对话栏里。', null);
        const cb = $('#chat .cbody');
        cb.scrollTop = cb.scrollHeight;
      }
    } catch (e) {
      ch.writing = false;
      ch.writeFail = why(e);
      renderChat();
    }
  }
  // 「问」：带着资料 POST /items/{id}/tutor/messages；不带资料或带着一张卡 POST /conversations/{id}/messages，没有对话先开一段。
  // 接口同步跑一圈（查知识库、读页），可能几分钟。等的时候输入框不能再发
  async function sendChat(text) {
    const inp = $('#chat-in');
    const v = text || (inp.value || '').trim();
    const ch = V.chat;
    if (!v) {
      toast('先写一句要问的。');
      return;
    }
    if (ch.busy || ch.writing) return;
    const c = ch.ctx,
      item = c && c.k === 'item';
    if (!item && (!ch.conv || ch.conv.loaded !== 'done')) {
      toast('对话还没读出来，等一下再问。');
      return;
    }
    inp.value = '';
    ch.busy = true;
    ch.pending = v;
    ch.fail = '';
    ch.failQ = v;
    renderChat();
    const turns = item ? ch.turns : ch.conv.turns;
    try {
      if (item) {
        const r = await API.send('POST', `/items/${c.id}/tutor/messages`, { content: v });
        turns.push({ role: 'user', content: v, citations: [] });
        if (r && r.message) turns.push(r.message);
      } else {
        if (!ch.conv.id) {
          const m = await API.send('POST', '/conversations', {
            context_type: c ? c.k : null,
            context_id: c ? c.id : null,
          });
          ch.conv.id = m.conversation.id;
        }
        const r = await API.send('POST', `/conversations/${ch.conv.id}/messages`, { content: v });
        turns.push({ role: 'user', content: v, citations: [] });
        if (r && r.message) turns.push(r.message);
      }
    } catch (e) {
      ch.fail = why(e);
      turns.push({ role: 'user', content: v, citations: [] });
    } // 接口把这句话存下了（再打开还在），回答没有
    ch.busy = false;
    ch.pending = '';
    renderChat();
  }
  // 「让 AI 解读」：打开对话栏带着这一条；还没有讲解就直接写一份（writeExplain），有过的就给人看
  function explain(itemId) {
    const it = L.ITEMS.find((x) => x.id === itemId) || D.item_index[itemId] || D.items[itemId];
    V.chat = V.chat || { ctx: null, dropped: false, msgs: [], busy: false, turns: [] };
    V.chat.ctx = { k: 'item', id: itemId, label: short((it && it.title) || itemId, 34) };
    V.chat.dropped = false;
    V.chat.pageKey = 'item:' + itemId;
    Promise.resolve(chatLoad(V.chat.ctx)).then(() => {
      if (V.chat.ctx && V.chat.ctx.id === itemId && V.chat.ex === null && !V.chat.exErr) writeExplain();
    });
    show('#chat');
  }

  // 「我的 › 对话」：按需读谈过的对话（GET /conversations），一行一段。点一条回到它：上下文按那段对话的来，钉在这一页上（pin），换了页再跟着页走
  function conversationsHTML() {
    const hostId = 'mine-talks-' + ++talkSeq;
    const row = (t) =>
      `<li class="row"><a href="#/lib/mine" data-conv-open="${esc(t.id)}"><span class="src mono">[ ${esc(CTX[t.context_type] || '')} ] ${esc(short(t.context_label || '', 26))}</span><span class="ti">${esc(t.title || '')}</span><span class="mks mono">${t.n} 句 · ${esc(fmtMD(t.updated_at))}</span></a></li>`;
    API.get('/conversations').then(
      (r) => {
        const el = document.getElementById(hostId);
        if (!el) return;
        const rows = (r && r.conversations) || [];
        el.innerHTML = rows.length
          ? `<ul class="mine wide talks">${rows.map(row).join('')}</ul>`
          : '<p class="empty">还没有对话。任何页面点顶栏「对话」就能问。</p>';
      },
      (e) => {
        const el = document.getElementById(hostId);
        if (el) el.innerHTML = `<p class="empty">对话没读出来：${esc(e && e.message ? e.message : e)}。</p>`;
      }
    );
    return `<div id="${hostId}"><p class="boot mono">正在读对话…</p></div>`;
  }
  let talkSeq = 0;
  function openConversation(id) {
    const ch = (V.chat = V.chat || { ctx: null, dropped: false, msgs: [], busy: false, turns: [] });
    ch.pin = { hash: location.hash, id };
    API.get(`/conversations/${encodeURIComponent(id)}/messages`).then(
      (r) => {
        if (!ch.pin || ch.pin.id !== id) return;
        const t = r.conversation || {};
        ch.ctx = t.context_type
          ? { k: t.context_type, id: t.context_id, label: short(t.context_label || t.context_type, 34) }
          : null;
        ch.conv = { key: 'pin:' + id, id, title: t.title || '', turns: r.messages || [], loaded: 'done', err: '' };
        ch.fail = '';
        ch.failQ = '';
        ch.pending = '';
        ch.picking = false;
        ch.dropped = false;
        const page = context();
        ch.pageKey = page ? page.k + ':' + page.id : '';
        ch.loadedKey = 'pin:' + id;
        if (open === '#chat') renderChat();
        else show('#chat');
      },
      (e) => {
        ch.pin = null;
        toast(`对话没读出来：${e && e.message ? e.message : e}`);
      }
    );
  }
  document.addEventListener(
    'click',
    (e) => {
      const el = e.target.closest('[data-conv-open]');
      if (!el) return;
      e.preventDefault();
      e.stopPropagation();
      openConversation(el.dataset.convOpen);
    },
    true
  ); // 捕获阶段先接住自己的那一个
  // ── 偏好设置 ──────────────────────────────
  // 每个控件改了就存（PUT /preferences，只带它改的那几个键），接口回整份偏好，原地把 C.prefs 换掉，页眉写「已保存 HH:MM」；没存上写接口的原因，值退回原来的
  const SECS = [
    ['focus', '关注'],
    ['scan', '每日扫描'],
    ['feeds', '信息源与订阅'],
    ['fields', '领域管理'],
    ['model', '模型与接口'],
    ['data', '数据'],
  ];
  function enterSettings() {
    if (S.view === 'stroll') H.leaveStroll();
    if (S.view === 'home' && !document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    ['#stroll', '#topic', '#library', '#explore', '#topics', '#studio'].forEach((s) => {
      const el = $(s);
      if (el) el.hidden = true;
    });
    S.view = 'settings';
    document.body.dataset.view = 'settings';
    $('#settings').hidden = false;
    document.body.classList.add('locked');
  }
  function leaveSettings() {
    if ($('#settings').hidden) return;
    $('#settings').hidden = true;
    if (S.view !== 'settings') return; // 别的空间已经接手了视图，这里只收起这一页
    if ((location.hash || '').startsWith('#/settings'))
      history.replaceState(null, '', location.pathname + location.search);
    S.view = 'home';
    document.body.dataset.view = 'home';
    document.body.classList.remove('locked');
    window.scrollTo(0, S.scrollY || 0);
    H.afterLeave();
  }
  function routeSettings() {
    const h = location.hash || '';
    if (!h.startsWith('#/settings')) {
      leaveSettings();
      return;
    }
    const sec = h.split('/')[2] || 'focus';
    if (!SECS.some((s) => s[0] === sec)) {
      location.hash = '#/settings/focus';
      return;
    }
    enterSettings();
    renderSettings(sec);
    H.navShow(true);
  }
  const stp = (key, v) =>
    `<span class="pv mono"><button data-num="${key}|-1" aria-label="少">−</button><b>${v}</b><button data-num="${key}|1" aria-label="多">+</button></span>`;
  const row = (l, v, d) => `<div class="prow"><span class="pl">${l}</span>${v}<span class="pd">${d || ''}</span></div>`;
  // ── 存偏好 ─────────────────────────────
  // patch 只带改了的键。before 是改以前的值，没存上退回去。存的时候控件不能点（saving 里记着）
  async function savePref(patch, before) {
    const keys = Object.keys(patch);
    keys.forEach((k) => {
      V.saving[k] = true;
    });
    V.savedAt = '';
    V.saveErr = '';
    renderSettings(V.sec);
    try {
      const r = await API.send('PUT', '/preferences', patch);
      const p = r.preferences || {};
      C.prefs = Object.assign({}, p);
      delete C.prefs.seeded_feeds;
      C.prefs._updated_at = r.updated_at || C.prefs._updated_at;
      V.prefs = C.prefs;
      V.savedAt = nowHM();
      if (r.settled && Object.values(r.settled).some((n) => n))
        V.savedNote = `，${Object.values(r.settled).reduce((a, b) => a + b, 0)} 条资料按新门槛重判了`;
      else V.savedNote = '';
    } catch (e) {
      V.saveErr = why(e);
      if (before) Object.assign(V.prefs, before);
    }
    keys.forEach((k) => {
      delete V.saving[k];
    });
    if (!$('#settings').hidden) renderSettings(V.sec);
  }
  const head =
    () => `<div class="lib-top in"><h1 class="lib-h">偏好设置</h1></div><nav class="lib-switch in d1" aria-label="设置的六节">${SECS.map(([k, l]) => `<a href="#/settings/${k}" class="${k === V.sec ? 'cur' : ''}"${k === V.sec ? ' aria-current="page"' : ''}>${l}</a>`).join('')}</nav>
      <div class="lib-meta mono in d2">${V.saveErr ? `<span class="err">没存上：${esc(V.saveErr)}${V.prefs._updated_at ? `。还是 ${savedWhen()} 存的那份` : ''}</span>` : V.savedAt ? `已保存 ${V.savedAt}${esc(V.savedNote || '')}` : V.prefs._updated_at ? `上次保存 ${savedWhen()}` : '还没存过'}</div>`;
  const PROVS = [
    ['tavily', '网页搜索'],
    ['zhipu_search', '智谱搜索'],
    ['arxiv', 'arXiv'],
    ['github', 'GitHub'],
    ['huggingface', 'Hugging Face'],
    ['hackernews', 'Hacker News'],
    ['feeds', '订阅源'],
    ['wechat', '公众号与官网'],
  ];
  const savedWhen = () => {
    const t = local(V.prefs._updated_at);
    return `${md(t)} ${hm(t)}`;
  }; // 接口给的是 UTC，换成人钟上的
  const provLabel = (k) =>
    (V.meta && V.meta.provider_labels && V.meta.provider_labels[k]) || (PROVS.find((x) => x[0] === k) || [k, k])[1];
  const provOn = (k) => (V.prefs.enabled_providers || []).includes(k);
  function renderSettings(sec) {
    V.sec = sec;
    const p = (V.prefs = C.prefs);
    const B = {
      focus:
        () => `<h3 class="lib-sec"><span>关注的公司和项目</span><span class="en">tracked · ${(p.tracked_entities || []).length}</span></h3>
        <div class="chips edit">${(p.tracked_entities || []).map((t) => `<span class="chip on">${esc(t)}<button data-untrack="${esc(t)}" aria-label="不再关注 ${esc(t)}">×</button></span>`).join('')}</div>
        <form class="addf" data-addform="track"><input class="lib-q" name="v" placeholder="加一个公司或项目" aria-label="加一个关注" autocomplete="off"><button class="btn ghost">加</button></form>
        <h3 class="lib-sec"><span>关注点</span><span class="en">focus · 知识树上的领域，选了的东西在扫描和排序里优先</span></h3>
        <div class="chips edit">${D.topics
          .filter((t) => t.status === 'active')
          .map(
            (t) =>
              `<button class="chip ${(p.focus_topic_ids || []).includes(t.id) ? 'on' : ''}" data-focus="${t.id}" aria-pressed="${(p.focus_topic_ids || []).includes(t.id)}" title="${esc(t.name_en || '')}">${esc(t.name)}</button>`
          )
          .join('')}${(p.focus_topic_ids || [])
          .filter((id) => !D.topics.some((t) => t.id === id))
          .map(
            (id) =>
              `<span class="chip on mono">${esc(short(id, 10))}<button data-unfocus="${esc(id)}" aria-label="去掉">×</button></span>`
          )
          .join('')}</div>
        <h3 class="lib-sec"><span>排序</span><span class="en">weights · half-life · exploration</span></h3>
        <div class="prows">${Object.entries(p.weights || {})
          .map(([k, v]) =>
            row(
              { technical: '技术价值', popularity: '热度', relevance: '相关', recency: '新鲜度' }[k] || k,
              stp('w|' + k, v),
              {
                technical: '官方、有方法、有数据的排前面',
                popularity: '社区热度，权重最低，免得只追热点',
                relevance: '和关注的公司、关注点对得上的',
                recency: `半衰期 ${p.half_life_days} 天：过了这么多天，新鲜度减半`,
              }[k]
            )
          )
          .join('')}
        ${row('半衰期', stp('h|half_life_days', p.half_life_days) + '', '天。过了这么多天，一条资料的新鲜度减半')}
        ${row('探索比例', stp('e|exploration_ratio', Math.round((p.exploration_ratio || 0) * 100) + '%'), '每次扫描里留多少给关注之外的东西')}
        ${row(
          '默认时间范围',
          `<span class="pv"><span class="opts">${[
            ['week', '最近一周'],
            ['month', '最近一月'],
            ['quarter', '最近三月'],
            ['all', '不限'],
          ]
            .map(
              ([k, l]) =>
                `<button data-opt="default_time_range|${k}" class="${p.default_time_range === k ? 'cur' : ''}" aria-pressed="${p.default_time_range === k}">${l}</button>`
            )
            .join('')}</span></span>`,
          '扫描和快速研究默认看多久'
        )}</div>`,
      scan: () => `<h3 class="lib-sec"><span>每天</span><span class="en">daily scan</span></h3>
        <div class="prows">${row('自动扫描', `<span class="pv"><button class="sw" data-toggle="auto_scan" aria-pressed="${!!p.auto_scan}"${V.saving.auto_scan ? ' disabled' : ''}>${V.saving.auto_scan ? '存着…' : p.auto_scan ? '开' : '关'}</button></span>`, '到点自己跑，简报写好了等你')}
        ${row('几点前做完', `<span class="pv"><span class="opts">${['06:00', '06:30', '07:00', '07:30', '08:00', '08:30', '09:00'].map((t) => `<button data-opt="daily_scan_by|${t}" class="${p.daily_scan_by === t ? 'cur' : ''}" aria-pressed="${p.daily_scan_by === t}"${V.saving.daily_scan_by ? ' disabled' : ''}>${t}</button>`).join('')}</span></span>`, `提前 ${(V.meta && V.meta.scan_lead_minutes) || 30} 分钟开始。机器睡着错过了，醒来那一下补做`)}
        ${row('每次最多收', stp('i|max_items_per_scan', p.max_items_per_scan) + '', '条。超过的留在「待分析」')}</div>
        <h3 class="lib-sec"><span>门槛</span><span class="en">thresholds · 改了会把已有的仓库和论文重判一遍</span></h3>
        <div class="prows">${row('仓库至少多少星', stp('r|repo_min_stars', p.repo_min_stars) + '', 'GitHub 上少于这个星的仓库不进库')}${row('论文至少多少引用', stp('c|paper_min_citations', p.paper_min_citations) + '', '引用少于此的论文不进库')}</div>
        <h3 class="lib-sec"><span>检索源</span><span class="en">providers · ${(p.enabled_providers || []).length} / ${PROVS.length} 开</span></h3>
        <div class="chips edit">${PROVS.map(([k]) => `<button class="chip ${provOn(k) ? 'on' : ''}" data-prov="${k}" aria-pressed="${provOn(k)}"${V.saving.enabled_providers ? ' disabled' : ''}>${provLabel(k)}</button>`).join('')}</div>
        <h3 class="lib-sec"><span>扫描问题</span><span class="en">presets · ${C.presets.length}</span></h3>
        <ol class="rlist presets">${C.presets.map((r) => `<li class="rl slim"><span class="rk">${SCOPE[r.scope] || r.scope}</span><span class="rq">${esc(r.label)}</span><span class="rs">${esc(r.question)}</span></li>`).join('')}</ol>
        <div class="acts lib-acts"></div>`,
      feeds: () => {
        const bad = C.feeds.filter((f) => f.status === 'error'),
          seed = C.feeds.every((f) => f.origin === 'seed');
        return `<div class="lib-meta mono" style="padding:0">${C.feeds.length} 个订阅源${seed ? '，都是起始自带的' : ''}${bad.length ? `，${bad.length} 个读不到` : ''}。大厂官方的 ${D.authors.length} 家另有一张表，这里不列。加一个、停用、改名、删除都是当时就存的。</div>
        <form class="addf wide" data-addfeed="1"><input class="lib-q" name="url" placeholder="加一个订阅源：RSS 或者 Atom 的地址" aria-label="订阅源的地址" autocomplete="off" spellcheck="false"><input class="lib-q small" name="name" placeholder="名字（可以不填）" aria-label="订阅源的名字" autocomplete="off"><button class="btn ghost">加</button></form>
        <div class="acts lib-acts"><button class="btn ghost" data-feeds-check="1"${V.feedBusy ? ' disabled' : ''}>检查所有源</button><button class="btn ghost" data-feeds-poll="1"${V.feedBusy ? ' disabled' : ''}>现在拉一次</button><span class="mono m">${V.feedMsg || ''}</span></div>
        <ol class="feeds">${C.feeds
          .slice()
          .sort((a, b) => (a.status === 'error' ? 0 : 1) - (b.status === 'error' ? 0 : 1))
          .map((f) => {
            const off = !f.enabled;
            return `<li class="feed ${f.status}${off ? ' off' : ''}" data-feed="${f.id}"><span class="fn">${esc(f.name)}</span><a class="fu mono" href="${esc(f.url)}" target="_blank" rel="noopener">${esc(short(f.url, 64))} ↗</a><span class="fs mono">${off ? '已停用' : f.status === 'ok' ? '正常 · 上次 ' + md(f.fetched) + ' ' + hm(f.fetched) : '读不到'}</span>${f.status === 'error' ? `<span class="fe mono">${esc(String(f.error || '').replace(/[，,。；;]?\s*请在偏好设置里更新[。.]?/, ''))}</span>` : ''}<span class="tacts mono"><button data-feed-toggle="${f.id}">${off ? '恢复' : '停用'}</button><button data-feed-rename="${f.id}">改名</button>${f.status === 'error' && newUrl(f.id) ? `<button data-fixfeed="${f.id}">改成新地址</button>` : ''}<button data-feed-del="${f.id}">删除</button></span>${V.rename === f.id ? `<form class="addf rename" data-renameform="${f.id}"><input class="lib-q small" name="name" value="${esc(f.name)}" aria-label="新的名字" autocomplete="off"><button class="btn ghost">存</button><button class="btn ghost" type="button" data-rename-x="1">先不</button></form>` : ''}</li>`;
          })
          .join('')}</ol>`;
      },
      fields: () => {
        const q = V.topicQ.trim().toLowerCase();
        const all = C.topics;
        const list = all.filter((t) => !q || (t.name + ' ' + (t.en || '') + ' ' + t.desc).toLowerCase().includes(q));
        const by = Object.fromEntries(all.map((t) => [t.id, t]));
        const cnt = (s) => all.filter((t) => t.status === s).length;
        const K = { merge: '合并', split: '拆分', rename: '改名', remove: '移除', fold: '折进去' };
        return `<div class="lib-meta mono" style="padding:0">${all.length} 个领域，在用 ${cnt('active')}${cnt('proposed') ? `，AI 提的 ${cnt('proposed')} 个待定` : ''}${cnt('archived') ? `，退役 ${cnt('archived')}` : ''}。改名、退役、恢复都是当时就存的。</div>
        <div class="lib-tools in d2"><input class="lib-q" id="tq" type="search" placeholder="找一个领域" value="${esc(V.topicQ)}" aria-label="找一个领域"></div>
        <ol class="fields">${
          list
            .map((t) => {
              const s = t.status;
              const acts = [];
              if (s === 'proposed') {
                acts.push(
                  `<button data-field="${t.id}|active">保留</button><button data-field="${t.id}|archived">不要</button>`
                );
              } else if (s === 'active') {
                acts.push(`<button data-field="${t.id}|archived">退役</button>`);
              } else {
                acts.push(`<button data-field="${t.id}|active">恢复</button>`);
              }
              acts.push(
                `<button data-field-rename="${t.id}">改名</button>`,
                `<button data-field-merge="${t.id}">合并到…</button>`
              );
              return `<li class="field ${s}${t.parent ? ' sub' : ''}" data-topic="${t.id}"><span class="fn display">${esc(t.name)}</span>${t.parent && by[t.parent] ? `<span class="fp mono">在「${esc(short(by[t.parent].name, 16))}」下</span>` : ''}<span class="fs mono">${{ active: '在用', proposed: 'AI 提的，待定', archived: '退役' }[s] || esc(s)}${t.origin === 'seed' ? ' · 自带' : ''}</span><span class="tacts mono">${acts.join('')}</span><span class="fd">${esc(t.desc || '')}</span>${V.fieldForm && V.fieldForm.id === t.id ? fieldForm(t, all) : ''}</li>`;
            })
            .join('') || '<li class="empty">没有这样的领域。</li>'
        }</ol>
        <form class="addf" data-addtopic="1"><input class="lib-q" name="name" placeholder="新领域的名字" aria-label="新领域的名字" autocomplete="off"><button class="btn ghost">建一个领域</button></form>`;
      },
      model: () => {
        const st = V.sys || D.status || {};
        const llm = st.llm || {};
        const search = st.search || [];
        const today = C.calls.filter((c) => c[0] === TODAY);
        const ck = V.check;
        return `<div class="prows">${row('模型', `<span class="pv mono">${esc(llm.model || '接口没给')}</span>`, `接口 ${esc(llm.provider || '')}，${llm.mode === 'live' ? '真调用' : llm.mode === 'demo' ? '演示模式，不调模型' : esc(llm.mode || '')}`)}${row('地址', `<span class="pv mono small">${esc(llm.base_url || '')}</span>`, '')}${row('密钥', '<span class="pv mono">在 .env 里，页面不显示</span>', '')}${row('今天', `<span class="pv mono">${today.reduce((a, c) => a + c[3], 0)} 次调用 · ${nf(today.reduce((a, c) => a + c[4], 0))} token</span>`, [...new Set(today.map((c) => c[1]))].map((k) => KINDS[k] || k).join('、'))}</div>
        <h3 class="lib-sec"><span>检索源</span><span class="en">search · 接口说哪些配好了</span></h3>
        <ol class="rlist">${search.map((s) => `<li class="rl slim prov"><span class="rt mono">${s.configured ? '配了' : '没配'}</span><span class="rq">${esc(s.label)}</span><span class="rs mono">${s.requires_key ? '要密钥' : '免密钥'}${s.health && s.health.last_error ? ' · ' + esc(short(s.health.last_error, 60)) : ''}</span></li>`).join('') || '<li class="empty">接口没给检索源的状态。</li>'}</ol>
        <h3 class="lib-sec"><span>模型列表</span><span class="en">models · /system/models</span></h3>
        ${V.modelsErr ? `<p class="boot mono err">没读到：${esc(V.modelsErr)}。</p>` : V.models ? `<ol class="rlist">${V.models.map((m) => `<li class="rl slim"><span class="rt mono">${esc(m.id || '')}</span><span class="rq">${esc(m.name || m.id || '')}</span><span class="rs mono">${esc(m.owned_by || '')}</span></li>`).join('') || '<li class="empty">接口回了一个空的列表。</li>'}</ol>` : '<p class="boot mono">正在读模型列表…</p>'}
        <div class="acts lib-acts"><button class="btn ghost" data-test-conn="1"${ck === 'running' ? ' disabled' : ''}>${ck === 'running' ? '正在测…' : '测试连接'}</button><button class="btn ghost" data-models="1">重读模型列表</button></div>
        ${ck && ck !== 'running' ? `<div class="prow ${ck.ok ? '' : 'fail'}"><span class="pl">${ck.at}</span><span class="pv mono">${ck.ok ? '通了' : '没通'}</span><span class="pd">${ck.ok ? `模型 ${esc(ck.llm || '')} 答了一次` : esc(ck.err || '')}${ck.search ? `。检索源 ${ck.search.ok} 个通，${ck.search.bad} 个没通` : ''}</span></div>` : ''}
        ${ck && ck !== 'running' && ck.searchRows ? `<ol class="rlist">${ck.searchRows.map((s) => `<li class="rl slim prov"><span class="rt mono">${s.ok ? '通' : '没通'}</span><span class="rq">${esc(provLabel(s.name))}</span><span class="rs mono">${s.ok ? (s.count != null ? s.count + ' 条' : '') : esc(s.error || '')}</span></li>`).join('')}</ol>` : ''}`;
      },
      data: () => {
        const by = {};
        C.calls.forEach((c) => {
          by[c[0]] = by[c[0]] || { n: 0, t: 0, k: {} };
          by[c[0]].n += c[3];
          by[c[0]].t += c[4];
          by[c[0]].k[c[1]] = (by[c[0]].k[c[1]] || 0) + c[4];
        });
        const ds = Object.keys(by).sort().reverse();
        const max = Math.max(...ds.map((d) => by[d].t), 1);
        return `<h3 class="lib-sec"><span>token 按日</span><span class="en">有调用的 ${ds.length} 天 · 共 ${nf(ds.reduce((a, d) => a + by[d].t, 0))}</span></h3>
        <ol class="tk">${
          ds
            .map(
              (d) =>
                `<li><span class="rt mono">${md(d)}</span><span class="tb"><i style="width:${Math.max(2, Math.round((by[d].t / max) * 100))}%"></i></span><span class="tn mono">${nf(by[d].t)}</span><span class="ti mono">${by[d].n} 次 · ${Object.entries(
                  by[d].k
                )
                  .sort((a, b) => b[1] - a[1])
                  .map(([k, v]) => (KINDS[k] || k) + ' ' + nf(v))
                  .join(' · ')}</span></li>`
            )
            .join('') || '<li class="empty">这些天没有调用。</li>'
        }</ol>
        <h3 class="lib-sec"><span>备份</span><span class="en">backups · ${C.backups.length} 份，在 data/backups</span></h3>
        <div class="acts lib-acts"><button class="btn ghost" data-backup="1"${V.backup === 'running' ? ' disabled' : ''}>${V.backup === 'running' ? '正在备份…' : '现在备份'}</button><span class="mono m">${V.backupMsg || ''}</span></div>
        <ol class="rlist bk">${C.backups.map((bk) => `<li class="rl slim"><span class="rt mono">${esc(bk.at)}</span><span class="rq mono small">${esc(bk.name)}</span><span class="rs mono">${bk.mb} MB</span></li>`).join('') || '<li class="empty">还没有备份。</li>'}</ol>
        <h3 class="lib-sec"><span>示例数据</span><span class="en">seed</span></h3>
        <div class="prows">${row('库里的数据', `<span class="pv mono">${nf(D.counts.items)} 条资料 · ${nf(D.tree.counts.cards)} 张卡</span>`, '清掉示例数据还没接')}</div>
        <p class="todo-line">还没做：清掉示例数据</p>`;
      },
    };
    $('#settings').innerHTML = `<div class="lib-inner wide">${head()}${B[sec]()}</div>`;
    if (!V.keepScroll) $('#settings').scrollTop = 0;
    V.keepScroll = false;
    const tq = $('#tq');
    if (tq)
      tq.addEventListener('input', () => {
        V.topicQ = tq.value;
        const pos = tq.selectionStart;
        V.keepScroll = true;
        renderSettings('fields');
        const t2 = $('#tq');
        t2.focus();
        t2.setSelectionRange(pos, pos);
      });
    if (sec === 'model') {
      readModels();
      if (!V.sys && !V.sysBusy) {
        V.sysBusy = true;
        API.get('/system/status').then(
          (r) => {
            V.sysBusy = false;
            V.sys = r;
            if (V.sec === 'model' && !$('#settings').hidden) renderSettings('model');
          },
          () => {
            V.sysBusy = false;
          }
        );
      }
    }
  }
  // 领域的改名 / 合并表单（在那一行下面展开）
  function fieldForm(t, all) {
    const f = V.fieldForm;
    if (f.kind === 'rename')
      return `<form class="addf wide" data-fieldrenameform="${t.id}"><input class="lib-q small" name="name" value="${esc(f.name != null ? f.name : t.name)}" placeholder="新的名字" aria-label="新的名字" autocomplete="off"><input class="lib-q small" name="en" value="${esc(f.en != null ? f.en : t.en || '')}" placeholder="英文名（可以不填）" aria-label="英文名" autocomplete="off"><button class="btn ghost">存</button><button class="btn ghost" type="button" data-field-form-x="1">先不</button>${f.err ? `<span class="boot mono err">${esc(f.err)}</span>` : ''}</form>`;
    if (f.kind === 'merge') {
      const into = all.filter((x) => x.id !== t.id && x.status === 'active');
      return `<form class="addf wide" data-fieldmergeform="${t.id}"><select class="lib-q small" name="into" aria-label="合并到哪个领域">${into.map((x) => `<option value="${x.id}"${x.id === f.into ? ' selected' : ''}>${esc(x.name)}${x.parent ? '（在 ' + esc(short((all.find((y) => y.id === x.parent) || {}).name, 12)) + ' 下）' : ''}</option>`).join('')}</select><button class="btn ghost">合并进去</button><button class="btn ghost" type="button" data-field-form-x="1">先不</button><span class="mono m">「${esc(t.name)}」的东西都归到它名下，这一项就没了。</span>${f.err ? `<span class="boot mono err">${esc(f.err)}</span>` : ''}</form>`;
    }
    return '';
  }
  // 模型列表：/system/models 会真连一次模型，连不上就是一行原因
  function readModels() {
    if (V.models || V.modelsErr || V.modelsBusy) return;
    V.modelsBusy = true; // 读的时候再被叫到不重复问
    API.get('/system/models').then(
      (r) => {
        V.modelsBusy = false;
        V.models = r.models || [];
        if (V.sec === 'model' && !$('#settings').hidden) renderSettings('model');
      },
      (e) => {
        V.modelsBusy = false;
        V.modelsErr = why(e);
        if (V.sec === 'model' && !$('#settings').hidden) renderSettings('model');
      }
    );
  }
  // 偏好那一份的 meta（扫描提前几分钟、检索源的名字）：第一次存的时候接口会回，这里先读一次
  API.get('/preferences').then(
    (r) => {
      V.meta = r.meta || {};
    },
    () => {}
  );

  // 「取消」先问一句：面板里那一次的按钮行换成「确定取消 · 先不」，点了确定才真的调 /runs/{id}/cancel
  // 取消是真的（POST /runs/{id}/cancel）。接口说「已经结束」时把它现在到底是什么读回来，不留在「进行中」
  async function cancelRun() {
    const id = V.run;
    if (!id) return;
    V.confirmCancel = false;
    const e = V.evs[id];
    try {
      await API.send('POST', `/runs/${id}/cancel`);
      if (e) e.rows.push(['status', '你取消了这一次。', local(new Date().toISOString())]);
      toast('取消了。');
    } catch (err) {
      if (e) e.rows.push(['warn', `取消没成：${why(err)}`, local(new Date().toISOString())]);
      toast('没取消成：' + why(err));
    }
    await pollEvents(id, true);
    if (on('#tasks')) renderTasks();
  }
  // 改成新地址：一张小底片，写了会发生什么（删掉旧的，加新的）。两步都是真的，接口的答话一步步写出来
  function fixFeedSheet(id) {
    const f = C.feeds.find((x) => x.id === id);
    const u = f && newUrl(id);
    if (!f) return;
    const st = { step: 0, err: '', done: false };
    const html =
      () => `<div class="k"><span>改成新地址</span><span class="en">move a feed</span><span>${esc(short(f.name, 24))}</span></div>
      <h2 class="fx-h">${esc(short(u, 60))}</h2>
      <p class="mono" style="${NOTE}">订阅源的地址改不了，只能删掉旧的、加新的。两步都是当时就存的。</p>
      <ol class="rlog fx-steps"><li class="${st.step > 0 ? (st.step === 1 ? 'error' : 'done') : ''}"><span class="mono">1</span>${st.step === 0 ? '删掉旧的「' + esc(short(f.name, 30)) + '」' : st.step === 1 ? '没删掉：' + esc(st.err) : '旧的删掉了'}</li><li class="${st.step > 1 ? (st.step === 2 ? 'error' : 'done') : ''}"><span class="mono">2</span>${st.step < 2 ? '加新的地址，读一次' : st.step === 2 ? '没加上：' + esc(st.err) : '新的加上了，读到了 ' + st.n + ' 篇'}</li></ol>
      ${st.step === 0 ? '<p class="boot mono">正在删旧的…</p>' : st.step === 1 ? '<p class="boot mono">正在加新的…</p>' : ''}
      <div class="acts">${st.step === 0 ? '' : '<button class="btn ghost" data-back="1">关</button>'}</div>`;
    H.openSheet(
      html(),
      { kind: 'card', id: 'fixfeed:' + id, label: '改成新地址' },
      { label: '回到任务面板', view: 'settings', scrollY: window.scrollY }
    );
    const paint = () => {
      if ($('#sheet-body .fx-steps')) H.rerenderSheet(html());
    };
    (async () => {
      try {
        await API.send('DELETE', `/feeds/${id}`);
        st.step = 1;
      } catch (e) {
        st.step = 2;
        st.err = why(e);
        paint();
        return;
      }
      paint();
      try {
        const r = await API.send('POST', '/feeds', { url: u, name: f.name });
        st.step = 3;
        st.n = (r && r.entries) || 0;
        await readFeeds();
      } catch (e) {
        st.step = 2;
        st.err = why(e);
      }
      paint();
      if (on('#tasks')) renderTasks();
      if (!$('#settings').hidden) renderSettings('feeds');
    })();
  }
  async function readFeeds() {
    try {
      const r = await API.get('/feeds');
      C.feeds.splice(
        0,
        C.feeds.length,
        ...(r.feeds || []).map((f) => ({
          id: f.id,
          name: f.name,
          url: f.url,
          publisher: f.publisher || null,
          enabled: !!f.enabled,
          origin: f.origin,
          status: f.last_status || '',
          error: f.last_error || '',
          fetched: local(f.last_fetched_at),
        }))
      );
    } catch (e) {
      toast('订阅源的名单没读出来：' + why(e));
    }
  }
  async function readBackups() {
    try {
      const r = await API.get('/backups');
      C.backups.splice(
        0,
        C.backups.length,
        ...(r.backups || []).map((b) => ({ name: b.name, mb: b.mb, at: local(b.at).slice(0, 16) }))
      );
    } catch (e) {
      toast('备份的名单没读出来：' + why(e));
    }
  }
  const NOTE = 'font-size:12.5px;color:var(--ink-3)';
  // ── 事件（捕获阶段：这里认了的，页面自己的监听就不再处理）────────────────
  const num = (k, d, delta) => {
    // 一个加减号按下去以后的新值：[键, 现在, 最少, 最多, 步长]
    const p = V.prefs;
    if (k === 'w') return ['weights', p.weights[d], 0, 100, 5];
    if (k === 'e') return ['exploration_ratio', (p.exploration_ratio || 0) * 100, 0, 80, 5];
    if (k === 'i') return ['max_items_per_scan', p.max_items_per_scan, 5, 100, 5];
    if (k === 'r') return ['repo_min_stars', p.repo_min_stars, 0, 100000, 100];
    if (k === 'c') return ['paper_min_citations', p.paper_min_citations, 0, 10000, 5];
    if (k === 'h') return ['half_life_days', p.half_life_days, 1, 365, 1];
    return [d, 0, 0, 1e9, 1];
  };
  document.addEventListener(
    'click',
    (e) => {
      const t = e.target;
      let el;
      const mine = (sel) => t.closest(sel);
      if ((el = mine('#spaces [data-c]'))) {
        e.preventDefault();
        e.stopPropagation();
        toggle(el.dataset.c);
        return;
      }
      if (mine('#spaces [data-go]')) {
        hide();
        return;
      } // 去别的空间，浮着的面板收起来
      if (
        !t.closest('#palette') &&
        !t.closest('#tasks') &&
        !t.closest('#chat') &&
        !t.closest('#settings') &&
        !t.closest('#cscrim') &&
        !t.closest('#sheet')
      ) {
        if ((el = mine('[data-chat]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.chat = V.chat || { ctx: null, dropped: false, msgs: [], busy: false, turns: [] };
          V.chat.dropped = false;
          show('#chat');
          return;
        } // 阅读层的「问」：带着这一页
        if ((el = mine('[data-cto]'))) {
          e.preventDefault();
          e.stopPropagation();
          hide();
          to(el.getAttribute('href'));
          return;
        }
        if ((el = mine('.chat-fab'))) {
          e.preventDefault();
          e.stopPropagation();
          toggle('#chat');
          return;
        }
        return;
      }
      if (t.closest('#sheet')) {
        // 底片里自己那几张（删除订阅源）：认了自己的按钮，别的交给 app.js（[data-back] 关底片）
        if ((el = mine('[data-del-yes]'))) {
          e.preventDefault();
          e.stopPropagation();
          const f = C.feeds.find((x) => x.id === el.dataset.delYes);
          H.closeSheet();
          if (f) deleteFeed(f.id, f);
          return;
        }
        return;
      }
      if (t.closest('#cscrim')) {
        e.preventDefault();
        e.stopPropagation();
        hide();
        return;
      }
      if ((el = mine('[data-close]'))) {
        e.preventDefault();
        e.stopPropagation();
        hide();
        return;
      }
      if ((el = mine('[data-ri]'))) {
        e.preventDefault();
        e.stopPropagation();
        openRow(V.rows[+el.dataset.ri]);
        return;
      }
      if ((el = mine('[data-tab]'))) {
        e.preventDefault();
        e.stopPropagation();
        V.tab = el.dataset.tab;
        renderTasks();
        return;
      }
      if ((el = mine('[data-follow]'))) {
        e.preventDefault();
        e.stopPropagation();
        followRun(el.dataset.follow);
        return;
      }
      if ((el = mine('[data-retry]'))) {
        e.preventDefault();
        e.stopPropagation();
        if (H.paths && H.paths.retry) H.paths.retry(el.dataset.retry, el);
        else toast('重试还没接。');
        return;
      }
      if ((el = mine('[data-ignore]'))) {
        e.preventDefault();
        e.stopPropagation();
        V.ignored.add(el.dataset.ignore);
        renderTasks();
        toast('忽略了。只在这次打开里不再出现，刷新还会回来。');
        return;
      }
      if ((el = mine('[data-run-hide]'))) {
        e.preventDefault();
        e.stopPropagation();
        hide();
        toast('顶栏「任务 · 进行中」能点回来看。');
        return;
      }
      if ((el = mine('[data-run-cancel]'))) {
        e.preventDefault();
        e.stopPropagation();
        V.confirmCancel = true;
        renderTasks();
        return;
      }
      if ((el = mine('[data-cancel-no]'))) {
        e.preventDefault();
        e.stopPropagation();
        V.confirmCancel = false;
        renderTasks();
        return;
      }
      if ((el = mine('[data-cancel-yes]'))) {
        e.preventDefault();
        e.stopPropagation();
        cancelRun();
        return;
      }
      if ((el = mine('[data-run-clear]'))) {
        e.preventDefault();
        e.stopPropagation();
        const id = V.run;
        V.run = null;
        V.tab = 'today';
        delete V.evs[id];
        renderTasks();
        return;
      }
      if ((el = mine('[data-apply]'))) {
        e.preventDefault();
        e.stopPropagation();
        applyProposal(el.dataset.apply);
        return;
      }
      if ((el = mine('[data-dismiss]'))) {
        e.preventDefault();
        e.stopPropagation();
        dismissProposal(el.dataset.dismiss);
        return;
      }
      if ((el = mine('[data-fixfeed]'))) {
        e.preventDefault();
        e.stopPropagation();
        const f = C.feeds.find((x) => x.id === el.dataset.fixfeed);
        if (!f || !newUrl(f.id)) {
          toast('错误信息里没有新地址。删除旧的再加新的，在偏好设置里做。');
          return;
        }
        fixFeedSheet(el.dataset.fixfeed);
        return;
      }
      if ((el = mine('[data-feedoff]'))) {
        e.preventDefault();
        e.stopPropagation();
        toggleFeed(el.dataset.feedoff, false);
        return;
      }
      if (t.closest('#chat')) {
        if ((el = mine('[data-sink-chat]'))) {
          e.preventDefault();
          e.stopPropagation();
          const ch = V.chat,
            i = +el.dataset.sinkChat,
            turns = ch.ctx && ch.ctx.k === 'item' ? ch.turns : (ch.conv || {}).turns || [],
            m = turns[i];
          if (!m || m.role !== 'assistant' || !(H.paths && H.paths.sink)) return;
          const isItem = ch.ctx && ch.ctx.k === 'item';
          H.paths.sink(
            {
              text: '',
              picks: H.paths.picks(mdLite(String(m.content || '').replace(/\[(\d+)\]/g, ''), citeRows(m.citations))),
              evidence: isItem
                ? { item_id: ch.ctx.id, quote: '', label: `对话里说的 · 带着资料《${ch.ctx.label}》` }
                : { item_id: null, quote: '', label: '对话里说的 · 不带资料' },
              from: { label: '对话' },
              origin: { label: '回到对话', el, scrollY: window.scrollY, view: 'chat' },
              back: '回到对话',
            },
            null
          );
          return;
        }
        if ((el = mine('[data-ctx-drop]'))) {
          e.preventDefault();
          e.stopPropagation();
          const ch = V.chat;
          ch.pin = null;
          ch.dropped = true;
          ch.ctx = null;
          ch.turns = [];
          ch.picking = false;
          loadConv(null);
          renderChat();
          $('#chat-in').focus();
          return;
        } // 去掉这一页的上下文：接着不带，问整个资料库
        if ((el = mine('[data-conv-new]'))) {
          e.preventDefault();
          e.stopPropagation();
          const ch = V.chat,
            c = ch.ctx;
          API.send('POST', '/conversations', { context_type: c ? c.k : null, context_id: c ? c.id : null }).then(
            (r) => {
              ch.fail = '';
              ch.failQ = '';
              ch.pending = '';
              ch.pin = null;
              ch.conv = {
                key: c ? c.k + ':' + c.id : '',
                id: r.conversation.id,
                title: '',
                turns: [],
                loaded: 'done',
                err: '',
              };
              renderChat();
              $('#chat-in').focus();
            },
            (err) => toast(why(err))
          );
          return;
        }
        if ((el = mine('[data-chat-pick]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.chat.picking = true;
          renderChat();
          const f = $('#choose-source');
          if (f) f.focus();
          return;
        }
        if ((el = mine('[data-chat-explain]'))) {
          e.preventDefault();
          e.stopPropagation();
          writeExplain();
          return;
        }
        if ((el = mine('[data-chat-rewrite]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.chat.exForce = true;
          writeExplain();
          return;
        } // 重写：同一个接口带 force，再写一份盖掉旧的
        if ((el = mine('[data-chat-retry]'))) {
          e.preventDefault();
          e.stopPropagation();
          retryChat();
          return;
        }
        if ((el = mine('[data-chat-send]'))) {
          e.preventDefault();
          e.stopPropagation();
          sendChat();
          return;
        }
        return;
      }
      if (t.closest('#settings')) {
        if ((el = mine('[data-untrack]'))) {
          e.preventDefault();
          e.stopPropagation();
          const list = (V.prefs.tracked_entities || []).filter((x) => x !== el.dataset.untrack);
          savePref({ tracked_entities: list }, { tracked_entities: V.prefs.tracked_entities });
          return;
        }
        if ((el = mine('[data-focus]'))) {
          e.preventDefault();
          e.stopPropagation();
          const id = el.dataset.focus,
            cur = V.prefs.focus_topic_ids || [];
          savePref(
            { focus_topic_ids: cur.includes(id) ? cur.filter((x) => x !== id) : cur.concat(id) },
            { focus_topic_ids: cur }
          );
          return;
        }
        if ((el = mine('[data-unfocus]'))) {
          e.preventDefault();
          e.stopPropagation();
          const cur = V.prefs.focus_topic_ids || [];
          savePref({ focus_topic_ids: cur.filter((x) => x !== el.dataset.unfocus) }, { focus_topic_ids: cur });
          return;
        }
        if ((el = mine('[data-num]'))) {
          e.preventDefault();
          e.stopPropagation();
          const [k, f, sign] = el.dataset.num.split('|');
          const [key, cur, lo, hi, stepv] = num(k, f);
          const delta = +sign * stepv;
          const next =
            k === 'w'
              ? Math.round((cur + delta) * 10) / 10
              : key === 'exploration_ratio'
                ? (Math.round((cur + delta) / stepv) * stepv) / 100
                : Math.round((cur + delta) / stepv) * stepv;
          const val = Math.max(lo, Math.min(hi, next));
          if (val === cur) return;
          const before = {};
          if (k === 'w') {
            before.weights = V.prefs.weights;
            savePref({ weights: Object.assign({}, V.prefs.weights, { [f]: +val.toFixed(1) }) }, before);
          } else {
            before[key] = V.prefs[key];
            savePref({ [key]: val }, before);
          }
          return;
        }
        if ((el = mine('[data-toggle]'))) {
          e.preventDefault();
          e.stopPropagation();
          const k = el.dataset.toggle;
          savePref({ [k]: !V.prefs[k] }, { [k]: V.prefs[k] });
          return;
        }
        if ((el = mine('[data-opt]'))) {
          e.preventDefault();
          e.stopPropagation();
          const [k, v] = el.dataset.opt.split('|');
          if (V.prefs[k] === v) return;
          savePref({ [k]: v }, { [k]: V.prefs[k] });
          return;
        }
        if ((el = mine('[data-prov]'))) {
          e.preventDefault();
          e.stopPropagation();
          const k = el.dataset.prov;
          const list = V.prefs.enabled_providers || [];
          savePref(
            { enabled_providers: list.includes(k) ? list.filter((x) => x !== k) : list.concat(k) },
            { enabled_providers: list }
          );
          return;
        }
        if ((el = mine('[data-field]'))) {
          e.preventDefault();
          e.stopPropagation();
          const [id, s] = el.dataset.field.split('|');
          const t0 = C.topics.find((x) => x.id === id);
          API.send('PATCH', `/topics/${id}`, { status: s }).then(
            (r) => {
              if (t0) {
                t0.status = r.status || s;
                t0.name = r.name || t0.name;
              }
              V.fieldForm = null;
              if (!$('#settings').hidden) renderSettings('fields');
              const tb = D.topics.find((x) => x.id === id);
              if (tb) tb.status = t0.status;
              toast({ active: '在用了', archived: '退役了', proposed: '待定了' }[t0.status] || '存了');
            },
            (err) => {
              toast('没存上：' + why(err));
            }
          );
          return;
        }
        if ((el = mine('[data-field-rename]'))) {
          e.preventDefault();
          e.stopPropagation();
          const t0 = C.topics.find((x) => x.id === el.dataset.fieldRename);
          V.fieldForm = { id: t0.id, kind: 'rename', name: t0.name, en: t0.en };
          V.keepScroll = true;
          renderSettings('fields');
          return;
        }
        if ((el = mine('[data-field-merge]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.fieldForm = { id: el.dataset.fieldMerge, kind: 'merge', into: '', err: '' };
          V.keepScroll = true;
          renderSettings('fields');
          return;
        }
        if ((el = mine('[data-field-form-x]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.fieldForm = null;
          V.keepScroll = true;
          renderSettings('fields');
          return;
        }
        if ((el = mine('[data-feeds-check]'))) {
          e.preventDefault();
          e.stopPropagation();
          checkFeeds();
          return;
        }
        if ((el = mine('[data-feeds-poll]'))) {
          e.preventDefault();
          e.stopPropagation();
          pollFeeds();
          return;
        }
        if ((el = mine('[data-feed-toggle]'))) {
          e.preventDefault();
          e.stopPropagation();
          toggleFeed(el.dataset.feedToggle);
          return;
        }
        if ((el = mine('[data-feed-rename]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.rename = el.dataset.feedRename;
          renderSettings('feeds');
          const f2 = $('[data-renameform] input');
          if (f2) {
            f2.focus();
            f2.select();
          }
          return;
        }
        if ((el = mine('[data-rename-x]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.rename = null;
          renderSettings('feeds');
          return;
        }
        if ((el = mine('[data-feed-del]'))) {
          e.preventDefault();
          e.stopPropagation();
          const f = C.feeds.find((x) => x.id === el.dataset.feedDel);
          if (f) askDeleteFeed(f);
          return;
        }
        if ((el = mine('[data-test-conn]'))) {
          e.preventDefault();
          e.stopPropagation();
          testConn();
          return;
        }
        if ((el = mine('[data-models]'))) {
          e.preventDefault();
          e.stopPropagation();
          V.models = null;
          V.modelsErr = '';
          renderSettings('model');
          return;
        }
        if ((el = mine('[data-backup]'))) {
          e.preventDefault();
          e.stopPropagation();
          doBackup();
          return;
        }
        if ((el = mine('[data-cto]'))) {
          e.preventDefault();
          e.stopPropagation();
          to(el.getAttribute('href'));
          return;
        }
        if ((el = mine('a[href^="#/settings/"]'))) return; // 六节之间切换走地址
      }
    },
    true
  );
  // 订阅源：停用 / 恢复是真的（PATCH /feeds/{id}）
  async function toggleFeed(id, rerender) {
    const f = C.feeds.find((x) => x.id === id);
    if (!f) return;
    const want = !f.enabled;
    try {
      const r = await API.send('PATCH', `/feeds/${id}`, { enabled: want });
      f.enabled = !!r.enabled;
      f.status = r.last_status || f.status;
      f.error = r.last_error || f.error;
      H.paths.done(
        f.enabled ? `${f.name} 恢复了，扫描时会再读它。` : `${f.name} 停用了，扫描时不再读它。`,
        '#/settings/feeds',
        '去信息源 →'
      );
    } catch (err) {
      toast('没存上：' + why(err));
    }
    if (on('#tasks')) renderTasks();
    if (!$('#settings').hidden) renderSettings('feeds');
  }
  // 删除先问一句（一张底片）：删掉的只是订阅，它读来的资料还在库里
  function askDeleteFeed(f) {
    H.openSheet(
      `<div class="k"><span>删除订阅源</span><span class="en">remove a feed</span><span>${esc(short(f.name, 24))}</span></div><h2 class="fx-h">${esc(short(f.url, 60))}</h2><p class="mono" style="${NOTE}">删掉的只是订阅。它读来的资料还在库里。</p><div class="acts"><button class="btn acc" data-del-yes="${f.id}">删掉</button><button class="btn ghost" data-back="1">先不</button></div>`,
      { kind: 'card', id: 'delfeed:' + f.id, label: '删除订阅源' },
      { label: '回到偏好设置', view: 'settings', scrollY: window.scrollY }
    );
  }
  async function deleteFeed(id, f) {
    try {
      await API.send('DELETE', `/feeds/${id}`);
      const i = C.feeds.findIndex((x) => x.id === id);
      if (i >= 0) C.feeds.splice(i, 1);
      H.paths.done(`${f.name} 删掉了。`, '#/settings/feeds', '去信息源 →');
    } catch (err) {
      toast('没删掉：' + why(err));
    }
    if (on('#tasks')) renderTasks();
    if (!$('#settings').hidden) renderSettings('feeds');
  }
  // 整理建议：应用了知识树要重读（页面重载），放下了就从未定的名单里去掉
  async function applyProposal(id) {
    try {
      const r = await API.send('POST', `/kb/proposals/${id}/apply`);
      const i = (D.tree.proposals || []).findIndex((p) => p.id === id);
      if (i >= 0) D.tree.proposals.splice(i, 1);
      (C.proposals.recent || []).unshift({
        t: r.title,
        k: r.kind,
        at: local(r.decided_at || new Date().toISOString()).slice(0, 16),
      });
      toast('应用了。知识树重新读一遍，页面马上刷新。');
      setTimeout(() => location.reload(), 1200);
    } catch (err) {
      toast('没应用：' + why(err));
    }
  }
  async function dismissProposal(id) {
    try {
      await API.send('POST', `/kb/proposals/${id}/dismiss`);
      const i = (D.tree.proposals || []).findIndex((p) => p.id === id);
      if (i >= 0) D.tree.proposals.splice(i, 1);
      toast('放下了。一个月内不会再提。');
    } catch (err) {
      toast('没放下：' + why(err));
    }
    if (on('#tasks')) renderTasks();
  }
  async function checkFeeds() {
    V.feedMsg = '正在一个一个读…';
    V.feedBusy = true;
    renderSettings('feeds');
    try {
      const r = await API.send('POST', '/feeds/check');
      const rows = r.results || [];
      const bad = rows.filter((x) => !x.ok).length;
      V.feedMsg = `检查完了：${rows.length - bad} 个正常，${bad} 个读不到。`;
      await readFeeds();
      H.paths.done(`检查了 ${rows.length} 个源，${bad} 个读不到。`, '#/settings/feeds', '看信息源 →');
    } catch (err) {
      V.feedMsg = '没检查成：' + why(err);
    }
    V.feedBusy = false;
    if (!$('#settings').hidden) renderSettings('feeds');
  }
  async function pollFeeds() {
    V.feedMsg = '正在拉…';
    V.feedBusy = true;
    renderSettings('feeds');
    try {
      const r = await API.send('POST', '/feeds/poll');
      const n = r.added || 0;
      if (r.skipped) {
        V.feedMsg =
          r.reason === 'recent'
            ? `刚才拉过了（${hm(local(r.at))}），接口 5 分钟内不再拉。`
            : r.reason === 'busy'
              ? '另一个拉取还在跑，等它完。'
              : r.reason === 'off'
                ? '检索源里「订阅源」是关着的，先在每日扫描里打开。'
                : `接口没拉：${r.reason || ''}`;
      } else {
        V.feedMsg = `拉过了：新收 ${n} 条。`;
        await readFeeds();
        H.paths.done(
          n ? `拉了一次订阅，新收 ${n} 条。` : '拉了一次订阅，没有新的。',
          n ? '#/lib/items' : '#/settings/feeds',
          n ? '去资料库看 →' : '看信息源 →'
        );
      }
    } catch (err) {
      V.feedMsg = '没拉成：' + why(err);
    }
    V.feedBusy = false;
    if (!$('#settings').hidden) renderSettings('feeds');
  }
  async function testConn() {
    V.check = 'running';
    renderSettings('model');
    try {
      const r = await API.send('POST', '/system/check');
      const llm = r.llm || {};
      const rows = r.search || [];
      const ok = !!(llm.ok || (llm.error == null && rows.some((s) => s.ok)));
      V.check = {
        at: nowHM(),
        ok: !!llm.ok,
        llm: llm.ok ? (V.sys && V.sys.llm && V.sys.llm.model) || '' : '',
        err: llm.ok ? '' : llm.error || '模型没答',
        search: rows.length ? { ok: rows.filter((s) => s.ok).length, bad: rows.filter((s) => !s.ok).length } : null,
        searchRows: rows,
      };
    } catch (err) {
      V.check = { at: nowHM(), ok: false, err: why(err), search: null, searchRows: null };
    }
    if (!$('#settings').hidden) renderSettings('model');
  }
  async function doBackup() {
    V.backup = 'running';
    V.backupMsg = '';
    renderSettings('data');
    try {
      const r = await API.send('POST', '/backups');
      const bk = (r && r.backup) || r || {};
      V.backupMsg = bk.name ? `备好了：${bk.name}，${bk.mb} MB。` : '备好了。';
      await readBackups();
      H.paths.done(`备好了：${bk.name || '一份'}。`, '#/settings/data', '看备份 →');
    } catch (err) {
      V.backupMsg = '没备成：' + why(err);
    }
    V.backup = '';
    if (!$('#settings').hidden) renderSettings('data');
  }
  document.addEventListener('submit', (e) => {
    const f = e.target;
    if (!f.matches) return;
    e.preventDefault();
    const v = (n) => (f.querySelector(`[name="${n}"]`) || {}).value || '';
    if (f.matches('[data-addform]')) {
      const t = v('v').trim();
      if (!t) {
        toast('先写一个名字。');
        return;
      }
      const list = V.prefs.tracked_entities || [];
      if (list.includes(t)) {
        toast('已经在关注里了。');
        return;
      }
      savePref({ tracked_entities: list.concat(t) }, { tracked_entities: list });
      return;
    }
    if (f.matches('[data-addfeed]')) {
      const url = v('url').trim();
      if (!url) {
        toast('先贴订阅源的地址。');
        return;
      }
      API.send('POST', '/feeds', { url, name: v('name').trim() }).then(
        (r) => {
          readFeeds().then(() =>
            H.paths.done(`${r.name} 加上了，读到了 ${r.entries || 0} 篇。`, '#/settings/feeds', '看信息源 →')
          );
        },
        (err) => {
          V.feedMsg = '没加上：' + why(err);
          renderSettings('feeds');
        }
      );
      return;
    }
    if (f.matches('[data-renameform]')) {
      const id = f.dataset.renameform,
        name = v('name').trim();
      if (!name) {
        toast('先写新名字。');
        return;
      }
      API.send('PATCH', `/feeds/${id}`, { name }).then(
        (r) => {
          const x = C.feeds.find((y) => y.id === id);
          if (x) x.name = r.name || name;
          V.rename = null;
          renderSettings('feeds');
          H.paths.done(`${r.name || name} 的名字存了。`, '#/settings/feeds', '去信息源 →');
        },
        (err) => toast('没存上：' + why(err))
      );
      return;
    }
    if (f.matches('[data-addtopic]')) {
      const name = v('name').trim();
      if (!name) {
        toast('先写领域的名字。');
        return;
      }
      API.send('POST', '/topics', { name }).then(
        (r) => {
          C.topics.push({
            id: r.id,
            name: r.name,
            en: r.name_en || '',
            parent: r.parent_id,
            origin: r.origin,
            status: r.status,
            desc: (r.description || '').slice(0, 80),
          });
          D.topics.push(r);
          H.paths.done(`领域「${r.name}」建好了。`, '#/settings/fields', '看领域 →');
        },
        (err) => toast('没建上：' + why(err))
      );
      return;
    }
    if (f.matches('[data-fieldrenameform]')) {
      const id = f.dataset.fieldrenameform;
      API.send('PATCH', `/topics/${id}`, { name: v('name').trim(), name_en: v('en').trim() }).then(
        (r) => {
          [C.topics, D.topics].forEach((arr) => {
            const t = arr.find((x) => x.id === id);
            if (t) {
              t.name = r.name;
              t.en = r.name_en || '';
              t.name_en = r.name_en || '';
            }
          });
          V.fieldForm = null;
          V.keepScroll = true;
          renderSettings('fields');
          toast('名字存了。');
        },
        (err) => {
          V.fieldForm.err = why(err);
          V.keepScroll = true;
          renderSettings('fields');
        }
      );
      return;
    }
    if (f.matches('[data-fieldmergeform]')) {
      const id = f.dataset.fieldmergeform,
        into = v('into');
      if (!into) {
        toast('先选要并进去的领域。');
        return;
      }
      API.send('POST', `/topics/${id}/merge`, { into_id: into }).then(
        () => {
          [C.topics, D.topics].forEach((arr) => {
            const i = arr.findIndex((x) => x.id === id);
            if (i >= 0) arr.splice(i, 1);
          });
          V.fieldForm = null;
          H.paths.done('合并了。知识树和资料重新读一遍，页面马上刷新。', null);
          setTimeout(() => location.reload(), 1200);
        },
        (err) => {
          V.fieldForm.err = why(err);
          V.keepScroll = true;
          renderSettings('fields');
        }
      );
      return;
    }
  });
  document.addEventListener(
    'keydown',
    (e) => {
      if (e.isComposing || e.keyCode === 229) return;
      const inField = e.target instanceof Element && e.target.matches('input, textarea, select');
      if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        e.stopPropagation();
        toggle('#palette');
        return;
      }
      if (e.key === 'Escape' && open) {
        e.preventDefault();
        e.stopPropagation();
        hide();
        return;
      }
      if (inField || e.metaKey || e.ctrlKey || e.altKey || open) return;
      if (/^[1-5]$/.test(e.key) && S.view !== 'stroll') {
        const link = $(`#spaces [data-go="${['home', 'explore', 'topics', 'lib', 'studio'][+e.key - 1]}"]`);
        if (link) {
          e.preventDefault();
          e.stopPropagation();
          link.click();
        }
      }
    },
    true
  );
  $('#chat-form').addEventListener('submit', (e) => {
    e.preventDefault();
    sendChat();
  });
  window.addEventListener('hashchange', () => {
    if (open) hide();
    if ((location.hash || '').startsWith('#/settings')) routeSettings();
    else leaveSettings();
  });
  window.addEventListener('hashchange', () => {
    refreshCtx();
    if (open === '#chat') renderChat();
  });
  if ((location.hash || '').startsWith('#/settings')) routeSettings();
  const savedHTML = () => '<p class="todo-line">还没做：对话记录从库里读，第五批</p>';
  H.common = {
    route: routeSettings,
    leave: leaveSettings,
    show,
    hide,
    toggle,
    conversationsHTML,
    openConversation,
    esc: () => (open ? (hide(), true) : false),
    savedHTML,
    openChat: () => show('#chat'),
    to,
    goQuick,
    followRun,
    runsChanged,
    explain,
    context,
  };
  syncNav();
})();
