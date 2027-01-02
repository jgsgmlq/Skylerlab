// 前端写死的接口路径：get('…')、send('方法', '…')、fetch('…')，和 boot.js 启动表里的行（名字、地址）。
// 模板字符串和字符串拼接只能读到前半截，这样的记为 partial。

import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

/**
 * One place the front end names an API path.
 * @typedef {{ path: string, file: string, line: number, partial: boolean }} ApiRef
 */

// A quote, then a slash: the start of a path literal. Captured up to the closing quote or to a `${…}` in a template.
const CALL = /\b(?:get|send|fetch)\(\s*(?:["'][A-Z]+["']\s*,\s*)?(["'`])(\/[^"'`\s$]*)/g;
// A row of the startup table in boot.js: a quoted name, a comma, a quoted address. There the address stands alone,
// not inside a get() call.
const ROW = /\[\s*["'][A-Za-z0-9_]+["']\s*,\s*(["'])(\/[^"'`\s$]*)/g;
/** A pattern and what it read: a call, or a row of the startup table. @type {[RegExp, string][]} */
const PATTERNS = [
  [CALL, 'call'],
  [ROW, 'row'],
];

/**
 * @param {string} source
 * @param {string} file
 * @returns {ApiRef[]}
 */
export function parseApiRefs(source, file) {
  const found = [];
  for (const [regex, kind] of PATTERNS) {
    for (const m of source.matchAll(regex)) {
      const literal = m[2];
      const rest = source.slice(m.index + m[0].length, m.index + m[0].length + 2);
      const inTemplate = kind === 'call' && m[1] === '`' && rest.startsWith('${');
      const concatenated = kind === 'call' && m[1] !== '`' && /^\s*\+/.test(rest);
      found.push({
        index: m.index,
        path: literal.replace(/^\/api\//, '/'),
        partial: inTemplate || concatenated || literal.endsWith('/'),
      });
    }
  }
  return found
    .sort((a, b) => a.index - b.index)
    .map(({ index, path, partial }) => ({ path, file, line: source.slice(0, index).split('\n').length, partial }));
}

/**
 * The API paths named in the hand-written scripts: web/ and its folders (core/, endpoints/). wander.js is a bundle
 * and is skipped.
 * @param {string} webDir
 * @returns {ApiRef[]}
 */
export function listWebApiRefs(webDir) {
  /** @type {ApiRef[]} */
  const refs = [];
  const walk = (/** @type {string} */ dir, /** @type {string} */ prefix) => {
    const entries = readdirSync(dir, { withFileTypes: true });
    for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name))) {
      const name = prefix + entry.name;
      if (entry.isDirectory()) walk(join(dir, entry.name), `${name}/`);
      else if (name.endsWith('.js') && name !== 'wander.js')
        refs.push(...parseApiRefs(readFileSync(join(dir, entry.name), 'utf8'), name));
    }
  };
  walk(webDir, '');
  return refs;
}
