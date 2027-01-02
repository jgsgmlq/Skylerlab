// app.js — 以字为主角的页面逻辑：首页、简报、引用与旁注、证据层、回到原句、漫步。
// 数据由 boot.js 从接口读来拼进 window.HUB_DATA（字段和原来一样）；卡、案例、条目的详情按需再读（window.HUB_LAZY），读的时候先写一行「正在读今天的库…」。
// 原型控制（「原型」按钮、它的面板、状态页）已经拿掉。做不了的事写成一行「还没做」，不画成按钮；能做的走真的接口。
// 课题的页面在 topics.js（每一个课题都从接口读）；手写的示例课题和它的数据（extra.js）已经没有了。
(function () {
  const D = window.HUB_DATA,
    L = window.HUB_LAZY,
    API = window.HUB_API;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const esc = (s) =>
    String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
  const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
  const params = new URLSearchParams(location.search);
  const REDUCE = matchMedia('(prefers-reduced-motion: reduce)').matches || params.has('still');
  // 几个标签：卡的种类（卡页、漫步、探索的入口读它）
  const X = {
    kindLabel: { tool: '工具卡', method: '方法卡', benchmark: '基准卡', architecture: '架构卡', concept: '成稿里的卡' },
  };

  // 首页那一期：最新写成文章的一期（boot.js 挑好的）。一期都没有时各处按空的画
  const NOISSUE = {
    id: '',
    headline: '',
    lines: [],
    counts: { card_new: 0, case: 0, card_updated: 0 },
    background: [],
    article: null,
    sources: [],
    finished_at: null,
    started_at: null,
    total_tokens: 0,
  };
  const ISSUE = (D.issues || []).find((i) => i.id === D.home_issue) || D.issues[0] || NOISSUE;
  const WEEK = ['日', '一', '二', '三', '四', '五', '六'];
  const idate = new Date(ISSUE.finished_at || Date.now());
  const DATE = `${idate.getMonth() + 1} 月 ${idate.getDate()} 日 · 星期${WEEK[idate.getDay()]}`; // 首页那一期的日子
  const NOW = new Date(),
    NAV_DATE = `${NOW.getMonth() + 1} 月 ${NOW.getDate()} 日 · 星期${WEEK[NOW.getDay()]}`; // 导航条上和刊头一样写今天
  const fmtDate = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    return `${d.getMonth() + 1} 月 ${d.getDate()} 日`;
  };
  const fmtMD = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    return `${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`;
  };
  const short = (t, n = 22) => {
    t = String(t || '');
    return t.length > n ? t.slice(0, n) + '…' : t;
  };
  const KIND = {
    model_release: '模型发布',
    benchmark: '基准',
    engineering_practice: '工程实践',
    paper: '论文',
    blog: '博客',
    product: '产品更新',
    opinion: '观点',
    other: '其它',
    repo: '仓库',
    news: '新闻',
  };
  // 今天新长的卡：名字、位置来自简报的那几行，详情（知识点）按需读，读到以前是轻的一行
  const NEWCARDS = ISSUE.lines
    .filter((l) => l.kind === 'card_new' && l.card)
    .map((l) => D.cards[l.card.id] || lightCard(l.card));
  // 按中英文的近似字宽均分封面标题，优先在短语之间断行，长题交给浏览器自然折行。
  const headLines = (headline) => {
    const text = String(headline || '').trim() || '这一期还没有标题';
    const pieces = text
      .split(/[，、；：]/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (pieces.length > 1 && pieces.length <= 3) return pieces;
    if (!Intl.Segmenter || text.length > 80) return [text];
    const width = (s) => [...s].reduce((n, c) => n + (/\s/.test(c) ? 0.24 : /[ -~]/.test(c) ? 0.42 : 0.82), 0);
    const total = width(text);
    const lines = Math.ceil(total / 7.2);
    if (lines <= 1 || lines > 3) return [text];
    const parts = [...new Intl.Segmenter('zh', { granularity: 'word' }).segment(text)];
    const out = [];
    let start = 0;
    for (let left = lines; left > 1; left--) {
      const target = width(text.slice(start).trim()) / left;
      let cost = Infinity,
        end = start;
      for (const { index, segment } of parts) {
        if (index <= start || /^[\s的了，。！？、）》]/.test(segment)) continue;
        const line = text.slice(start, index).trim();
        if (!line || /[（《与和及在]$/.test(line)) continue;
        const score = Math.abs(width(line) - target) - (/^[与和及从]/.test(segment) ? 1.1 : 0);
        if (score < cost) {
          end = index;
          cost = score;
        }
      }
      if (end === start) break;
      out.push(text.slice(start, end).trim());
      start = end;
    }
    out.push(text.slice(start).trim());
    return out;
  };
  const HEAD_LINES = headLines(ISSUE.headline);
  const WEEK_PICK = [0, 1, 2, 6, 11, 13].filter((i) => i < D.worth.length); // 这周值得读里先看的几条，名单短了就少看几条

  // ── 读库的那一行、按需再读 ───────────────────
  const LOADING = '<p class="boot mono">正在读今天的库…</p>';
  // 没读出来：一行墨色，说原因，带「再试一次」（retry 是重新读的那段代码）
  const errLine = (err, link) =>
    `<p class="boot mono err">没读出来：${esc(err && err.message ? err.message : err)}。${link === false ? '' : '<a href="#" data-retry="1">再试一次</a>'}</p>`;
  // 「再试一次」：点了重新读一遍
  const wireRetry = (root, fn) => {
    const a = (root || document).querySelector('[data-retry]');
    if (a)
      a.onclick = (e) => {
        e.preventDefault();
        fn();
      };
  };
  const curStep = () => (S.trail.length ? S.trail[S.trail.length - 1].step : null);
  function rerenderSheet(html) {
    const keep = $('#sheet-body').scrollTop;
    $('#sheet-body').innerHTML =
      `<button class="back" data-back="1">${esc(S.returnTo ? S.returnTo.label : '回到简报')}</button>${html}`;
    $('#sheet-body').scrollTop = keep;
  }
  // 底片里按需读一样东西：先写正在读，读到了重画，没读到写原因和再试一次。人已经走到别的底片上了就不动
  function sheetLoad(step, retry, render) {
    rerenderSheet(LOADING);
    retry().then(
      (v) => {
        if (curStep() === step && !$('#sheet').hidden) rerenderSheet(render(v));
      },
      (err) => {
        if (curStep() !== step) return;
        rerenderSheet(errLine(err));
        wireRetry($('#sheet-body'), () => sheetLoad(step, retry, render));
      }
    );
  }

  // ── 卡的小工具 ─────────────────────────────
  // 树上的一个节点、简报里的一行 → 轻的卡：有名字、位置、新鲜、几条知识点，没有知识点本身（没读过详情）
  function lightCard(n, path) {
    return {
      id: n.id,
      name: n.name,
      name_en: n.name_en || '',
      card_kind: n.card_kind,
      card_kind_label: n.card_kind_label || '',
      path: path || n.path || [],
      focus: n.focus,
      lead: n.lead || '',
      definition: n.definition || '',
      fresh: !!n.fresh,
      new: !!n.new,
      points: n.points || 0,
      items: n.items || 0,
      cases: n.cases || 0,
      light: true,
    };
  }
  const treeRow = (id) =>
    window.HUB && window.HUB.library ? window.HUB.library.TREE.find((x) => x.n.id === id && x.n.kind === 'card') : null;
  const poolCard = (id) => D.cards[id] || ((r) => (r ? lightCard(r.n, r.path) : null))(treeRow(id));
  // 漫步能走的卡：树上所有的卡，读过详情的用详情
  const cardPool = () => {
    const out = new Map();
    (window.HUB && window.HUB.library ? window.HUB.library.TREE : []).forEach((r) => {
      if (r.n.kind === 'card') out.set(r.n.id, D.cards[r.n.id] || lightCard(r.n, r.path));
    });
    Object.keys(D.cards).forEach((id) => {
      if (!out.has(id)) out.set(id, D.cards[id]);
    });
    return [...out.values()];
  };
  const cardPoints = (c) => (c.facets || []).flatMap((f) => f.points.map((p) => Object.assign({ facet: f.label }, p)));
  const pointCount = (c) => (c.facets ? cardPoints(c).length : c.points || 0);
  const cardItems = (c) => {
    const m = new Map();
    cardPoints(c).forEach((p) => p.item && m.set(p.item.id, p.item));
    (c.articles || []).forEach((a) => m.set(a.id, a));
    return [...m.values()];
  };
  const srcByN = (n) => D.latest_sources.find((s) => s.n === n);
  const nOfItem = (id) => {
    const s = D.latest_sources.find((x) => x.item_id === id);
    return s ? s.n : null;
  };
  const tease = (c, n = 64) => {
    const p = cardPoints(c)[0];
    return p ? short(p.text, n) : c.lead || c.definition || '';
  };
  const minutes = Math.round(
    (new Date(ISSUE.finished_at || Date.now()) - new Date(ISSUE.started_at || ISSUE.finished_at || Date.now())) / 60000
  );
  const finishHM = (() => {
    const d = new Date(ISSUE.finished_at || Date.now());
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  })();
  const changes = (ISSUE.counts.card_new || 0) + (ISSUE.counts.case || 0) + (ISSUE.counts.card_updated || 0);
  // 读一张卡的详情，连带它用在的案例（卡页、底片里「用在案例里」要案例的名字）
  const loadCard = (id) =>
    L.loadCard(id).then((c) =>
      Promise.all((c.used_in || []).map((u) => L.loadCase(u.id).catch(() => null))).then(() => c)
    );
  const STROLL_ID = '01MAX7FYSE314W77PR5AGG58QB'; // 设计评审时从首页出发漫步的那张（MCP stdio 服务器）。树上没有它，就从今天新长的第一张走
  const strollHome = () => (treeRow(STROLL_ID) ? STROLL_ID : (NEWCARDS[0] || {}).id || '');
  const strollStart = () => {
    const line = ISSUE.lines.find((l) => l.kind === 'card_new' && l.card);
    if (line) return NEWCARDS.find((c) => c.id === line.card.id) || lightCard(line.card);
    const r =
      treeRow(STROLL_ID) ||
      (window.HUB && window.HUB.library ? window.HUB.library.TREE.find((x) => x.n.kind === 'card') : null);
    return r ? lightCard(r.n, r.path) : null;
  };
  // 预览复用原来的详情接口。指针短暂停留才读取，换行时不挤开相邻的标题。
  const PREVIEW_LIMIT = 4;
  function bindCardIndex() {
    const preview = $('#index-note');
    if (!preview) return;
    const idle = preview.textContent;
    let current = null,
      timer = 0;
    function show(btn) {
      if (current === btn) return;
      clearTimeout(timer);
      current = btn;
      if (!btn) {
        preview.textContent = idle;
        return;
      }
      const i = Number(btn.dataset.index),
        card = NEWCARDS[i];
      preview.textContent = tease(D.cards[card.id] || card, 70) || idle;
      if (D.cards[card.id]) return;
      timer = setTimeout(() => {
        L.loadCard(card.id).then(
          (c) => {
            NEWCARDS[i] = c;
            if (btn === current) preview.textContent = tease(c, 70) || idle;
          },
          () => {
            if (btn === current) preview.textContent = idle;
          }
        );
      }, 160);
    }
    const buttons = $$('#hero-side .idx button');
    buttons.forEach((button) => {
      button.addEventListener('pointerenter', (e) => {
        if (e.pointerType !== 'touch') show(button);
      });
      button.addEventListener('focus', () => show(button));
      button.addEventListener('pointerleave', () =>
        show(buttons.includes(document.activeElement) ? document.activeElement : null)
      );
      button.addEventListener('blur', () => {
        if (button === current) show(null);
      });
    });
    const toggle = $('#index-toggle');
    if (toggle)
      toggle.addEventListener('click', () => {
        const expanded = toggle.getAttribute('aria-expanded') !== 'true';
        toggle.setAttribute('aria-expanded', String(expanded));
        toggle.textContent = expanded ? '收起 ↑' : '全部展开 ↓';
        $$('#home-index li')
          .slice(PREVIEW_LIMIT)
          .forEach((li) => {
            li.hidden = !expanded;
          });
        show(null);
      });
  }
  const THEME_KEY = 'hub-prototype-theme';
  const initialTheme = () => {
    const p = params.get('theme');
    if (p === 'dark' || p === 'light') return p;
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved === 'dark' || saved === 'light') return saved;
    } catch (e) {
      /* file:// 下有的浏览器不让存 */
    }
    return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  };
  // open 只有「第一次打开」一种：原来 ?open=20 的第二十次打开是原型控制里的一屏，跟着面板一起拿掉了（atmosphere.js 还读它）
  const S = {
    open: 'first',
    theme: initialTheme(),
    view: 'home',
    trail: [],
    sugg: [],
    suggIdx: -1,
    stop: null,
    prevStop: null,
    strollFrom: 'home',
    returnTo: null,
    wanderFocus: null,
    routeKeep: false,
    scrollY: 0,
    world: null,
    navShown: false,
    navPinned: false,
  };
  // ── 第一次打开 ─────────────────────────────
  const charsHTML = (line) =>
    line
      .split('')
      .map((ch) => (/[\u3400-\u9fff]/.test(ch) ? `<span class="c">${esc(ch)}</span>` : esc(ch)))
      .join('');
  function buildHero() {
    const first = S.open === 'first';
    $('#hero').classList.toggle('daily', !first);
    $('#hero').classList.toggle('anim', first && !REDUCE);
    $('#nav-date').textContent = NAV_DATE;
    if (!ISSUE.id) {
      // 一期都还没写成：刊头下面说一句，给去向
      $('#hero-main').innerHTML =
        `<h1 class="h"><span class="line"><span class="inner">还没有写成一期简报</span></span></h1><p class="deck">机器每天扫一次，写成的那一期会出现在这里。</p><div class="stats mono"><a href="#/exp/briefs">去探索 › 简报看记录 →</a></div>`;
      $('#hero-side').innerHTML = '';
      $('#article').innerHTML = '';
      $('#after-cols').innerHTML = '';
      return;
    }
    const h = `<h1 class="h${HEAD_LINES.join('').length > 37 ? ' long' : ''}" aria-label="${esc(ISSUE.headline || HEAD_LINES[0])}">${HEAD_LINES.map((l) => `<span class="line"><span class="inner">${charsHTML(l)}</span></span>`).join('')}</h1>`;
    const article = ISSUE.article || { lead: '' };
    $('#hero-main').innerHTML = `${h}
      <p class="deck">${esc(article.lead)}</p>
      <div class="cover-actions">
        <button class="read" type="button">读这一期<span class="arrow">→</span></button>
        <details class="run-meta mono">
          <summary><b data-count="${changes}">${changes}</b> 处变化<span> · ${finishHM} 完成</span></summary>
          <div class="stats">${(ISSUE.total_tokens / 10000).toFixed(1)} 万 token　/　耗时 ${minutes} 分钟</div>
        </details>
      </div>`;
    const week = WEEK_PICK.map((i) => D.worth[i]);
    const sameDay = ISSUE.finished_at && new Date(ISSUE.finished_at).toDateString() === new Date().toDateString();
    const grew = sameDay ? '今天新长的' : `${fmtMD(ISSUE.finished_at)} 新长的`;
    const cards = NEWCARDS.map(
      (c, i) => `<li style="--rank:${i % PREVIEW_LIMIT}"${i >= PREVIEW_LIMIT ? ' hidden' : ''}>
      <button type="button" data-index="${i}" data-card="${esc(c.id)}"><span class="mono i">${String(i + 1).padStart(2, '0')}</span><span class="nm">${esc(c.name)}</span></button></li>`
    ).join('');
    const articleLink = (w) =>
      `<li><a href="#/lib/item/${esc(w.id)}" data-item="${esc(w.id)}"><span class="t">${esc(w.title)}</span><span class="s mono">${esc(w.source_name)} · ${fmtMD(w.published_at)}</span></a></li>`;
    $('#hero-side').innerHTML = `
      <div class="side-h"><span>${grew}</span><b class="mono n" data-count="${NEWCARDS.length}">${NEWCARDS.length}</b><span>张卡</span>
        ${NEWCARDS.length > PREVIEW_LIMIT ? '<button type="button" id="index-toggle" aria-controls="home-index" aria-expanded="false">全部展开 ↓</button>' : ''}</div>
      <ol class="idx" id="home-index">${cards}</ol>
      <p id="index-note" class="more">${NEWCARDS.length ? '另有 ' : ''}${ISSUE.counts.case} 个案例 · ${ISSUE.counts.card_updated} 张卡更新</p>
      ${
        week.length
          ? `<div class="side-h week"><span>这周值得读</span><a href="#/exp/worth">全部 ${D.worth.length} 条 →</a></div>
      <ol class="wl">${week.slice(0, 2).map(articleLink).join('')}</ol>
      ${week.length > 2 ? `<details class="week-more"><summary>再看 ${week.length - 2} 条</summary><ol class="wl">${week.slice(2).map(articleLink).join('')}</ol></details>` : ''}`
          : ''
      }`;
    if (document.documentElement.classList.contains('press-wait') && window.HubPress) window.HubPress.ready = countUp;
    else countUp();
    bindHero();
  }
  function countUp() {
    if (REDUCE) return;
    const numbers = $$('#hero [data-count]');
    const start = performance.now();
    function tick(now) {
      const k = clamp((now - start) / 740, 0, 1);
      numbers.forEach((el) => {
        el.textContent = Math.round(Number(el.dataset.count) * (1 - (1 - k) ** 3));
      });
      if (k < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }
  function bindHero() {
    bindCardIndex();
    $('.read', $('#hero')).addEventListener('click', () =>
      $('#brief').scrollIntoView({ behavior: REDUCE ? 'auto' : 'smooth' })
    );
    // 字跟着鼠标轻轻抬起
    const h = $('.h');
    if (!h) return;
    const chars = () => $$('.c', h);
    let raf = 0,
      px = -1e4;
    const apply = () => {
      raf = 0;
      chars().forEach((s) => {
        const r = s.getBoundingClientRect(),
          d = Math.abs(r.left + r.width / 2 - px);
        s.style.transform = `translateY(${(-6 * Math.exp(-(d * d) / (2 * 95 * 95))).toFixed(1)}px)`;
      });
    };
    h.addEventListener('pointermove', (e) => {
      if (REDUCE) return;
      px = e.clientX;
      if (!raf) raf = requestAnimationFrame(apply);
    });
    h.addEventListener('pointerleave', () => {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      chars().forEach((s) => {
        s.style.transform = '';
      });
    });
  }

  // ── 简报 ──────────────────────────────────
  const citeHTML = (text) =>
    esc(text).replace(
      /\[(\d+)\]/g,
      (m, n) =>
        `<button class="cite" data-n="${n}" aria-label="引用 ${n}：${esc((srcByN(+n) || {}).source_name || '')}">${n}</button>`
    );
  const stripCites = (text) => text.replace(/\[\d+\]/g, '');
  // 把紧随句号的编号也归入前一句。相同来源可以在同一段里出现多次。
  const sentences = (text) =>
    String(text || '').match(/[^。！？]+(?:[。！？]+(?:\s*\[\d+\])*)?|[。！？]+(?:\s*\[\d+\])*/g) || [];
  const articleText = (text, render = citeHTML) =>
    sentences(text)
      .map((line) => (line.includes('[') ? `<span class="brief-sentence">${render(line)}</span>` : esc(line)))
      .join('');
  const reading = { sections: [], tabs: [], line: null, active: -1 };
  function contents(sections) {
    if (!sections.length) return;
    const rail = $('#margin');
    rail.innerHTML = `<nav class="daily-toc" aria-label="本期目录">
      <div class="toc-caption"><span>本期目录</span><em>Contents</em></div>
      <div class="toc-meter" aria-hidden="true"></div>
      ${sections.map((s, i) => `<button type="button" data-jump="${i}"><i>${String(i + 1).padStart(2, '0')}</i><span>${esc(s.title)}</span></button>`).join('')}
      <button type="button" class="to-cover">返回封面 ↑</button>
    </nav>`;
    reading.sections = $$('#article section[data-sec]');
    reading.tabs = $$('[data-jump]', rail);
    reading.line = $('.toc-meter', rail);
    rail.addEventListener('click', (e) => {
      const jump = e.target.closest('[data-jump]');
      if (jump)
        $('h3', reading.sections[Number(jump.dataset.jump)]).scrollIntoView({
          block: 'start',
          behavior: REDUCE ? 'auto' : 'smooth',
        });
      if (e.target.closest('.to-cover')) go('home');
    });
  }
  function progress() {
    if (!reading.line || S.view !== 'home') return;
    const bounds = $('#article').getBoundingClientRect(),
      vh = window.innerHeight;
    if (bounds.top > vh || bounds.bottom < 0) return;
    const pos = clamp((vh * 0.55 - bounds.top) / Math.max(1, bounds.height - vh * 0.36), 0, 1);
    reading.line.style.setProperty('--progress', pos.toFixed(3));
    let active = -1;
    for (const section of reading.sections) {
      if (section.getBoundingClientRect().top > vh * 0.39) break;
      active++;
    }
    if (active === reading.active) return;
    reading.active = active;
    reading.tabs.forEach((el, i) => {
      if (i === active) el.setAttribute('aria-current', 'location');
      else el.removeAttribute('aria-current');
    });
  }
  function buildArticle() {
    const a = ISSUE.article || { lead: '', sections: [], closing: '', title: ISSUE.headline };
    $('#brief').classList.toggle('daily', S.open === 'daily');
    $('#article').innerHTML = `
      ${S.open === 'first' && ISSUE.id ? `<div class="kicker" data-reveal><span>${DATE}</span><span>第 ${D.issues.length} 期</span><span class="en">the daily brief</span></div><h2 class="title" data-reveal>${esc(a.title)}</h2>` : ''}
      <p class="lead-p" ${S.open === 'first' ? 'data-reveal' : ''}>${articleText(a.lead)}</p>
      ${a.sections.map((s, i) => `<section id="sec-${i}" data-sec="${i}" data-reveal><h3><span class="no">${i + 1}</span>${esc(s.title)}</h3><p>${articleText(s.text)}</p></section>`).join('')}
      <p class="closing" data-reveal><b>背景消息</b>${articleText(a.closing)}</p>`;
    contents(a.sections);
  }
  function buildAfter() {
    const kindLabel = { card_new: '新卡', case: '案例', card_updated: '更新' };
    if (!ISSUE.id) return;
    const lines = ISSUE.lines
      .map(
        (l) =>
          `<li><span class="t ${l.kind === 'card_new' ? 'new' : ''}">${kindLabel[l.kind] || l.kind}</span><span class="txt">${l.card ? `<button class="card" data-card="${l.card.id}">${esc(l.card.name)}</button><i class="sep"></i>` : l.case ? `<button class="card" data-case="${l.case.id}">${esc(l.case.title || '案例')}</button><i class="sep"></i>` : ''}${citeHTML(l.text)}</span></li>`
      )
      .join('');
    const start = strollStart();
    const bg = ISSUE.background
      .map(
        (b) =>
          `<li><a href="${esc(b.url)}" target="_blank" rel="noopener">${esc(b.title)}</a><span>${esc(b.source_name)}</span></li>`
      )
      .join('');
    $('#after-cols').innerHTML = `
      <section class="block" data-reveal><div class="h"><span>树上的变化 · ${ISSUE.lines.length} 处</span><span class="en">what changed</span></div><ul class="changes">${lines}</ul></section>
      <section class="block" data-reveal><div class="h"><span>去走走</span><span class="en">a stroll</span></div>
        <div class="go-stroll"><p>从一张卡出发，每一处去处理由带着一句它说什么。第二站开始，会看到这一株和上一株的关系。</p>
        ${start ? `<button class="btn acc" data-stroll="${start.id}">从「${esc(start.name)}」开始 →</button>` : `<a class="btn" href="#/lib/tree">去知识树看看 →</a>`}</div></section>
      <section class="block" data-reveal><div class="h"><span>背景消息 · ${ISSUE.background.length} 条，没进树</span><span class="en">background</span></div><ul class="bg">${bg}</ul></section>`;
  }

  // ── 滚动 ──────────────────────────────────
  function updateScene() {
    progress();
    const y = window.scrollY,
      first = S.open === 'first';
    // 只让已经离开视线的标题轻轻错开，长索引与周读展开后仍可滚动阅读。
    if (first && !REDUCE) {
      $$('#hero .h .line').forEach((el, i) => {
        el.style.transform = `translateY(${(Math.min(y, 380) * (0.035 + i * 0.023)).toFixed(1)}px)`;
      });
    }
    document.body.dataset.scroll = y < 40 ? 'top' : 'down';
    const st = y < 80 || (S.lastY !== undefined && y < S.lastY - 2);
    if (st !== S.navShown && !S.navPinned && S.introDone) navShow(st);
    S.lastY = y;
  }
  function scrub() {
    if (REDUCE) return;
    const vh = window.innerHeight;
    $$('[data-reveal]').forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.bottom < -40 || r.top > vh + 40) return;
      const p = clamp((vh - r.top) / (vh * 0.12), 0, 1);
      el.style.opacity = (0.62 + 0.38 * p).toFixed(2);
      el.style.transform = `translateY(${(14 * (1 - p)).toFixed(1)}px)`;
    });
  }
  function navShow(on) {
    S.navShown = on;
    const nav = $('#spaces');
    nav.classList.toggle('show', on);
    nav.classList.toggle('solid', S.view !== 'home' || window.scrollY > 80);
    $$('#spaces [data-go]').forEach((a) => {
      if (a.dataset.go === S.view) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    });
  }

  // 窄屏保持五个空间常驻，其余工具共用同一组按钮。
  function bindNavTools() {
    const trigger = $('#nav-toggle');
    const open = () => trigger.getAttribute('aria-expanded') === 'true';
    const close = () => trigger.setAttribute('aria-expanded', 'false');
    trigger.onclick = () => trigger.setAttribute('aria-expanded', String(!open()));
    window.addEventListener(
      'click',
      (e) => {
        if (open() && !trigger.contains(e.target)) close();
      },
      true
    );
    window.addEventListener('focusin', (e) => {
      if (open() && !$('#spaces').contains(e.target)) close();
    });
    window.addEventListener(
      'keydown',
      (e) => {
        if (open() && e.key === 'Escape') {
          e.stopPropagation();
          e.preventDefault();
          close();
          trigger.focus();
        }
      },
      true
    );
    window.addEventListener('hashchange', close);
    matchMedia('(max-width:800px)').addEventListener?.('change', close);
  }

  // ── 引用与旁注 ─────────────────────────────
  let noteEl = null,
    noteN = null;
  function showNote(n, el) {
    const s = srcByN(n);
    if (!s) return;
    const it = D.items[s.item_id] || D.item_index[s.item_id];
    const margin = $('#margin'),
      art = $('#article');
    const narrow = getComputedStyle(margin).display === 'none';
    if (!noteEl) {
      noteEl = document.createElement('div');
      noteEl.className = 'note';
    }
    (narrow ? document.body : margin).appendChild(noteEl);
    noteEl.innerHTML = `<span class="n">${n}</span><span class="mono">${esc(s.source_name)}</span>${it && it.published_at ? `<span class="mono"> · ${fmtDate(it.published_at)}</span>` : ''}<b>${esc(s.title)}</b><span class="go">打开证据 · 回车</span>`;
    noteEl.classList.add('show');
    noteN = n;
    const er = el.getBoundingClientRect();
    if (narrow) {
      noteEl.style.left = clamp(er.left - 24, 12, window.innerWidth - 352) + 'px';
      noteEl.style.top = Math.max(12, er.top - noteEl.offsetHeight - 12) + 'px';
    } else {
      const ar = art.getBoundingClientRect();
      noteEl.style.top = clamp(er.top - ar.top - 8, 0, Math.max(0, ar.height - noteEl.offsetHeight - 10)) + 'px';
      noteEl.style.left = '';
    }
    drawTie(el, noteEl);
  }
  function hideNote() {
    if (noteEl) noteEl.classList.remove('show');
    $('#tie').innerHTML = '';
    noteN = null;
  }
  function drawTie(fromEl, toEl) {
    const svg = $('#tie'),
      a = fromEl.getBoundingClientRect(),
      b = toEl.getBoundingClientRect();
    const x1 = a.right + 3,
      y1 = a.top + a.height / 2,
      x2 = b.left - 3,
      y2 = b.top + 18;
    if (x2 < x1 + 8) {
      svg.innerHTML = '';
      return;
    }
    svg.innerHTML = `<path pathLength="1" d="M${x1},${y1} C${x1 + (x2 - x1) * 0.55},${y1} ${x1 + (x2 - x1) * 0.45},${y2} ${x2},${y2}"/>`;
  }
  function flash(el) {
    if (!el) return;
    el.classList.remove('flash');
    void el.offsetWidth;
    el.classList.add('flash');
    el.focus({ preventScroll: true });
  }
  const sentenceOf = (el) => {
    const sec = el.closest('[data-sec]');
    return sec ? +sec.dataset.sec : null;
  };
  const returnLabel = (el) => {
    const sec = sentenceOf(el),
      issueId = el.closest('[data-issue]')?.dataset.issue;
    const issue = issueId ? D.issues.find((i) => i.id === issueId) : ISSUE;
    const title = issue?.article?.sections?.[sec]?.title;
    return title ? `回到简报 [${sec + 1}] ${title}` : '回到简报';
  };
  const topicsBack = () => (/^#\/topics\/./.test(location.hash || '') ? '回到课题' : '回到课题列表'); // 在课题页上打开的底片，回来的是那一页

  const GLYPH = {
    single:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="6.5" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="12" cy="12" r="1.8" fill="currentColor"/></svg>',
    independent:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="8.5" cy="12" r="6" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="15.5" cy="12" r="6" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>',
    consensus:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="7.5" r="5" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="7.5" cy="15" r="5" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="16.5" cy="15" r="5" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>',
    conflict:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 5 A7 7 0 0 1 12 19 Z" fill="currentColor"/></svg>',
    stale:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="none" stroke="currentColor" stroke-width="1.8" stroke-dasharray="3.4 3.2"/></svg>',
  };
  const STATE_LABEL = {
    single: '单一来源',
    independent: '独立印证',
    consensus: '共识或已复现',
    conflict: '有冲突',
    stale: '证据过时',
  };
  const stateChip = (state, label) =>
    `<span class="state ${state}">${GLYPH[state] || ''}${esc(label || STATE_LABEL[state] || state)}</span>`;
  // 知识点的星标是真的（PATCH /kb/points/{id}，写在 library.js 的 togglePointStar）：有 id 的知识点带一个能点的星，标了的实心
  const starBtn = (p) =>
    p.id
      ? `<button type="button" class="pstar${p.starred ? ' on' : ''}" data-star-point="${esc(p.id)}" aria-pressed="${p.starred ? 'true' : 'false'}" aria-label="${p.starred ? '取消这条知识点的星标' : '给这条知识点标星'}">${p.starred ? '★' : '☆'}</button>`
      : p.starred
        ? '<span>★</span>'
        : '';
  const pointHTML = (p) =>
    `<div class="pt"><div class="tx">${esc(p.text)}</div>${p.quote ? `<div class="q">${esc(p.quote)}</div>` : ''}<div class="m">${stateChip(p.state || 'single', p.state_label)}${p.origin === 'reader' ? stateChip('confirm', '我确认的') : ''}${p.stale ? stateChip('stale') : ''}${p.item ? `<a href="#" data-item="${p.item.id}">${esc(p.item.source_name)}</a>` : p.origin === 'reader' ? '<span>你写的</span>' : '<span>成稿</span>'}${starBtn(p)}</div></div>`;

  // ── 证据层 ────────────────────────────────
  // 这一期的文章里，哪几句引了 [n]。默认看首页那一期；往期的引用按钮带着自己那一期
  function briefUses(n, iss) {
    const out = [],
      a = (iss || ISSUE).article || { lead: '', sections: [], closing: '' };
    const add = (text, sec, title) => {
      sentences(text).forEach((line) => {
        if (line.includes(`[${n}]`)) out.push({ sec, title, text: stripCites(line).trim() });
      });
    };
    add(a.lead, -1, '导语');
    (a.sections || []).forEach((s, i) => add(s.text, i, s.title));
    add(a.closing, (a.sections || []).length, '背景消息');
    return out;
  }
  function quoteInText(quotes, it) {
    if (!it || !it.text) return '';
    for (const q of quotes) {
      if (!q.p.quote) continue;
      const key = q.p.quote.replace(/\s+/g, ' ').slice(0, 28),
        idx = it.text.indexOf(key);
      if (idx < 0) continue;
      const a = Math.max(0, idx - 150),
        b = Math.min(it.text.length, idx + q.p.quote.length + 150);
      return `<h4>原文里的这句</h4><div class="quote">${esc(it.text.slice(a, idx)).replace(/^#+ .*$/m, '')}<mark>${esc(q.p.quote)}</mark>${esc(it.text.slice(idx + key.length, b))}</div>`;
    }
    const q0 = quotes.find((q) => q.p.quote);
    return q0 ? `<h4>原文里的这句</h4><div class="quote"><mark>${esc(q0.p.quote)}</mark></div>` : '';
  }
  function sourceHTML(n, s, it, iss) {
    const mine = !iss || iss === ISSUE,
      a = (iss || ISSUE).article || { sections: [] };
    const uses = n !== null && n !== undefined ? briefUses(n, iss) : [];
    const cards = it && it.knowledge ? it.knowledge.cards : [];
    const quotes = cards.flatMap((c) => (c.points || []).map((p) => ({ card: c, p })));
    const kp = it && it.analysis && it.analysis.key_points ? it.analysis.key_points : [];
    const rels = (it && it.relations ? it.relations : []).slice(0, 5);
    return `
      <div class="k"><span>来源</span><span class="en">evidence</span>${n !== null && n !== undefined ? `<span class="cite">${n}</span>` : ''}<span>${esc(s.source_name)}</span>${it ? `<span>${esc(it.publisher_name || '')}</span><span>${fmtDate(it.published_at)}</span>` : ''}</div>
      <h2><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)} ↗</a></h2>
      <div class="sub">${it ? `<span>${KIND[it.kind] || ''}</span>${it.author ? `<span>${esc(it.author)}</span>` : ''}` : ''}<span class="depth ${it && it.content_status === 'fulltext' ? 'full' : ''}">${it && it.content_status === 'fulltext' ? '读过全文' : '只读到摘要'}</span><a href="${esc(s.url)}" target="_blank" rel="noopener">在原文里看 ↗</a></div>
      ${uses.length ? `<h4>${mine ? '今天的简报' : '那一期的简报'}这样用它</h4><ul class="uses">${uses.map((u, rank) => `<li><span class="where">${u.sec < 0 ? '导语' : u.sec >= a.sections.length ? '背景消息' : `第 ${u.sec + 1} 节 · ${esc(u.title)}`}</span>${esc(u.text)}${(mine && S.view === 'home') || (!mine && S.view === 'explore') ? `<button class="back-s" data-sentence="${rank}" data-citation="${Number(n)}">回到这句 ↗</button>` : ''}</li>`).join('')}</ul>` : `<p class="mono" style="font-size:12.5px;color:var(--ink-2)">${mine ? '今天的简报' : '那一期的简报'}没有引用它。它在「这周值得读」里。</p>`}
      ${
        quotes.length
          ? `<h4>它进了知识树的这些地方</h4>${quotes
              .slice(0, 6)
              .map(
                (q) =>
                  `<div class="pt"><div class="tx"><span class="display" style="font-size:16px">${esc(q.card.name)}</span> <span class="mono" style="font-size:11.5px;color:var(--ink-3)">${esc(q.p.facet_label || '')}</span><br>${esc(q.p.text)}</div>${q.p.quote ? `<div class="q">${esc(q.p.quote)}</div>` : ''}<div class="m">${stateChip('single', q.p.state_label || '单一来源')}${q.p.stale ? stateChip('stale') : ''}<a href="#" data-card="${q.card.id}">看这张卡 →</a></div></div>`
              )
              .join(
                ''
              )}${quotes.length > 6 ? `<div class="more mono" style="font-size:12px">还有 ${quotes.length - 6} 条，在卡里</div>` : ''}`
          : ''
      }
      ${it && it.analysis && it.analysis.summary ? `<h4>读后的一句话</h4><p>${esc(it.analysis.summary)}</p>` : ''}
      ${kp.length ? `<h4>要点</h4><ol class="kp">${kp.map((k) => `<li>${esc(k)}</li>`).join('')}</ol>` : ''}
      ${quoteInText(quotes, it)}
      ${
        rels.length
          ? `<h4>和它相关的条目</h4><ul class="rel">${rels
              .map((r) => {
                const t = D.items[r.target_id] || D.item_index[r.target_id],
                  ls = D.latest_sources.find((x) => x.item_id === r.target_id),
                  title = t ? t.title : ls ? ls.title : '';
                return `<li>${t ? `<a href="#" data-item="${r.target_id}">${esc(short(title, 40))}</a>` : esc(short(title, 40))}<i>${esc(r.reason)}</i></li>`;
              })
              .join('')}</ul>`
          : ''
      }`;
  }
  function openSheet(html, step, origin) {
    if (origin) S.returnTo = origin;
    if (!document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    pushTrail(step);
    const sheet = $('#sheet'),
      scrim = $('#scrim');
    $('#sheet-body').innerHTML =
      `<button class="back" data-back="1">${esc(S.returnTo ? S.returnTo.label : '回到简报')}</button>${html}`;
    renderThread();
    sheet.hidden = false;
    scrim.hidden = false;
    document.body.classList.add('locked');
    requestAnimationFrame(() => {
      sheet.classList.add('open');
      scrim.classList.add('on');
    });
    $('#sheet-body').scrollTop = 0;
    hideNote();
  }
  // 关底片。资料库、探索、课题列表、课题页、成果、偏好设置都是固定的几层，只把底片收起，滚动位置不动；首页、漫步才回到原来的滚动位置
  function returnToSentence(button) {
    const host = S.view === 'home' ? $('#article') : $('#explore article');
    const match =
      host &&
      $$('.brief-sentence', host).filter((line) => line.querySelector(`.cite[data-n="${button.dataset.citation}"]`));
    const line = match?.[Number(button.dataset.sentence)];
    if (!line) {
      closeSheet();
      return;
    }
    const target = line.querySelector(`.cite[data-n="${button.dataset.citation}"]`);
    closeSheet(true);
    target.focus({ preventScroll: true });
    hideNote();
    line.scrollIntoView({ block: 'center', behavior: REDUCE ? 'auto' : 'smooth' });
    line.classList.remove('landed');
    void line.offsetWidth;
    line.classList.add('landed');
    setTimeout(() => line.classList.remove('landed'), 2300);
  }
  function closeSheet(skipRestore = false) {
    const sheet = $('#sheet'),
      scrim = $('#scrim'),
      back = S.returnTo;
    sheet.classList.remove('open');
    scrim.classList.remove('on');
    if (S.view !== 'lib' && S.view !== 'explore' && S.view !== 'topics' && S.view !== 'studio' && S.view !== 'settings')
      document.body.classList.remove('locked');
    popTrail();
    setTimeout(
      () => {
        sheet.hidden = true;
        scrim.hidden = true;
      },
      REDUCE ? 0 : 360
    );
    if (skipRestore === true) {
      S.returnTo = null;
      return;
    }
    if (!back) return;
    if (back.view === 'chat' || back.view === 'tasks') {
      S.returnTo = null;
      if (window.HUB.common) window.HUB.common.show(back.view === 'chat' ? '#chat' : '#tasks');
      return;
    } // 从对话栏、任务面板来的：栏先收起了（它压在底片的按钮上），关了底片再打开
    if (
      back.view === 'stroll' ||
      back.view === 'lib' ||
      back.view === 'explore' ||
      back.view === 'topics' ||
      back.view === 'studio' ||
      back.view === 'settings' ||
      (back.view === 'home' && back.label === '回到对话')
    ) {
      S.returnTo = null;
      return;
    }
    window.scrollTo(0, back.scrollY === undefined ? S.scrollY : back.scrollY);
    if (back.el) setTimeout(() => flash(back.el), REDUCE ? 0 : 120);
    S.returnTo = null;
  }
  // 引用 [n] → 底片：来源、它进了树的哪里、读后的一句话、原文里的那句。条目的详情按需读，读到了把底片补全
  function originFrom(el, label) {
    return { label, el, scrollY: window.scrollY, view: S.view };
  }
  function openSource(n, el, issueId) {
    const iss = issueId ? D.issues.find((i) => i.id === issueId) : ISSUE,
      s = (iss && iss.sources.find((x) => x.n === n)) || (!issueId && srcByN(n));
    if (!s) return;
    const step = { kind: 'source', id: s.item_id, n, label: `[${n}] ${s.source_name}`, issue: iss ? iss.id : null };
    const origin = el ? originFrom(el, returnLabel(el)) : null;
    const paint = (html) => {
      if ($('#sheet').hidden) openSheet(html, step, origin);
      else rerenderSheet(html);
    };
    paint(sourceHTML(n, s, D.items[s.item_id] || D.item_index[s.item_id], iss) + (D.items[s.item_id] ? '' : LOADING));
    if (D.items[s.item_id]) return;
    L.loadItem(s.item_id).then(
      (it) => {
        if (curStep() === step && !$('#sheet').hidden) paint(sourceHTML(n, s, it, iss));
      },
      (err) => {
        if (curStep() === step && !$('#sheet').hidden)
          paint(sourceHTML(n, s, D.item_index[s.item_id], iss) + errLine(err, false));
      }
    );
  }
  // 名单上的一条 → 同一张底片（没有编号）。不认识的条目先问接口要一行
  function openItem(itemId, el) {
    const n = nOfItem(itemId),
      s = D.latest_sources.find((x) => x.item_id === itemId),
      w = D.item_index[itemId] || D.worth.find((x) => x.id === itemId);
    if (!s && !w) {
      L.loadIndex([itemId]).then(
        () => {
          if (D.item_index[itemId]) openItem(itemId, el);
        },
        () => {}
      );
      return;
    }
    const src = s || { item_id: itemId, title: w.title, url: w.url, source_name: w.source_name };
    const step = { kind: 'source', id: itemId, n, label: `[${n !== null ? n : '·'}] ${src.source_name}` };
    const origin = el
      ? originFrom(
          el,
          S.view === 'home'
            ? el.classList.contains('cite')
              ? returnLabel(el)
              : '回到首页'
            : S.view === 'lib'
              ? '回到资料库'
              : S.view === 'explore'
                ? '回到探索'
                : S.view === 'topics'
                  ? topicsBack()
                  : S.view === 'studio'
                    ? '回到成果'
                    : '回到漫步'
        )
      : null;
    const paint = (html) => {
      if ($('#sheet').hidden) openSheet(html, step, origin);
      else rerenderSheet(html);
    };
    paint(
      sourceHTML(n, src, D.items[itemId] || Object.assign({ content_status: w.content_status }, w)) +
        (D.items[itemId] ? '' : LOADING)
    );
    if (D.items[itemId]) return;
    L.loadItem(itemId).then(
      (it) => {
        if (curStep() === step && !$('#sheet').hidden)
          paint(sourceHTML(n, s || { item_id: it.id, title: it.title, url: it.url, source_name: it.source_name }, it));
      },
      (err) => {
        if (curStep() === step && !$('#sheet').hidden)
          paint(sourceHTML(n, src, Object.assign({ content_status: w.content_status }, w)) + errLine(err, false));
      }
    );
  }

  // ── 卡、案例 ──────────────────────────────
  function cardHTML(c, { inStroll, noPath, verbs } = {}) {
    const pts = cardPoints(c),
      items = cardItems(c);
    const cases = (c.used_in || []).map((u) => Object.assign({}, u, { d: D.case_details[u.id] })).filter((u) => u.d);
    return `
      <div class="k"><span>${X.kindLabel[c.card_kind] || '卡'}</span><span class="en">card</span><span>${pts.length} 条知识点</span><span>${items.length} 篇来源</span>${c.new ? '<span>今天新长</span>' : ''}${c.fresh ? '<span>这周新鲜</span>' : ''}</div>
      <h2>${esc(c.name)}</h2>
      ${noPath ? '' : `<div class="sub"><span class="path">${c.path.map(esc).join(' › ')}</span>${c.name_en ? `<span class="en">${esc(c.name_en)}</span>` : ''}</div>`}${verbs || ''}
      ${c.lead ? `<p>${esc(c.lead)}</p>` : c.definition ? `<p>${esc(c.definition)}</p>` : ''}
      ${c.facets.map((f) => `<div class="facet"><div class="fh">${esc(f.label)}</div>${f.points.map(pointHTML).join('')}</div>`).join('')}
      <h4>来源</h4>${
        items.length
          ? `<ul class="rel">${items
              .map((it) => {
                const n = nOfItem(it.id);
                return `<li><a href="#" data-item="${it.id}">${esc(short(it.title, 48))}</a><i>${esc(it.source_name)} · ${fmtDate(it.published_at)}${n !== null ? ` · [${n}]` : ''}</i></li>`;
              })
              .join('')}</ul>`
          : '<p class="mono" style="font-size:12.5px;color:var(--ink-2)">出自你的成稿，没有单独的篇目。</p>'
      }
      ${cases.length ? `<h4>用在案例里</h4><ul class="rel">${cases.map((u) => `<li><a href="#" data-case="${u.id}">${esc(u.team)} · ${esc(u.d.title)}</a></li>`).join('')}</ul>` : ''}
      ${inStroll ? '' : `<h4>下一站</h4>${nextList(neighbours(c))}<div class="acts"><button class="btn" data-stroll="${c.id}">去漫游 →</button></div>`}`;
  }
  // 卡 → 底片。详情按需读（连同它用在的案例），读的时候底片里先写一行
  function openCard(id, el) {
    const origin = el
      ? originFrom(
          el,
          S.view === 'home'
            ? returnLabel(el)
            : S.view === 'lib'
              ? '回到资料库'
              : S.view === 'explore'
                ? '回到探索'
                : S.view === 'topics'
                  ? topicsBack()
                  : S.view === 'studio'
                    ? '回到成果'
                    : '回到漫步'
        )
      : null;
    const step = { kind: 'card', id, label: (D.cards[id] || poolCard(id) || {}).name || id };
    if (D.cards[id]) {
      openSheet(cardHTML(D.cards[id]), step, origin);
      return;
    }
    openSheet(LOADING, step, origin);
    loadCard(id).then(
      (c) => {
        if (curStep() === step && !$('#sheet').hidden) rerenderSheet(cardHTML(c));
      },
      (err) => {
        if (curStep() !== step) return;
        rerenderSheet(errLine(err));
        wireRetry($('#sheet-body'), () => sheetLoad(step, () => loadCard(id), cardHTML));
      }
    );
  }
  function caseHTML(d) {
    return `<div class="k"><span>案例</span><span class="en">practice</span><span>${esc(d.team)}</span>${d.published_at ? `<span>${fmtDate(d.published_at)}</span>` : ''}</div>
      <h2>${d.item ? `<a href="${esc(d.item.url)}" target="_blank" rel="noopener">${esc(d.title)} ↗</a>` : esc(d.title)}</h2>
      <div class="sub">${d.focus ? `<span>${{ build: '搭建', eval: '测评', bg: '背景' }[d.focus] || d.focus}</span>` : ''}${d.item ? `<a href="${esc(d.item.url)}" target="_blank" rel="noopener">在原文里看 ↗</a>` : ''}</div>
      ${d.fields.map((f) => `<div class="facet"><div class="fh">${esc(f.label)}</div>${f.points.map(pointHTML).join('')}</div>`).join('')}
      ${d.cards && d.cards.length ? `<h4>用到的卡</h4><ul class="rel">${d.cards.map((c) => `<li><a href="#" data-card="${c.id}">${esc(c.name)}</a><i>${esc(c.card_kind_label)}</i></li>`).join('')}</ul>` : ''}`;
  }
  // 案例 → 底片。详情按需读
  function openCase(id, el) {
    const origin = el
      ? originFrom(
          el,
          S.view === 'home'
            ? returnLabel(el)
            : S.view === 'lib'
              ? '回到资料库'
              : S.view === 'explore'
                ? '回到探索'
                : S.view === 'topics'
                  ? topicsBack()
                  : S.view === 'studio'
                    ? '回到成果'
                    : '回到漫步'
        )
      : null;
    const step = {
      kind: 'case',
      id,
      label: short((D.case_details[id] || D.cases.find((c) => c.id === id) || {}).title || '案例', 18),
    };
    if (D.case_details[id]) {
      openSheet(caseHTML(D.case_details[id]), step, origin);
      return;
    }
    openSheet(LOADING, step, origin);
    sheetLoad(step, () => L.loadCase(id), caseHTML);
  }

  // ── 下一站 ────────────────────────────────
  function hashN(s) {
    let h = 2166136261;
    for (const ch of String(s)) {
      h ^= ch.codePointAt(0);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }
  // 附近能走的卡：在树上所有的卡里找共用来源、共用案例、同一支的；再带一张随风带来的（另一片里这周新长的）。没读过详情的卡只知道位置
  function neighbours(c, exclude) {
    const POOL = cardPool(),
      myItems = new Set(cardItems(c).map((i) => i.id)),
      myCases = new Set((c.used_in || []).map((u) => u.id)),
      myBranch = c.path.slice(0, -1).join('›');
    const out = [];
    for (const o of POOL) {
      if (o.id === c.id || (exclude && exclude.has(o.id))) continue;
      const reasons = [];
      const shared = cardItems(o).filter((i) => myItems.has(i.id));
      if (shared.length) reasons.push({ kind: 'source', label: `共用来源《${short(shared[0].title, 20)}》` });
      const cases = (o.used_in || []).filter((u) => myCases.has(u.id));
      if (cases.length) reasons.push({ kind: 'case', label: `都用在案例「${short(cases[0].title, 16)}」` });
      if (o.path.slice(0, -1).join('›') === myBranch && o.path.length)
        reasons.push({ kind: 'branch', label: `同一支：${c.path[c.path.length - 2] || c.path[0]}` });
      if (!reasons.length) continue;
      out.push({
        card: o,
        reasons,
        weight: reasons.reduce((a, r) => a + (r.kind === 'source' ? 5 : r.kind === 'case' ? 3 : 2), 0),
      });
    }
    out.sort((a, b) => b.weight - a.weight);
    const picked = out.slice(0, 4);
    const wind = POOL.filter(
      (o) =>
        o.id !== c.id &&
        o.path[0] !== c.path[0] &&
        (o.fresh || o.new) &&
        !(exclude && exclude.has(o.id)) &&
        !picked.find((p) => p.card.id === o.id)
    );
    if (wind.length)
      picked.push({
        card: wind[hashN(c.id + S.trail.length) % wind.length],
        reasons: [{ kind: 'wind', label: '随风带来：另一片里这周新长的' }],
        weight: 0,
      });
    if (picked.length < 3) {
      const far = POOL.filter(
        (o) =>
          o.id !== c.id &&
          o.path[0] === c.path[0] &&
          !(exclude && exclude.has(o.id)) &&
          !picked.find((p) => p.card.id === o.id)
      ).sort((a, b) => pointCount(b) - pointCount(a));
      for (const o of far) {
        if (picked.length >= 3) break;
        picked.push({ card: o, reasons: [{ kind: 'branch', label: `同一片：${o.path[0]}` }], weight: 0 });
      }
    }
    return picked;
  }
  function nextList(nb) {
    if (!nb.length) return '<p class="mono" style="font-size:12.5px;color:var(--ink-3)">这附近暂时没有别的株。</p>';
    return nb
      .map(
        (n) =>
          `<li><a href="#" data-stop="${n.card.id}"><span class="body"><span class="why ${n.reasons[0].kind}">${n.reasons.map((r) => esc(r.label)).join(' · ')}</span><span class="nm">${esc(n.card.name)}<span>${pointCount(n.card)} 条</span></span><span class="tease">${esc(tease(n.card))}</span></span></a></li>`
      )
      .join('');
  }

  // ── 漫步 ──────────────────────────────────
  function worldOrder() {
    const groups = new Map();
    for (const c of cardPool()) {
      const k = c.path.join('›');
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(c);
    }
    const order = [];
    for (const k of [...groups.keys()].sort())
      for (const c of groups.get(k).sort((a, b) => (a.name > b.name ? 1 : -1))) order.push(c);
    return order;
  }
  function buildStrip(order, currentId) {
    const el = $('#strip');
    el.innerHTML = (order || S.world)
      .map(
        (c) =>
          `<button class="w${c.id === currentId ? ' now' : ''}" data-stop="${c.id}">${esc(c.name)}<small>${pointCount(c)}</small></button>`
      )
      .join('');
  }
  function enterStroll(cardId, from, keep) {
    const c = poolCard(cardId) || NEWCARDS[0];
    if (!c) return;
    S.strollFrom = from || S.view;
    if (S.view === 'home' && !document.body.classList.contains('locked')) S.scrollY = window.scrollY;
    if (!$('#sheet').hidden) {
      $('#sheet').hidden = true;
      $('#sheet').classList.remove('open');
      $('#scrim').hidden = true;
      $('#scrim').classList.remove('on');
    }
    S.view = 'stroll';
    document.body.dataset.view = 'stroll';
    document.body.classList.add('locked');
    $('#stroll').hidden = false;
    $('#topic').hidden = true;
    if (!S.world) {
      S.world = worldOrder();
      buildStrip();
    }
    $('#library').hidden = true;
    $('#explore').hidden = true;
    $('#topics').hidden = true;
    $('#studio').hidden = true;
    $('#settings').hidden = true;
    const last = S.trail[S.trail.length - 1];
    if (!keep || !last)
      routeReset(S.strollFrom === 'lib' ? '资料库' : S.strollFrom === 'explore' ? '探索 › 漫游' : '今天的简报');
    S.routeKeep = true;
    paintSaveTrail();
    S.stop = null;
    S.prevStop = null;
    navShow(false);
    const same = keep && last && last.step.kind === 'card' && last.step.id === c.id;
    if (same)
      goStop(c.id, null, false); // 地形图上已经到了这一站：只打开，不再记一遍
    else goStop(c.id, keep ? { kind: 'pick', label: '阅读这张卡' } : { kind: 'start', label: '起点' });
  }
  function leaveStroll(keep) {
    S.routeKeep = !!keep; // 离开了文字页这条路线就收了，下次从外面进来新开一条；去地形图的门除外
    if (S.strollFrom === 'lib' || S.strollFrom === 'explore') {
      S.view = S.strollFrom;
      document.body.dataset.view = S.strollFrom;
      $('#stroll').hidden = true;
      $(S.strollFrom === 'lib' ? '#library' : '#explore').hidden = false;
      document.body.classList.add('locked');
      navShow(true);
      return;
    }
    S.view = 'home';
    document.body.dataset.view = 'home';
    $('#stroll').hidden = true;
    document.body.classList.remove('locked');
    window.scrollTo(0, S.scrollY);
    updateScene();
    scrub();
    navShow(true);
  }
  // 看地貌：带着现在这张卡回地形图。地形图已经在页上就说一声让它飞过去；还没生成的话，它起飞时自己读 S.wanderFocus（整条路线第 2 批再接）
  function seeMap() {
    if (S.stop && S.stop.id) goMap(S.stop.id);
  }
  function goMap(id, fresh) {
    if (fresh) S.routeKeep = false; // 从外面进来的：新开一条路线
    // 地形图已经在页面上（哪怕正被别的空间盖着）就跟它说一声，回去就飞；还没生成（或在生成）就把卡号放着，它起飞时自己读
    const frame = $('#wander-frame');
    const alive = frame && frame.contentWindow && frame.contentWindow.__wander;
    if (S.view === 'stroll') leaveStroll(true);
    if (alive) frame.contentWindow.postMessage({ type: 'hub:focus', id }, '*');
    else S.wanderFocus = { id, t: Date.now() };
    if (location.hash !== '#/exp/wander') location.hash = '#/exp/wander';
  }
  // 镜头：不管多远，0.52 秒滑到位
  let stripAnim = 0;
  function slideStrip(target) {
    const strip = $('.strip');
    cancelAnimationFrame(stripAnim);
    if (REDUCE) {
      strip.scrollLeft = target;
      return;
    }
    const from = strip.scrollLeft,
      t0 = performance.now(),
      dur = 520;
    const step = (now) => {
      const k = Math.min(1, (now - t0) / dur),
        e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      strip.scrollLeft = from + (target - from) * e;
      if (k < 1) stripAnim = requestAnimationFrame(step);
    };
    stripAnim = requestAnimationFrame(step);
  }
  // 到一处：先用手上有的（树上的轻卡或详情）画，详情没读过就读，读到了重画
  function goStop(cardId, via, push = true) {
    const c = poolCard(cardId);
    if (!c) return;
    S.prevStop = S.stop;
    S.stop = c;
    if (push) pushTrail({ kind: 'card', id: c.id, label: c.name }, via);
    const nb = neighbours(c, new Set([S.prevStop && S.prevStop.id].filter(Boolean)));
    S.sugg = nb;
    S.suggIdx = -1;
    buildStrip(orderAround(c, nb), c.id);
    renderStop(c, nb);
    renderTrail();
    $('#stop-body').scrollTop = 0;
    const w = $(`#strip .w[data-stop="${c.id}"]`);
    if (w) {
      const strip = $('.strip');
      strip.scrollLeft = w.offsetLeft + w.offsetWidth / 2 - strip.clientWidth / 2;
    } // 整条刚重排：直接对中，不滑
    if (D.cards[c.id]) return;
    loadCard(c.id).then(
      (d) => {
        if (S.view !== 'stroll' || !S.stop || S.stop.id !== c.id) return;
        NEWCARDS.forEach((x, i) => {
          if (x.id === c.id) NEWCARDS[i] = d;
        });
        S.stop = d;
        const n2 = neighbours(d, new Set([S.prevStop && S.prevStop.id].filter(Boolean)));
        S.sugg = n2;
        S.suggIdx = -1;
        renderStop(d, n2);
      },
      (err) => {
        if (S.view === 'stroll' && S.stop && S.stop.id === c.id)
          $('#stop-body').insertAdjacentHTML(
            'beforeend',
            `<div class="stop-inner"><div>${errLine(err)}</div><aside class="margin"></aside></div>`
          );
        wireRetry($('#stop-body'), () => goStop(c.id, null));
      }
    );
  }
  // 为什么在这里：怎么来的，和上一张什么关系。原来的「和上一张的关系」并进这一行，放在卡片头上
  function trailPrev() {
    const t = S.trail;
    for (let i = t.length - 2; i >= 0; i--) if (t[i].step.kind === 'card') return poolCard(t[i].step.id) || null;
    return null;
  }
  function whyHTML(prev, c, via) {
    const how = via && via.label ? via.label : '',
      parts = [];
    const branchOf = (x) => x.path[x.path.length - 2] || x.path[0];
    if (!prev) parts.push(how && how !== '起点' ? `这是这次的起点：${how}` : '这是这次的起点');
    else {
      if (/^(共用|都用在|同一支|随风)/.test(how)) parts.push(`从「${short(prev.name, 16)}」的下一站点过来：${how}`);
      else if (how === '下一站') parts.push(`从「${short(prev.name, 16)}」的下一站点过来`);
      else if (how === '在条上点到的') parts.push(`在横条上从「${short(prev.name, 16)}」点过来`);
      else if (/^回到/.test(how)) parts.push(how);
      else if (how === '阅读这张卡') parts.push(`在地形图上读到这张卡，上一站是「${short(prev.name, 16)}」`);
      else parts.push(how ? `${how}，从「${short(prev.name, 16)}」过来` : `从「${short(prev.name, 16)}」过来`);
      const ai = cardItems(prev),
        bi = cardItems(c),
        shared = bi.filter((i) => ai.some((x) => x.id === i.id));
      parts.push(
        shared.length
          ? `两张共用来源：${shared.map((i) => `《${short(i.title, 18)}》`).join('、')}`
          : '两张没有共同的来源'
      );
      parts.push(
        branchOf(prev) === branchOf(c)
          ? `长在同一支「${branchOf(c)}」上`
          : `一张在「${branchOf(prev)}」，一张在「${branchOf(c)}」`
      );
      const cases = (c.used_in || []).filter((u) => (prev.used_in || []).some((x) => x.id === u.id));
      if (cases.length) parts.push(`都用在案例「${short(cases[0].title, 18)}」`);
    }
    return `<p class="whyhere mono"><span>为什么在这里</span>${parts.map(esc).join('；')}。</p>`;
  }
  // 横条按关联排：这张卡在正中；紧挨着它的是下一站那几张（共用来源、共用案例的），再往外是同一支的卡，最外面是别的支
  // （目录里排在前面的支在左，排在后面的在右）。左右交替放，离正中越近关联越近。每换一站整条重排
  function orderAround(c, nb) {
    const base = S.world || (S.world = worldOrder());
    const myBranch = c.path.slice(0, -1).join('›');
    const related = (nb || []).map((n) => n.card).filter((o) => o.id !== c.id),
      relatedIds = new Set(related.map((o) => o.id));
    const centreOut = related.concat(
      base.filter((o) => o.id !== c.id && !relatedIds.has(o.id) && o.path.slice(0, -1).join('›') === myBranch)
    );
    const L = [],
      R = [];
    centreOut.forEach((o, i) => (i % 2 ? L : R).push(o));
    L.reverse();
    const idx = base.findIndex((o) => o.id === c.id);
    const other = (o) => o.path.slice(0, -1).join('›') !== myBranch && !relatedIds.has(o.id);
    return base
      .slice(0, idx)
      .filter(other)
      .concat(L, [c], R, base.slice(idx + 1).filter(other));
  }
  function renderStop(c, nb) {
    const pts = cardPoints(c),
      items = cardItems(c),
      t = S.trail,
      step = t.filter((x) => x.step.kind === 'card').length;
    const cases = (c.used_in || []).map((u) => Object.assign({}, u, { d: D.case_details[u.id] })).filter((u) => u.d);
    const prev = S.prevStop || trailPrev(),
      via = t.length ? t[t.length - 1].via : null;
    $('#stop-body').innerHTML = `<div class="stop-inner"><div>
      <div class="kicker"><span>${X.kindLabel[c.card_kind] || '卡'}</span><span>${pointCount(c)} 条知识点</span><span>${items.length} 篇来源</span>${c.new ? '<span>今天新长</span>' : ''}${c.fresh ? '<span>这周新鲜</span>' : ''}<span class="stopn">stop ${step}</span></div>
      <h2>${esc(c.name)}</h2>
      <div class="sub"><span>${c.path.map(esc).join(' › ')}</span>${c.name_en ? `<span class="en">${esc(c.name_en)}</span>` : ''}</div>
      ${whyHTML(prev, c, via)}
      ${c.lead ? `<p>${esc(c.lead)}</p>` : c.definition ? `<p>${esc(c.definition)}</p>` : ''}
      ${c.light ? `<p class="boot mono">正在读今天的库…</p>` : c.facets.map((f) => `<div class="facet"><div class="fh">${esc(f.label)}</div>${f.points.slice(0, 3).map(pointHTML).join('')}${f.points.length > 3 ? `<button class="more-btn" data-more="${f.key}">展开其余 ${f.points.length - 3} 条</button>` : ''}</div>`).join('')}
      ${
        items.length
          ? `<h4 class="mono" style="font-size:12px;color:var(--ink-3);margin:22px 0 6px">[ 来源 ]</h4><ul class="rel" style="font-size:13.5px;color:var(--ink-2);list-style:none;padding:0">${items
              .map((it) => {
                const n = nOfItem(it.id);
                return `<li><a href="#" data-item="${it.id}" style="color:var(--ink)">${esc(short(it.title, 48))}</a><i style="display:block;font-style:normal;font-size:12px;color:var(--ink-3)">${esc(it.source_name)} · ${fmtDate(it.published_at)}${n !== null ? ` · [${n}]` : ''}</i></li>`;
              })
              .join('')}</ul>`
          : ''
      }
      ${cases.length ? `<h4 class="mono" style="font-size:12px;color:var(--ink-3);margin:22px 0 6px">[ 用在案例里 ]</h4><ul class="rel" style="font-size:13.5px;list-style:none;padding:0">${cases.map((u) => `<li><a href="#" data-case="${u.id}" style="color:var(--ink)">${esc(u.team)} · ${esc(u.d.title)}</a></li>`).join('')}</ul>` : ''}
      <div class="next"><div class="h"><span>下一站</span><span class="en">where to next · 按 1–${nb.length}</span></div><ol>${nextList(nb)}</ol></div>
      <div class="hintline">数字键或 → 在去处之间走，← 回上一处，Esc 离开。上面横条里离这张卡越近的、关联越近，点名字就换到那张卡。</div>
    </div><aside class="margin"></aside></div>`;
  }

  // ── 来路 ──────────────────────────────────
  // 地形图那边把站记进同一条路线：账只有这一本（S.trail + S.trailSync，写进库），地形图自己只留站号画线。
  // 从外面进了地形图（路线已经收了）就新开一条；已经是最后一站的不重记（比如从文字页回来看地貌）
  const route = {
    arrive(id, label, via) {
      if (!S.routeKeep) {
        routeReset('探索 › 漫游');
        S.routeKeep = true;
      }
      const last = S.trail[S.trail.length - 1],
        v = via ? { kind: 'pick', label: via } : null;
      if (last.step.kind === 'card' && last.step.id === id) {
        if (v) last.via = v;
      } else {
        S.trail.push({ step: { kind: 'card', id, label }, via: v });
        if (S.trail.length > 1 + MAX_STOPS) S.trail.splice(1, 1);
      }
      trailPage();
      scheduleTrailSync();
      if (S.view === 'stroll') renderTrail();
      return route.stops();
    },
    stops: () => S.trail.filter((t) => t.step.kind === 'card').map((t) => t.step.id),
    back(i) {
      // 地形图上来路回到第 i 站（从 0 数）：后面的站不要了
      const head = S.trail[0] && S.trail[0].step.kind === 'brief' ? S.trail.slice(0, 1) : [];
      S.trail = head.concat(S.trail.filter((t) => t.step.kind === 'card').slice(0, i));
      trailPage();
      scheduleTrailSync();
      if (S.view === 'stroll') renderTrail();
      return i;
    },
    leave(keep) {
      S.routeKeep = !!keep;
    }, // 离开地形图：去的是文字页就接着走，去了别处这条就收了
  };
  // 来路只在这次打开里；走过两站就另记进库（足迹），之后每多一站整条重发。「保存足迹」把它留成永久的，没保存的 30 天后清。「我的 › 足迹」点一条从最后一站接着走（openTrail）
  S.trailSync = S.trailSync || { id: null, saved: false, t: 0 };
  // 记进库的只有树上真的地方：一张在树上的卡、一处来源、一个案例。表单底片（沉淀、研究、报告目录）也推到来路里，但不是走过的站
  const realStop = (s) =>
    s.kind === 'source'
      ? true
      : s.kind === 'case'
        ? !!s.id
        : s.kind === 'card'
          ? !!(
              s.id &&
              window.HUB.library &&
              window.HUB.library.TREE &&
              window.HUB.library.TREE.some((r) => r.n.id === s.id && r.n.kind === 'card')
            )
          : false;
  const walkSteps = () =>
    S.trail
      .filter((t) => t.step.kind !== 'brief' && realStop(t.step))
      .map((t) => ({
        kind: t.step.kind,
        label: t.step.label || '',
        ref:
          t.step.kind === 'card' || t.step.kind === 'case'
            ? { id: t.step.id || '' }
            : t.step.kind === 'source'
              ? { n: t.step.n || 0, issue: t.step.issue || '' }
              : {},
        via: t.via && t.via.label ? t.via.label : '',
      }));
  const MAX_STOPS = 15; // 来路只留最近 15 站；开头那一格（探索 › 漫游）永远留着
  function trailPage() {
    if (S.trailSync) S.trailSync.page = S.view === 'stroll' ? 'text' : 'map';
  } // 这一站是在哪一页走的
  function pushTrail(step, via) {
    S.trail.push({ step, via });
    if (S.trail.length > 1 + MAX_STOPS) S.trail.splice(1, 1);
    trailPage();
    scheduleTrailSync();
  }
  function routeReset(label) {
    S.trail = [{ step: { kind: 'brief', label }, via: null }];
    S.trailSync = { id: null, saved: false, t: 0, page: '' };
  }
  function scheduleTrailSync() {
    clearTimeout(S.trailSync.t);
    S.trailSync.t = setTimeout(syncTrail, 1500);
    paintSaveTrail();
  }
  function syncTrail() {
    const steps = walkSteps();
    if (steps.length < 2) {
      paintSaveTrail();
      return;
    }
    const sync = S.trailSync;
    const page = sync.page || '';
    (sync.id
      ? API.send('PUT', `/trails/${sync.id}`, { steps, page })
      : API.send('POST', '/trails', { steps, page })
    ).then(
      (r) => {
        if (S.trailSync !== sync) return;
        if (r && r.id) {
          sync.id = r.id;
          sync.saved = !!r.saved;
        }
        paintSaveTrail();
      },
      () => {}
    );
  }
  function paintSaveTrail() {
    const b = $('#save-trail');
    if (!b) return;
    const sync = S.trailSync,
      n = walkSteps().length,
      on = !!sync.saved;
    b.setAttribute('aria-pressed', String(on));
    b.disabled = n < 2;
    b.textContent = on ? '已保存 · 取消' : n < 2 ? '保存足迹' : sync.id ? '保存足迹' : '正在记…';
    if (n < 2) b.title = '走过两站才能存';
    else b.removeAttribute('title');
  }
  function saveTrail() {
    const sync = S.trailSync;
    if (!sync.id) {
      if (sync.t) {
        clearTimeout(sync.t);
        toast('还在记，再点一下。');
      }
      return;
    }
    const on = !sync.saved;
    API.send('PATCH', `/trails/${sync.id}`, { saved: on }).then(
      (r) => {
        if (S.trailSync !== sync) return;
        sync.saved = !!r.saved;
        paintSaveTrail();
        toast(on ? '足迹存下了，在「我的 › 足迹」里。' : '不保存了，30 天后清掉。');
      },
      (e) => toast(`足迹没存上：${e && e.message ? e.message : e}`)
    );
  }
  function openTrail(id) {
    API.get('/trails').then(
      (r) => {
        const t = ((r && r.trails) || []).find((x) => x.id === id);
        if (!t) {
          toast('这条足迹不在了。');
          return;
        }
        const step = (s) =>
          s.kind === 'card' || s.kind === 'case'
            ? { kind: s.kind, id: (s.ref || {}).id, label: s.label }
            : s.kind === 'source'
              ? { kind: 'source', n: (s.ref || {}).n, issue: (s.ref || {}).issue, label: s.label }
              : { kind: s.kind || 'other', label: s.label };
        const from = t.steps
          .filter((s) => s.kind !== 'brief')
          .map((s) => ({ step: step(s), via: s.via ? { kind: 'pick', label: s.via } : null }));
        const last = [...from].reverse().find((x) => x.step.kind === 'card' && poolCard(x.step.id));
        if (!last) {
          toast('这条足迹上的卡现在打不开。');
          return;
        }
        S.trail = [{ step: { kind: 'brief', label: '探索 › 漫游' }, via: null }, ...from];
        S.trailSync = { id: t.id, saved: !!t.saved, t: 0, page: t.page || '' };
        S.routeKeep = true;
        if (t.page === 'map') {
          goMap(last.step.id);
          return;
        } // 是在地形图上走的：回地形图，落在最后一站
        enterStroll(last.step.id, S.view === 'home' ? 'lib' : S.view, true); // 路线就是刚放回去的那条，这张卡是最后一站，不再记
        renderTrail();
        renderThread();
        paintSaveTrail();
      },
      (e) => toast(`足迹没读出来：${e && e.message ? e.message : e}`)
    );
  }
  function popTrail() {
    if (S.trail.length > 1) S.trail.pop();
  }
  let trailAnim = 0;
  // 和下面横条同一种滑法：不管多远，0.52 秒滑到最新一站；没有滚动条，滚轮上下就是左右
  function slideTrail() {
    const el = $('#trail');
    cancelAnimationFrame(trailAnim);
    const to = Math.max(0, el.scrollWidth - el.clientWidth);
    if (REDUCE || to <= el.scrollLeft) {
      el.scrollLeft = to;
      return;
    }
    const from = el.scrollLeft,
      t0 = performance.now(),
      dur = 520;
    const step = (now) => {
      const k = Math.min(1, (now - t0) / dur),
        e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      el.scrollLeft = from + (to - from) * e;
      if (k < 1) trailAnim = requestAnimationFrame(step);
      else el.scrollLeft = Math.max(to, el.scrollWidth - el.clientWidth);
    };
    trailAnim = requestAnimationFrame(step);
  }
  function renderTrail() {
    const el = $('#trail'),
      head = $('#trail-head');
    const atEnd = el.scrollLeft + el.clientWidth >= el.scrollWidth - 8;
    const btn = (t, i, cur) =>
      `<button class="${cur ? 'cur' : ''}" data-trail="${i}" title="${esc(t.step.label)}">${esc(short(t.step.label, 18))}</button>`;
    // 开头那一格钉在最左边，不跟着滑，也不会被后面的站挤走
    if (head) head.innerHTML = S.trail.length ? btn(S.trail[0], 0, S.trail.length === 1) : '';
    el.innerHTML = S.trail
      .slice(1)
      .map((t, j) => {
        const i = j + 1,
          cur = i === S.trail.length - 1,
          via = t.via ? `<span class="why">${esc(short(t.via.label, 22))}</span>` : '';
        return `<span class="sep">›</span>${via}${btn(t, i, cur)}`;
      })
      .join('');
    const k = $('.stroll-k');
    if (k) k.hidden = S.trail.length > 2;
    if (atEnd || S.trail.length <= 2) slideTrail();
  }
  function renderThread() {
    const th = $('#thread');
    th.innerHTML = '';
    const n = S.trail.length;
    if (!n) return;
    S.trail.forEach((t, i) => {
      const b = document.createElement('button');
      b.style.top = 70 + i * 64 + 'px';
      b.className = i === n - 1 ? 'now' : 'done';
      b.title = t.step.label;
      b.textContent = ' ';
      b.dataset.trail = i;
      b.setAttribute('aria-label', `回到：${t.step.label}`);
      th.appendChild(b);
    });
    const cap = document.createElement('span');
    cap.className = 'cap';
    cap.style.top = 70 + (n - 1) * 64 + 18 + 'px';
    cap.textContent = `第 ${n} 步`;
    th.appendChild(cap);
  }
  function goTrail(i) {
    const t = S.trail[i];
    if (!t) return;
    S.trail = S.trail.slice(0, i + 1);
    scheduleTrailSync(); // 往回走再往前，走的就是另一条了，整条重发
    if (t.step.kind === 'card' && S.view === 'stroll') {
      S.prevStop = null;
      goStop(t.step.id, null);
    } else if (t.step.kind === 'source') openSource(t.step.n, null, t.step.issue);
    else if (t.step.kind === 'card') openCard(t.step.id, null);
    else if (t.step.kind === 'case') openCase(t.step.id, null);
    else {
      if (S.view === 'stroll') leaveStroll();
      else closeSheet();
    }
  }

  // ── 提示 ──────────────────────────────────
  function toast(msg) {
    const t = $('#toast');
    t.textContent = msg;
    t.hidden = false;
    t.classList.add('show');
    clearTimeout(S.toastT);
    S.toastT = setTimeout(() => {
      t.classList.remove('show');
      setTimeout(() => {
        t.hidden = true;
      }, 300);
    }, 2200);
  }

  // ── 事件 ──────────────────────────────────
  function bind() {
    document.addEventListener('click', (e) => {
      const t = e.target,
        stop = (sel) => {
          const el = t.closest(sel);
          return el && el !== document.body && el !== document.documentElement ? el : null;
        };
      let el;
      if ((el = stop('[data-sentence]'))) {
        e.preventDefault();
        returnToSentence(el);
        return;
      }
      if ((el = stop('[data-back]'))) {
        e.preventDefault();
        if (el.closest('#sheet')) {
          if (!$('#sheet').hidden) closeSheet();
          return;
        }
        if (!$('#sheet').hidden) closeSheet();
        return;
      } // 底片里的「← 回到…」只关底片
      if ((el = stop('.cite[data-n]'))) {
        e.preventDefault();
        openSource(+el.dataset.n, el, el.closest('[data-issue]') ? el.closest('[data-issue]').dataset.issue : null);
        return;
      }
      if ((el = stop('[data-card]'))) {
        e.preventDefault();
        if (S.view === 'lib') {
          location.hash = '#/lib/card/' + el.dataset.card;
          return;
        }
        openCard(el.dataset.card, el);
        return;
      }
      if ((el = stop('[data-case]'))) {
        e.preventDefault();
        openCase(el.dataset.case, el);
        return;
      }
      if ((el = stop('[data-item]'))) {
        e.preventDefault();
        if (S.view === 'lib') {
          location.hash = '#/lib/item/' + el.dataset.item;
          return;
        }
        openItem(el.dataset.item, el);
        return;
      }
      if ((el = stop('[data-stop]'))) {
        e.preventDefault();
        if (S.view !== 'stroll') enterStroll(el.dataset.stop);
        else {
          const r = el.classList.contains('w') ? '在条上点到的' : '下一站';
          goStop(el.dataset.stop, { kind: 'pick', label: r });
        }
        return;
      }
      if ((el = stop('[data-gowander]'))) {
        e.preventDefault();
        goMap(el.dataset.gowander, true);
        return;
      }
      // 从外面（资料库、搜索的弹层）进漫游只有一个门：去漫游，落到地形图上这张卡，新开一条路线。从地形图打开的弹层里，这个按钮由地形图那一侧接管成「去文字页接着走」
      if ((el = stop('[data-stroll]'))) {
        e.preventDefault();
        if (!$('#sheet').hidden) closeSheet(true);
        goMap(el.dataset.stroll, true);
        return;
      }
      if ((el = stop('[data-trail]'))) {
        e.preventDefault();
        goTrail(+el.dataset.trail);
        return;
      }
      if ((el = stop('[data-go]'))) {
        e.preventDefault();
        go(el.dataset.go);
        return;
      }
      // 漫步里「展开其余 N 条」；名单末尾的「更早的」（也是 data-more）归 library.js
      if ((el = stop('.facet [data-more]'))) {
        e.preventDefault();
        const host = el.closest('.facet');
        host.querySelectorAll('.pt').forEach((x, i) => {
          if (i >= 3) x.hidden = false;
        });
        el.remove();
        return;
      }
      if ((el = stop('[data-common]'))) {
        e.preventDefault();
        if (window.HUB.common)
          window.HUB.common.show({ search: '#palette', chat: '#chat', tasks: '#tasks' }[el.dataset.common]);
        return;
      }
      if ((el = stop('[data-theme]'))) {
        turnPaper(el);
        return;
      }
    });
    const citeLive = (e) => {
      const el = e.target.closest && e.target.closest('.cite[data-n]');
      if (el) showNote(+el.dataset.n, el);
    };
    $('#page').addEventListener('pointerover', citeLive);
    $('#page').addEventListener('focusin', citeLive);
    $('#page').addEventListener('pointerout', (e) => {
      const el = e.target.closest && e.target.closest('.cite[data-n]');
      if (el) hideNote();
    });
    $('#page').addEventListener('focusout', (e) => {
      if (e.target.closest && e.target.closest('.cite[data-n]')) hideNote();
    });
    $('#scrim').addEventListener('click', closeSheet);
    // 漫步条上的「保存足迹」是真的：走过两站记进库，点一下留成永久的，再点取消
    $('#save-trail').onclick = saveTrail;
    paintSaveTrail();
    $('#leave-stroll').onclick = leaveStroll;
    $('#see-map').onclick = seeMap;
    // 来路和那一条卡名：鼠标滚轮上下滚就横向滚
    const hscroll = (el, onStart) =>
      el.addEventListener(
        'wheel',
        (e) => {
          if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
            e.preventDefault();
            if (onStart) onStart();
            el.scrollLeft += e.deltaY;
          }
        },
        { passive: false }
      );
    hscroll($('#trail'), () => cancelAnimationFrame(trailAnim));
    hscroll($('.strip'), () => cancelAnimationFrame(stripAnim));
    // 来路本来停在最末（最新一站看得见）时，宽度一变就接着贴住最末；翻到前面看旧站了就不动
    const trailEl = $('#trail');
    trailEl.addEventListener(
      'scroll',
      () => {
        trailEl.dataset.end = trailEl.scrollLeft + trailEl.clientWidth >= trailEl.scrollWidth - 8 ? '1' : '0';
      },
      { passive: true }
    );
    if (window.ResizeObserver)
      new ResizeObserver(() => {
        if (trailEl.dataset.end === '1') trailEl.scrollLeft = trailEl.scrollWidth;
      }).observe(trailEl);
    $('#spaces').addEventListener('click', (e) => {
      const a = e.target.closest('[data-go]');
      if (!a) return;
      e.preventDefault();
      go(a.dataset.go);
    });

    document.addEventListener('keydown', (e) => {
      if (e.target instanceof Element && e.target.matches('input, textarea')) return;
      if (e.key === 'Escape') {
        if (!$('#sheet').hidden) {
          closeSheet();
          return;
        }
        if (S.view === 'stroll') {
          leaveStroll();
          return;
        }
        if (S.view === 'lib') {
          if (window.HUB && window.HUB.library && window.HUB.library.esc()) e.preventDefault();
          return;
        }
        if (S.view === 'explore') {
          if (window.HUB && window.HUB.explore && window.HUB.explore.esc()) e.preventDefault();
          return;
        }
        if (S.view === 'topics') {
          if (window.HUB && window.HUB.topics && window.HUB.topics.esc()) e.preventDefault();
          return;
        }
        if (S.view === 'studio') {
          if (window.HUB && window.HUB.studio && window.HUB.studio.esc()) e.preventDefault();
          return;
        }
        if (window.HUB && window.HUB.common && window.HUB.common.esc()) {
          e.preventDefault();
          return;
        }
        hideNote();
        return;
      }
      if (S.view === 'stroll' && S.sugg.length) {
        if (/^[1-9]$/.test(e.key)) {
          const i = +e.key - 1;
          if (S.sugg[i]) {
            e.preventDefault();
            goStop(S.sugg[i].card.id, { kind: 'pick', label: S.sugg[i].reasons.map((x) => x.label).join('，') });
          }
          return;
        }
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          e.preventDefault();
          S.suggIdx =
            S.suggIdx < 0
              ? e.key === 'ArrowRight'
                ? 0
                : S.sugg.length - 1
              : (S.suggIdx + (e.key === 'ArrowRight' ? 1 : -1) + S.sugg.length) % S.sugg.length;
          $$('.next li a').forEach((a, i) => (a.style.background = i === S.suggIdx ? 'var(--line-2)' : ''));
          const a = $$('.next li a')[S.suggIdx];
          if (a) a.scrollIntoView({ block: 'nearest', behavior: REDUCE ? 'auto' : 'smooth' });
          return;
        }
        if (e.key === 'Enter' && S.suggIdx >= 0 && S.sugg[S.suggIdx]) {
          e.preventDefault();
          goStop(S.sugg[S.suggIdx].card.id, {
            kind: 'pick',
            label: S.sugg[S.suggIdx].reasons.map((x) => x.label).join('，'),
          });
          return;
        }
      }
      if (
        S.view === 'studio' &&
        window.HUB &&
        window.HUB.studio &&
        /^(ArrowLeft|ArrowRight)$/.test(e.key) &&
        !(e.target instanceof Element && e.target.matches('select')) &&
        window.HUB.studio.flip(e.key)
      ) {
        e.preventDefault();
        return;
      }
      if (e.key === 'c' && S.view === 'home' && $('#sheet').hidden) {
        const cites = $$('#page .cite[data-n]');
        if (!cites.length) return;
        S.citeIdx = ((S.citeIdx || 0) + 1) % cites.length;
        const el = cites[S.citeIdx];
        el.scrollIntoView({ block: 'center', behavior: REDUCE ? 'auto' : 'smooth' });
        el.focus({ preventScroll: true });
        showNote(+el.dataset.n, el);
        return;
      }
      if (
        e.key === 'Enter' &&
        noteN !== null &&
        document.activeElement &&
        document.activeElement.classList.contains('cite')
      ) {
        e.preventDefault();
        openSource(noteN, document.activeElement);
      }
    });

    let tick = false;
    const onScroll = () => {
      if (S.view !== 'home' || tick) return;
      tick = true;
      requestAnimationFrame(() => {
        tick = false;
        updateScene();
        scrub();
      });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', () => {
      clearTimeout(S.rz);
      S.rz = setTimeout(() => {
        updateScene();
        scrub();
      }, 120);
    });
    window.addEventListener('pointermove', (e) => {
      S.navPinned = e.clientY < 28 && S.view === 'home';
      if (S.navPinned) navShow(true);
      else if (S.view === 'home' && window.scrollY > 80 && !(S.lastY !== undefined && window.scrollY < S.lastY - 2))
        navShow(false);
    });
  }
  function turnPaper(el) {
    const t = el.dataset.theme;
    if (t === S.theme) return;
    if (
      REDUCE ||
      !document.startViewTransition ||
      matchMedia('(prefers-reduced-motion: reduce)').matches ||
      (S.view === 'explore' && $('.ents, #wander-frame', $('#explore')))
    ) {
      setTheme(t, true);
      return;
    }
    const root = document.documentElement;
    if (root.classList.contains('turn-paper')) {
      setTheme(t, true);
      return;
    }
    const r = el.getBoundingClientRect(),
      x = r.left + r.width / 2,
      y = r.top + r.height / 2;
    root.style.setProperty('--turn-x', x + 'px');
    root.style.setProperty('--turn-y', y + 'px');
    root.classList.add('turn-paper');
    const transition = document.startViewTransition(() => setTheme(t, true));
    transition.finished.finally(() => root.classList.remove('turn-paper'));
  }
  function setTheme(t, persist) {
    S.theme = t === 'dark' ? 'dark' : 'light';
    document.documentElement.dataset.theme = S.theme;
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, S.theme);
      } catch (e) {
        /* 存不了就只在这次打开里生效 */
      }
    }
    $$('#nav-theme [data-theme]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.theme === S.theme)));
  }
  // 没自己选过纸的人，跟着系统走
  const mq = matchMedia('(prefers-color-scheme: dark)');
  if (mq.addEventListener)
    mq.addEventListener('change', (e) => {
      if (params.get('theme')) return;
      let saved = null;
      try {
        saved = localStorage.getItem(THEME_KEY);
      } catch (err) {
        /* 同上 */
      }
      if (!saved) setTheme(e.matches ? 'dark' : 'light', false);
    });
  function go(name) {
    // 空间之间直接换地址：路由进来时新空间的 enter() 会收起别的空间，旧空间的 route() 会自己 leave()。
    // 不能先把当前空间 leave() 再改地址：两步之间浏览器会画一帧首页，去课题、成果的路上就闪一下
    if (name === 'lib') {
      location.hash = '#/lib/items';
      return;
    }
    if (name === 'explore') {
      location.hash = '#/exp/briefs';
      return;
    }
    if (name === 'topics') {
      location.hash = '#/topics';
      return;
    }
    if (name === 'studio') {
      location.hash = '#/studio/docs';
      return;
    }
    if (name === 'settings') {
      location.hash = '#/settings/focus';
      return;
    }
    if (window.HUB) {
      if (S.view === 'lib') window.HUB.library.leave();
      else if (S.view === 'explore') window.HUB.explore.leave();
      else if (S.view === 'topics') window.HUB.topics.leave();
      else if (S.view === 'studio') window.HUB.studio.leave();
      else if (S.view === 'settings' && window.HUB.common) window.HUB.common.leave();
    }
    if (name === 'brief') {
      $('#brief').scrollIntoView({ behavior: REDUCE ? 'auto' : 'smooth' });
      return;
    }
    if (name === 'home') {
      if (!$('#sheet').hidden) closeSheet();
      if (S.view === 'stroll') leaveStroll();
      window.scrollTo({ top: 0, behavior: REDUCE ? 'auto' : 'smooth' });
      return;
    }
  }

  // ── 走起来 ────────────────────────────────
  document.documentElement.dataset.theme = S.theme; // 先把纸定下来，面板和顶栏建好以后再同步按钮
  document.body.dataset.open = S.open;
  buildHero();
  buildArticle();
  buildAfter();
  bind();
  bindNavTools();
  setTheme(S.theme, false);
  if (REDUCE) document.documentElement.classList.add('no-scrub');
  S.introDone = true;
  updateScene();
  scrub();
  setTimeout(() => navShow(true), S.open === 'first' && !REDUCE ? 240 : 0);
  // 给 library.js（资料库）用的工具
  window.HUB = {
    $,
    $$,
    esc,
    articleText,
    D,
    X,
    S,
    L,
    API,
    toast,
    REDUCE,
    setTheme,
    fmtDate,
    fmtMD,
    short,
    KIND,
    LOADING,
    errLine,
    wireRetry,
    cardPoints,
    pointCount,
    cardItems,
    tease,
    nOfItem,
    pointHTML,
    stateChip,
    GLYPH,
    neighbours,
    nextList,
    cardHTML,
    caseHTML,
    openCard,
    openCase,
    openSource,
    openItem,
    loadCard,
    lightCard,
    poolCard,
    cardPool,
    closeSheet,
    openSheet,
    rerenderSheet,
    curStep,
    originFrom,
    enterStroll,
    leaveStroll,
    openTrail,
    route,
    goMap,
    navShow,
    afterLeave() {
      updateScene();
      scrub();
      navShow(true);
    },
  };
  if (params.get('go') === 'stroll') {
    const later = () =>
      window.HUB && window.HUB.library
        ? enterStroll(params.get('card') || strollHome(), 'home')
        : setTimeout(later, 50);
    later();
  } // 漫步要从树里找卡，树在 library.js 里，它排在 app.js 后面注入
})();
