// 前端的类型，从后端的 OpenAPI 文档生成。两个文件都提交进仓库：web/endpoints/types.d.ts（读接口的类型，tsc 用）
// 和 web/endpoints/shape.js（每份回答最外层必有的键，启动时校验用）。
//
// 用法：node tools/types.mjs           重新生成，写进 web/endpoints/
//       node tools/types.mjs --check   重新生成到内存里，和 web/endpoints/ 里的逐字节比，不同就失败。npm run check 跑这个
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import * as prettier from 'prettier';
import { shapeJs, typesDts } from './lib/gen-web-types.mjs';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const OUT = join(ROOT, 'web', 'endpoints');
const PYTHON = join(ROOT, 'backend', '.venv', 'bin', 'python');

/** The back end's document, built from its code: no server has to run. @returns {any} */
function openapi() {
  const run = spawnSync(PYTHON, [join(ROOT, 'tools', 'openapi-dump.py')], {
    cwd: join(ROOT, 'backend'),
    env: { ...process.env, PYTHONPATH: '.' },
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  });
  if (run.status !== 0 || !run.stdout.trim()) {
    throw new Error(`openapi-dump.py 没有跑出来：\n${run.stderr.slice(-2000)}`);
  }
  return JSON.parse(run.stdout);
}

/**
 * @param {string} name
 * @param {string} text
 * @returns {Promise<string>}
 */
const format = async (name, text) =>
  prettier.format(text, {
    ...(await prettier.resolveConfig(join(OUT, name))),
    parser: name.endsWith('.ts') ? 'typescript' : 'babel',
  });

const check = process.argv.includes('--check');
const doc = openapi();
const files = {
  'types.d.ts': typesDts(doc),
  'shape.js': shapeJs(doc),
};
const stale = [];
for (const [name, text] of Object.entries(files)) {
  const target = join(OUT, name);
  const formatted = await format(name, text);
  if (check) {
    const have = existsSync(target) ? readFileSync(target, 'utf8') : null;
    if (have !== formatted) stale.push(name);
  } else {
    writeFileSync(target, formatted);
    console.log(`${name}: ${formatted.split('\n').length} lines`);
  }
}
const reads = Object.values(doc.paths || {}).filter((item) => item && item.get).length;
console.log(
  `${Object.keys(doc.components?.schemas || {}).length} schemas, ${reads} reads, ${Object.keys(doc.paths || {}).length} paths`
);
if (check && stale.length) {
  console.error(`types are stale: ${stale.join(', ')} (run: npm run types)`);
  process.exit(1);
}
if (check) console.log('types are up to date');
