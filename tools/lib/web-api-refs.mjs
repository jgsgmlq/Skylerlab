// 前端写死的接口路径：get('…')、send('方法', '…')、fetch('…')。模板字符串和字符串拼接只能读到前半截，这样的记为 partial。

import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

/**
 * One place the front end names an API path.
 * @typedef {{ path: string, file: string, line: number, partial: boolean }} ApiRef
 */

// A quote, then a slash: the start of a path literal. Captured up to the closing quote or to a `${…}` in a template.
const CALL = /\b(?:get|send|fetch)\(\s*(?:["'][A-Z]+["']\s*,\s*)?(["'`])(\/[^"'`\s$]*)/g;

/**
 * @param {string} source
 * @param {string} file
 * @returns {ApiRef[]}
 */
export function parseApiRefs(source, file) {
  const refs = [];
  for (const m of source.matchAll(CALL)) {
    const literal = m[2];
    const rest = source.slice(m.index + m[0].length, m.index + m[0].length + 2);
    const inTemplate = m[1] === '`' && rest.startsWith('${');
    const concatenated = m[1] !== '`' && /^\s*\+/.test(rest);
    refs.push({
      path: literal.replace(/^\/api\//, '/'),
      file,
      line: source.slice(0, m.index).split('\n').length,
      partial: inTemplate || concatenated || literal.endsWith('/'),
    });
  }
  return refs;
}

/**
 * The API paths named in the hand-written page scripts. wander.js is a bundle and is skipped.
 * @param {string} webDir
 * @returns {ApiRef[]}
 */
export function listWebApiRefs(webDir) {
  const refs = [];
  for (const name of readdirSync(webDir).sort()) {
    if (!name.endsWith('.js') || name === 'wander.js') continue;
    refs.push(...parseApiRefs(readFileSync(join(webDir, name), 'utf8'), name));
  }
  return refs;
}
