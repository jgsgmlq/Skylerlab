// 点击巡检：在每个页面上用真实的鼠标点所有看着能点的东西，记下每一个的反应。跑完看两处：有没有页面报错（ERRORS>），
// 有没有点了完全没有反应的控件（silent: true 且没有被 corrected 覆盖的那条）。
//
// 只对着隔离实例跑（tools/dev-instance.sh 起的 8031），不对着 8000：巡检会点「开始」这类按钮，真实实例上会花钱。
// 无头 Chrome 用一个临时 profile，任何一种退出都把它杀掉。
//
// 用法：node tools/sweep.mjs <base> <out.jsonl>        例如 node tools/sweep.mjs http://127.0.0.1:8031 /tmp/sweep.jsonl
//   SWEEP_ROUTES          一个 JSON 数组，替换默认的页面清单
//   SWEEP_FROM, SWEEP_TO  只跑清单里的第 FROM 到第 TO 个（从 0 数）
import { spawn } from 'node:child_process';
import { appendFileSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const [base, outFile] = process.argv.slice(2);
if (!base || !outFile) {
  console.error('用法：node tools/sweep.mjs <base> <out.jsonl>');
  process.exit(2);
}
if (new URL(base).port === '8000') {
  console.error(
    'this is the live instance; the sweep clicks 开始 buttons. Run it against the development copy (port 8031).'
  );
  process.exit(2);
}

/** @type {any} */
const OVERLAYS = [
  { label: '搜索', panel: '#palette' },
  { label: '任务', panel: '#tasks' },
  { label: '对话', panel: '#chat' },
];
/** pages reached only through a link, which the sweep adds to its own list as it finds them */
const DETAIL = /#\/(studio\/deck|lib\/card|exp\/issue|studio\/doc|studio\/report|topics|lib\/item)\/[A-Za-z0-9]+$/;

/**
 * The pages with an id in them: one of each kind, taken from the instance itself so the list holds on any database copy.
 * @param {string} origin
 * @returns {Promise<string[]>}
 */
export async function detailRoutes(origin) {
  /** @param {string} path @returns {Promise<any>} */
  const get = async (path) => (await fetch(`${origin}/api${path}`)).json();
  /** @param {any} list @returns {string} */
  const firstId = (list) => (Array.isArray(list) && list[0] && typeof list[0].id === 'string' ? list[0].id : '');
  /** @param {any} node a tree root @returns {string} the first card's id */
  const firstCard = (node) => {
    if (!node || typeof node !== 'object') return '';
    const kind = node.n?.kind ?? node.kind;
    const id = node.n?.id ?? node.id;
    if (kind === 'card' && typeof id === 'string') return id;
    for (const child of node.children ?? []) {
      const found = firstCard(child);
      if (found) return found;
    }
    return '';
  };
  const results = await Promise.all([
    get('/items?page_size=1'),
    get('/kb/tree'),
    get('/topics'),
    get('/kb/docs'),
    get('/briefs?scope=industry&limit=1'),
    get('/runs?type=research&limit=20'),
    get('/slides/decks'),
  ]);
  const [items, tree, topics, docs, briefs, runs, decks] = results;
  /** @type {[string, string][]} */
  const pairs = [
    ['#/lib/item/', firstId(items.items)],
    ['#/lib/card/', tree.roots?.map(firstCard).find(Boolean) ?? ''],
    ['#/topics/', firstId(topics.topics)],
    ['#/studio/doc/', firstId(docs.docs)],
    ['#/exp/issue/', firstId(briefs.briefs)],
    ['#/studio/report/', firstId((runs.runs ?? []).filter((/** @type {any} */ r) => r.has_report))],
    ['#/studio/deck/', firstId(decks.decks)],
  ];
  return pairs.filter(([, id]) => id).map(([prefix, id]) => prefix + id);
}

/** @returns {Promise<string[]>} */
async function defaultRoutes() {
  const fixed = [
    '',
    '#/lib/items',
    '#/lib/tree',
    '#/lib/mine',
    '#/exp/briefs',
    '#/exp/worth',
    '#/exp/topics',
    '#/exp/wander',
    '#/topics',
    '#/studio/docs',
    '#/studio/reports',
    '#/studio/decks',
    '#/studio/review',
    '#/settings/',
    '#/settings/scan',
    '#/settings/feeds',
    '#/settings/fields',
    '#/settings/focus',
    '#/settings/model',
    '#/settings/data',
  ];
  /** @type {string[]} */
  let details = [];
  try {
    details = await detailRoutes(base);
  } catch (error) {
    console.error('could not read ids for the detail pages:', error instanceof Error ? error.message : error);
  }
  return [...fixed, ...details];
}
const ROUTES = process.env.SWEEP_ROUTES ? JSON.parse(process.env.SWEEP_ROUTES) : await defaultRoutes();

const profile = mkdtempSync(join(tmpdir(), 'gch-'));
const chrome = spawn(
  CHROME,
  [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    '--window-size=1440,900',
    '--no-first-run',
    '--no-default-browser-check',
    '--hide-scrollbars',
    '--force-device-scale-factor=1',
    '--disable-extensions',
    'about:blank',
  ],
  { stdio: ['ignore', 'pipe', 'pipe'] }
);
/** @type {(signal: NodeJS.Signals) => void} */
const killChrome = () => {
  try {
    chrome.kill('SIGKILL');
  } catch {
    /* already gone */
  }
  process.exit(1);
};
for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP', 'SIGALRM']) process.on(signal, killChrome);
process.on('exit', () => {
  try {
    chrome.kill('SIGKILL');
  } catch {
    /* already gone */
  }
});

const wsUrl = await new Promise((resolve, reject) => {
  let buffer = '';
  chrome.stderr.on('data', (/** @type {Buffer} */ chunk) => {
    buffer += chunk.toString();
    const match = buffer.match(/DevTools listening on (ws:\/\/\S+)/);
    if (match) resolve(match[1]);
  });
  chrome.on('exit', () => reject(new Error(`chrome exited\n${buffer}`)));
  setTimeout(() => reject(new Error(`timeout\n${buffer}`)), 15000);
});
const port = new URL(wsUrl).port;
/** @type {any} */
const target = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve) => ws.addEventListener('open', resolve));

