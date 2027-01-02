// boot.js — 页面唯一用 <script src> 读的脚本。先写一行「正在读今天的库…」，按一张表并行读启动要用的数据，
// 交给 endpoints/assemble.js 拼成 window.HUB_DATA / HUB_COMMON / HUB_DOCS（页面代码照旧读），
// 再按原型原来的顺序注入别的脚本，最后把那一行拿掉。读不到就换一行说清楚，给「再试一次」。
// 每份回答到齐后对一遍它必有的字段（endpoints/shape.js），缺了就在页面底部写一行，页面照常启动。
// 卡页、条目页、成稿、任务事件这些按需再读的在 endpoints/assemble.js 的 load* 里，读回来的记进同样的全局里，读过一次不再读。
(function () {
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
  // 接口和前端不是同一版时，钉在页面底部的一行。页面照常启动
  function notice(problems) {
    const n = document.createElement('p');
    n.className = 'boot mono api-notice';
    n.setAttribute('role', 'status');
    n.textContent = `接口和前端不是同一版：${problems
      .map((x) => `${x.path} 的回答里少了 ${x.missing.join('、')}`)
      .join('；')}。刷新一次；还在就重新生成类型（npm run types）。`;
    document.body.appendChild(n);
  }

  /**
   * 启动时读的一样：名字、地址、参数、读不到时的替身、要不要跳过。
   * @typedef {[string, string, (object | (() => object))?, object?, boolean?]} StartupRead
   */
  // 启动要读的，按请的先后。请求和校验都从这张表来。
  // 没写替身的一样读了才有页面；写了替身的读不到就是替身（页面那一节写没有）。参数可以是一个函数，请的时候再算
  /** @type {StartupRead[]} */
  const STARTUP = [
    ['status', '/system/status'],
    ['briefs', '/briefs', { scope: 'industry', limit: 100, full: 1 }],
    ['scans', '/radar/runs', { scope: 'industry', limit: 100 }],
    ['tree', '/kb/tree'],
    ['cases', '/kb/cases', { limit: 12 }],
    ['authors', '/kb/authors', { days: 30 }, { authors: [] }],
    ['worth', '/items', { unopened: true, page_size: 14, days: 7, sort: 'attention' }],
    ['recent30', '/items', { unopened: true, page_size: 14, days: 30, sort: 'attention' }],
    ['starred', '/items', { starred: true, page_size: 12 }],
    ['questions', '/agent-questions'],
    ['leads', '/leads'],
    ['research', '/runs', { type: 'research', limit: 100 }],
    ['radar', '/runs', { type: 'radar', limit: 100 }],
    ['slides', '/runs', { type: 'slide', limit: 100 }],
    ['imports', '/runs', { type: 'import', limit: 100 }],
    ['reviews', '/reviews'],
    ['reviewRuns', '/runs', { type: 'review', limit: 100 }],
    ['decks', '/slides/decks'],
    ['docs', '/kb/docs'],
    ['topics', '/topics'],
    ['prefs', '/preferences'],
    ['feeds', '/feeds'],
    ['presets', '/radar/presets'],
    ['usage', '/usage', () => ({ days: 30, tz: -new Date().getTimezoneOffset() }), { calls: [] }],
    ['backups', '/backups', undefined, { backups: [] }],
    ['applied', '/kb/proposals', { status: 'applied', limit: 6 }, { proposals: [] }],
    ['home', '/dashboard', { days: 7 }, null, /nodashboard/.test(location.search)], // 首页的访问记在 /dashboard 里；检查线上页面时带上 ?nodashboard，不记
  ];

  async function main() {
    const [{ get }, { assemble }, { missingKeys }, { SHAPE }] = await Promise.all([
      import('./core/api.js'),
      import('./endpoints/assemble.js'),
      import('./endpoints/shape-check.js'),
      import('./endpoints/shape.js'),
    ]);
    // 读不到也不碍着启动的那几样：失败了就是替身
    const opt = (p, fallback) =>
      p.then(
        (v) => v,
        () => fallback
      );
    const R = {};
    await Promise.all(
      STARTUP.map(async ([key, path, params, fallback, skip]) => {
        if (skip) {
          R[key] = fallback ?? null;
          return;
        }
        const q = typeof params === 'function' ? params() : params;
        // 地址是从表里读出来的，对不上生成的类型里的字面量，回答按 any 算
        const at = /** @type {any} */ (path);
        R[key] = fallback === undefined ? await get(at, q) : await opt(get(at, q), fallback);
      })
    );
    // 每一份报告的全文和它自己的来源表（列表上的标题取自正文第一行）。成稿在启动时只带节标题（搜索面板要索引），正文打开时才读
    const reportsFull = await opt(
      Promise.all(
        (R.research.runs || [])
          .filter((r) => r.has_report)
          .slice(0, 20)
          .map((r) => get(`/runs/${r.id}`))
      ),
      []
    );

    const problems = missingKeys(
      SHAPE,
      STARTUP.map(([key, path]) => ({ path, answer: R[key] }))
    );
    if (problems.length) notice(problems);
    assemble(R, reportsFull);
    mast(window.HUB_DATA.issues.length);
    for (const f of ORDER) await inject(f);
    if (window.HUB) window.HUB.LZ = window.HUB_LAZY; // assemble 内建立的卡片、来源等详情加载器
    const b = $('#boot');
    if (b) b.remove();
  }

  main().catch(fail);
})();
