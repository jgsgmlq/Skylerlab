// 截图：给「同一页改前改后一样」的验收用。一页一张 PNG，1440×900，和点击巡检一样是真实的无头 Chrome。
//
// 用法：node tools/shoot.mjs <base> <outDir> [pages.json]
//   pages.json 是 [[名字, 地址, 等多少毫秒], …]；不给就用 tools/shoot-pages.json
//   名字里可以带改动前后的标签（before-home, after-home），方便两张并排看
// 无头 Chrome 用一个临时 profile，超时和任何一种信号都把它杀掉：2026-12-29 之前留下过 304 个僵尸进程。
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const HERE = dirname(fileURLToPath(import.meta.url));
const [base, outDir, pagesFile = join(HERE, 'shoot-pages.json')] = process.argv.slice(2);
if (!base || !outDir) {
  console.error('用法：node tools/shoot.mjs <base> <outDir> [pages.json]');
  process.exit(2);
}
if (!existsSync(pagesFile)) {
  console.error(`no page list at ${pagesFile}`);
  process.exit(2);
}
/** @type {[string, string, number][]} */
const pages = JSON.parse(readFileSync(pagesFile, 'utf8'));
mkdirSync(outDir, { recursive: true });

const profile = mkdtempSync(join(tmpdir(), 'gch-shot-'));
const chrome = spawn(
  CHROME,
  [
    '--headless=new',
    '--remote-debugging-port=0',
    `--user-data-dir=${profile}`,
    '--window-size=1440,900',
    '--hide-scrollbars',
    'about:blank',
  ],
  { stdio: ['ignore', 'pipe', 'pipe'] }
);
/** @type {ReturnType<typeof setTimeout> | undefined} */
let timeout;
const kill = () => {
  clearTimeout(timeout);
  try {
    chrome.kill('SIGKILL');
  } catch {
    /* already gone */
  }
  process.exit(1);
};
process.on('SIGALRM', kill);
process.on('SIGTERM', kill);
process.on('SIGINT', kill);
process.on('exit', () => {
  try {
    chrome.kill('SIGKILL');
  } catch {
    /* already gone */
  }
});
timeout = setTimeout(kill, 60000 * pages.length + 30000);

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
ws.addEventListener('message', (event) => {
  const message = JSON.parse(String(event.data));
  if (message.id && pending.has(message.id)) {
    const entry = pending.get(message.id);
    if (!entry) return;
    const { resolve, reject } = entry;
    pending.delete(message.id);
    if (message.error) reject(new Error(JSON.stringify(message.error)));
    else resolve(message.result);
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
/** @param {string} expression */
const evaluate = async (expression) =>
  (await send('Runtime.evaluate', { expression, returnByValue: true })).result?.value;
await send('Page.enable');
await send('Runtime.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

for (const [name, hash, waitMs] of pages) {
  await send('Page.navigate', { url: `${base}/?nodashboard&intro=0${hash}` });
  // wait for the page to finish booting, then the stated time for animation and late data
  for (let i = 0; i < 80; i++) {
    await sleep(150);
    if ((await evaluate("!!document.getElementById('page') && !document.getElementById('boot')")) === true) break;
  }
  await sleep(waitMs);
  const capture = await send('Page.captureScreenshot', { format: 'png' });
  const file = join(outDir, `${name}.png`);
  writeFileSync(file, Buffer.from(capture.data, 'base64'));
  console.log('shot', file);
}
clearTimeout(timeout);
ws.close();
chrome.kill('SIGKILL');
process.exit(0);
