// 首页和启动脚本依赖的文件：index.html 读的脚本和样式、boot.js 按顺序注入的脚本，都要在磁盘上。
// 这是只读的静态检查，跑得很快，每次 npm run check 都跑。

import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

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
export function checkWebAssets(webDir) {
  const names = parseAssetNames(
    readFileSync(join(webDir, 'index.html'), 'utf8'),
    readFileSync(join(webDir, 'boot.js'), 'utf8')
  );
  const missing = names.filter((name) => !existsSync(join(webDir, name)));
  const order = /const\s+ORDER\s*=\s*\[([^\]]*)\]/.exec(readFileSync(join(webDir, 'boot.js'), 'utf8'));
  return {
    missing,
    order: order ? [...order[1].matchAll(/["']([^"']+)["']/g)].map((m) => m[1]) : [],
  };
}
