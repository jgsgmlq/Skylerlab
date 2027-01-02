// 首页和启动脚本依赖的文件：index.html 读的脚本和样式、boot.js 按顺序注入的脚本，都要在磁盘上。
// F1 起还有 ES 模块（web/core、web/endpoints）：boot.js 用 import() 读它们，它们之间用 import，顺着引用一路对到头。
// 这是只读的静态检查，跑得很快，每次 npm run check 都跑。

import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, normalize } from 'node:path';

/**
 * Read the script and stylesheet names index.html and boot.js rely on.
 * @param {string} indexHtml
 * @param {string} bootJs
 * @returns {string[]}
 */
export function parseAssetNames(indexHtml, bootJs) {
  const names = [];
  for (const m of indexHtml.matchAll(/<script\s+src="([^"]+)"/g)) names.push(m[1]);
  for (const m of indexHtml.matchAll(/<link\s[^>]*href="([^"]+\.css)"/g)) names.push(m[1]);
  const order = /const\s+ORDER\s*=\s*\[([^\]]*)\]/.exec(bootJs);
  if (order) for (const m of order[1].matchAll(/["']([^"']+)["']/g)) names.push(m[1]);
  const api = /const\s+API_SRC\s*=\s*["']([^"']+)["']/.exec(bootJs);
  if (api) names.push(api[1]);
  return names;
}

/**
 * Which of those files are missing from disk, and the order boot.js injects them in.
 * @param {string} webDir
 * @returns {{ missing: string[], order: string[] }}
 */
// An import in a module: `import { a } from './x.js'`, `import './x.js'`, `await import('./x.js')`.
// A JSDoc type import (`import('../endpoints/types')`) names no file: it has no `.js`, and is left out.
const IMPORT =
  /import\s*\(\s*['"](\.[^'"]+\.js)['"]\s*\)|import\s*['"](\.[^'"]+\.js)['"]|import\b[^;'"]*?\bfrom\s*['"](\.[^'"]+\.js)['"]/g;

/**
 * The relative files one module imports, in order.
 * @param {string} source
 * @returns {string[]}
 */
export function parseModuleRefs(source) {
  const refs = [];
  for (const m of source.matchAll(IMPORT)) refs.push(m[1] || m[2] || m[3]);
  return refs;
}

/**
 * Walk the imports from the entries on (each relative to web/) and name every file that is not on disk.
 * @param {string} webDir
 * @param {string[]} entries
 * @returns {string[]}
 */
function missingModules(webDir, entries) {
  /** @type {string[]} */
  const missing = [];
  const seen = new Set();
  const visit = (/** @type {string} */ ref, /** @type {string} */ from) => {
    const target = normalize(join(from, ref));
    if (seen.has(target)) return;
    seen.add(target);
    const file = join(webDir, target);
    if (!existsSync(file)) {
      missing.push(target);
      return;
    }
    for (const next of parseModuleRefs(readFileSync(file, 'utf8'))) visit(next, dirname(target));
  };
  entries.forEach((ref) => visit(ref, '.'));
  return missing;
}

/**
 * Which of those files are missing from disk, and the order boot.js injects them in.
 * @param {string} webDir
 * @returns {{ missing: string[], order: string[] }}
 */
export function checkWebAssets(webDir) {
  const boot = readFileSync(join(webDir, 'boot.js'), 'utf8');
  const names = parseAssetNames(readFileSync(join(webDir, 'index.html'), 'utf8'), boot);
  const missing = [
    ...names.filter((name) => !existsSync(join(webDir, name))),
    ...missingModules(webDir, parseModuleRefs(boot)),
  ];
  const order = /const\s+ORDER\s*=\s*\[([^\]]*)\]/.exec(boot);
  return {
    missing,
    order: order ? [...order[1].matchAll(/["']([^"']+)["']/g)].map((m) => m[1]) : [],
  };
}