/** @type {Map<number, { resolve: (value: any) => void, reject: (reason: any) => void }>} */
const pending = new Map();
/** @type {string[]} */
const errors = [];
/** @type {string[]} */
const dialogs = [];
let requestCount = 0;
ws.addEventListener('message', (event) => {
  const message = JSON.parse(String(event.data));
  if (message.id && pending.has(message.id)) {
    const entry = pending.get(message.id);
    if (!entry) return;
    const { resolve, reject } = entry;
    pending.delete(message.id);
    if (message.error) reject(new Error(JSON.stringify(message.error)));
    else resolve(message.result);
  } else if (message.method === 'Runtime.exceptionThrown') {
    const details = message.params.exceptionDetails;
    errors.push('EXC ' + String(details.exception?.description ?? details.text).slice(0, 160));
  } else if (message.method === 'Network.requestWillBeSent') {
    requestCount++;
  } else if (message.method === 'Page.javascriptDialogOpening') {
    dialogs.push(`${message.params.type}: ${message.params.message}`);
    send('Page.handleJavaScriptDialog', { accept: true }).catch(() => {});
  }
});
let sequence = 0;
/** @param {string} method @param {Record<string, any>} [params] */
const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const id = ++sequence;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
/** @param {number} ms */
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
/** Evaluate an expression and return its value; a page that stops answering for 8 seconds is an error. @param {string} expression */
const evaluate = async (expression) => {
  let timer;
  try {
    const result = await Promise.race([
      send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error('the page stopped answering')), 8000);
      }),
    ]);
    if (result.exceptionDetails) {
      const details = result.exceptionDetails;
      errors.push('EVAL ' + String(details.exception?.description ?? details.text).slice(0, 160));
    }
    return result.result?.value;
  } finally {
    clearTimeout(timer);
  }
};
const escapeKey = async () => {
  for (let k = 0; k < 2; k++) {
    await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKey: 27 });
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKey: 27 });
    await sleep(120);
  }
};
/** @param {number} x @param {number} y */
const click = async (x, y) => {
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: x - 12, y: y - 8 });
  await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x, y });
  await sleep(60);
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x, y, button: 'left', clickCount: 1 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x, y, button: 'left', clickCount: 1 });
};
await send('Page.enable');
await send('Runtime.enable');
await send('Network.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

// The page-side helpers: what counts as clickable, how a control is described, what state the page is in, and a mutation counter.
const HELPERS = `window.__cands = (scope) => {
  const root = document.querySelector(scope) || document.body;
  const all = [...root.querySelectorAll('*')].filter(e => !e.closest('[hidden]') && !['SCRIPT','STYLE'].includes(e.tagName));
  const rect = (e) => e.getBoundingClientRect();
  const vis = (e) => { const r = rect(e), cs = getComputedStyle(e); return r.width > 6 && r.height > 6 && cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0'; };
  const pointer = (e) => getComputedStyle(e).cursor === 'pointer';
  const disabled = (e) => !!e.disabled || e.getAttribute('aria-disabled') === 'true' || e.classList.contains('busy');
  return all.filter(e => vis(e) && pointer(e) && !disabled(e)).filter(e => {
    const p = e.parentElement; if (!p || !pointer(p) || !vis(p) || p === root || !root.contains(p)) return true;
    const a = rect(e), b = rect(p); return !(b.left <= a.left + 1 && b.top <= a.top + 1 && b.right >= a.right - 1 && b.bottom >= a.bottom - 1);
  });
};
window.__desc = (e, scope) => { e.scrollIntoView({ block: 'center', behavior: 'instant' }); const r = e.getBoundingClientRect(); const top = document.elementFromPoint(Math.round(r.left + Math.min(r.width / 2, 200)), Math.round(r.top + r.height / 2));
  const data = Object.entries(e.dataset || {}).map(([k, v]) => k + '=' + String(v).slice(0, 18)).join(' ').slice(0, 70);
  return { tag: e.tagName.toLowerCase(), text: (e.innerText || e.getAttribute('aria-label') || e.getAttribute('title') || e.getAttribute('placeholder') || e.value || '').replace(/\\s+/g, ' ').trim().slice(0, 44), cls: String(e.className || '').trim().split(/\\s+/).slice(0, 3).join(' ').slice(0, 40), data, href: (e.getAttribute('href') || '').slice(0, 48), x: Math.round(r.left + Math.min(r.width / 2, 200)), y: Math.round(r.top + r.height / 2), covered: !(top && (top === e || e.contains(top) || (top && top.contains(e)))), top: top && !(top === e || e.contains(top)) ? (top.tagName.toLowerCase() + '#' + top.id + '.' + String(top.className || '').split(' ')[0]).slice(0, 50) : '' }; };
window.__snap = () => { const vis = (id) => { const e = document.getElementById(id); return !!e && getComputedStyle(e).display !== 'none' && !e.hidden; }; return { hash: location.hash, sheet: vis('sheet'), scrim: vis('scrim'), stroll: vis('stroll'), palette: vis('palette'), tasks: vis('tasks'), chat: vis('chat'), text: document.body.innerText.length, toast: ((document.getElementById('toast') || {}).innerText || '').trim().slice(0, 90) }; };
window.__watch = () => { window.__mut = 0; if (window.__obs) window.__obs.disconnect(); window.__obs = new MutationObserver((ms) => { for (const m of ms) window.__mut += m.addedNodes.length + m.removedNodes.length + (m.type === 'characterData' ? 1 : 0); }); window.__obs.observe(document.body, { subtree: true, childList: true, characterData: true }); };
window.__links = () => [...document.querySelectorAll('a[href^="#/"]')].map(a => a.getAttribute('href')).filter(h => ${DETAIL}.test(h));`;

/** @type {string} */
/** @param {string} route @param {any} [scope] */
const open = async (route, scope) => {
  await send('Page.navigate', { url: `${base}/?nodashboard&intro=0${route === '/' || route === '' ? '' : route}` });
  await sleep(700);
  for (let k = 0; k < 40; k++) {
    if ((await evaluate("!!document.getElementById('page') && !document.getElementById('boot')")) === true) break;
    await sleep(150);
  }
  await sleep(1500);
  await evaluate(HELPERS);
  await evaluate('window.__watch()');
  if (scope && !(await openOverlay(scope))) return false;
  return true;
};
/** @param {any} scope */
const openOverlay = async (scope) => {
  /** @type {any} */
  const found = JSON.parse(
    await evaluate(
      `(() => { const b = [...document.querySelectorAll('nav button, nav a, header button')].find(e => (e.innerText || '').includes(${JSON.stringify(scope.label)}) && !e.closest('[hidden]')); if (!b) return JSON.stringify({ none: true }); const r = b.getBoundingClientRect(); return JSON.stringify({ x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) }); })()`
    )
  );
  if (found.none) return false;
  await click(found.x, found.y);
  await sleep(650);
  const state = JSON.parse(await evaluate('JSON.stringify(window.__snap())'));
  return (
    state[scope.panel.slice(1)] === true ||
    !!(await evaluate(
      `!!document.querySelector(${JSON.stringify(scope.panel)}) && getComputedStyle(document.querySelector(${JSON.stringify(scope.panel)})).display !== 'none'`
    ))
  );
};
/** Back to the page and the overlays exactly as they were before a click; reopen the page when Esc is not enough. @param {string} route @param {any} [scope] */
const reset = async (route, scope) => {
  const before = JSON.parse(await evaluate('JSON.stringify(window.__snap())'));
  const unsettled = (/** @type {any} */ s) =>
    s.hash !== route || s.sheet || s.scrim || s.stroll || (!scope && (s.palette || s.tasks || s.chat));
  if (unsettled(before)) {
    await escapeKey();
    const after = JSON.parse(await evaluate('JSON.stringify(window.__snap())'));
    if (unsettled(after)) return open(route, scope);
    if (scope) {
      const visible = await evaluate(
        `(() => { const e = document.querySelector(${JSON.stringify(scope.panel)}); return !!e && getComputedStyle(e).display !== 'none' && !e.hidden; })()`
      );
      if (!visible) return openOverlay(scope);
    }
    return true;
  }
  await evaluate('window.__watch()');
  return true;
};
/** @param {string} route @param {any} scope null for the page itself */
const sweepScope = async (route, scope) => {
  const rootSelector = scope ? scope.panel : 'body';
  const count = await evaluate(`window.__cands(${JSON.stringify(rootSelector)}).length`);
  for (let i = 0; i < count; i++) {
    await evaluate(
      `(() => { const c = window.__cands(${JSON.stringify(rootSelector)}); if (c[${i}]) c[${i}].scrollIntoView({ block: 'center', behavior: 'instant' }); return 1; })()`
    );
    await sleep(500); // the layout moves a little after a scroll; measure only once it has stopped
    const described = await evaluate(
      `(() => { const c = window.__cands(${JSON.stringify(rootSelector)}); return c[${i}] ? JSON.stringify(window.__desc(c[${i}])) : null; })()`
    );
    if (!described) break;
    await sleep(120);
    /** @type {any} */
    const info = JSON.parse(described);
    const tag = { route, overlay: scope ? scope.label : '', i };
    if (info.covered) {
      appendFileSync(
        outFile,
        `${JSON.stringify({ ...tag, ...info, responded: [], silent: false, note: `covered by ${info.top}` })}\n`
      );
      continue;
    }
    if (info.tag === 'a' && /^#\//.test(info.href)) {
      appendFileSync(
        outFile,
        `${JSON.stringify({ ...tag, ...info, responded: [`链接 ${info.href}`], silent: false })}\n`
      );
      continue;
    }
    const external = /^https?:\/\//.test(info.href) && !info.href.startsWith(base);
    if (external) {
      appendFileSync(
        outFile,
        `${JSON.stringify({ ...tag, ...info, responded: ['external link, not clicked'], silent: false, note: info.href })}\n`
      );
      continue;
    }
    await evaluate('window.__watch()');
    const before = JSON.parse(await evaluate('JSON.stringify(window.__snap())'));
    const requests0 = requestCount;
    const errors0 = errors.length;
    await click(info.x, info.y);
    await sleep(260);
    await sleep(620);
    const after = JSON.parse(await evaluate('JSON.stringify(window.__snap())'));
    const mutations = await evaluate('window.__mut');
    const requests = requestCount - requests0;
    /** @type {string[]} */
    const responded = [];
    if (after.hash !== before.hash) responded.push('跳转');
    if (after.sheet !== before.sheet || after.scrim !== before.scrim || after.stroll !== before.stroll)
      responded.push(`底片${after.sheet ? '开' : '关'}`);
    if (['palette', 'tasks', 'chat'].some((k) => after[k] !== before[k])) responded.push('面板');
    if (requests > 0) responded.push(`请求 ${requests}`);
    if (mutations > 0) responded.push(`页面变化 ${mutations}`);
    if (after.text !== before.text) responded.push(`文字 ${after.text - before.text}`);
    if (after.toast && after.toast !== before.toast) responded.push(`提示：${after.toast.slice(0, 40)}`);
    /** @type {any} */
    const record = {
      route,
      overlay: scope ? scope.label : '',
      i,
      tag: info.tag,
      text: info.text,
      cls: info.cls,
      data: info.data,
      href: info.href,
      responded,
      silent: responded.length === 0,
      toast: after.toast && after.toast !== before.toast ? after.toast : '',
      hashAfter: after.hash !== before.hash ? after.hash : '',
      errs: errors.slice(errors0, errors0 + 2),
    };
    appendFileSync(outFile, `${JSON.stringify(record)}\n`);
    if (!record.silent) {
      // A response that came late still counts; a silent one is looked at again after a longer wait.
      if (requests === 0 && mutations === 0 && after.hash === before.hash) {
        await sleep(1500);
        const lateRequests = requestCount - requests0;
        const lateMutations = await evaluate('window.__mut');
        const late = JSON.parse(await evaluate('JSON.stringify(window.__snap())'));
        if (lateRequests > 0 || lateMutations > 0 || late.hash !== before.hash) {
          record.responded = [
            `慢响应 ${lateRequests ? `请求 ${lateRequests}` : ''}${lateMutations ? `页面变化 ${lateMutations}` : ''}${late.hash !== before.hash ? '跳转' : ''}`,
          ];
          record.silent = false;
          appendFileSync(outFile, `${JSON.stringify({ ...record, corrected: true })}\n`);
        }
      }
    }
    if (!(await reset(route, scope))) {
      appendFileSync(
        outFile,
        `${JSON.stringify({ route, overlay: scope ? scope.label : '', note: 'page or panel could not be reopened' })}\n`
      );
      return;
    }
  }
};

const FROM = Number(process.env.SWEEP_FROM || 0);
const TO = process.env.SWEEP_TO ? Number(process.env.SWEEP_TO) : ROUTES.length;
const seen = new Set(ROUTES.slice(0, FROM));
const queue = ROUTES.slice(FROM, TO);
const detailLinks = new Set();
/** @param {string} label @param {any} scope @param {() => Promise<void>} run */
const safe = async (label, scope, run) => {
  try {
    await run();
  } catch (error) {
    appendFileSync(
      outFile,
      `${JSON.stringify({ route: label, overlay: scope ? scope.label : '', note: `stopped on this page: ${String(error instanceof Error ? error.message : error).slice(0, 80)}`, dialogs: dialogs.splice(0) })}\n`
    );
    console.log('stopped', label, String(error instanceof Error ? error.message : error).slice(0, 60));
  }
};
writeFileSync(outFile, '');
console.log(`${ROUTES.length} pages`);
while (queue.length) {
  const route = queue.shift();
  await safe(route, null, async () => {
    await open(route, null);
    const links = (await evaluate('window.__links()')) ?? [];
    for (const href of links) {
      if (
        !seen.has(href) &&
        !detailLinks.has(href) &&
        detailLinks.size < 6 &&
        /studio\/deck\/|exp\/issue\/|lib\/card\//.test(href)
      )
        detailLinks.add(href);
    }
    await sweepScope(route, null);
  });
  console.log('done', route);
}
for (const href of detailLinks) {
  if (seen.has(href)) continue;
  seen.add(href);
  await safe(href, null, async () => {
    await open(href, null);
    await sweepScope(href, null);
  });
  console.log('done', href);
}
// the three panels hang over every page; their own controls are swept on the home page
if (TO >= ROUTES.length) {
  await open('/', null);
  for (const scope of OVERLAYS) {
    await safe(`/#${scope.panel}`, scope, async () => {
      await open('/', scope);
      await sweepScope('/', scope);
    });
    console.log('done overlay', scope.label);
  }
}
console.log(
  `ERRORS> ${errors.length ? `${errors.length} lines: ${[...new Set(errors)].slice(0, 12).join(' | ')}` : 'none'}`
);
ws.close();
chrome.kill();
process.exit(0);
