import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';
import { listBackendRoutes, routeMatches } from '../lib/backend-routes.mjs';
import { ROOT, listFiles } from '../lib/paths.mjs';
import { listWebApiRefs, parseApiRefs } from '../lib/web-api-refs.mjs';

test('a path literal is read out of get, send, fetch and a row of the startup table; templates and concatenations are marked partial', () => {
  const source = [
    "const a = get('/kb/tree');",
    "const b = send('POST', '/leads/' + id + '/track', { dig: false });",
    'const c = get(`/runs/${id}/events`);',
    "await fetch('/api/slides/decks/from-report', { method: 'POST' });",
    "const d = get('/items', { page_size: 1 });",
    "const STARTUP = [['docs', '/kb/docs'], ['usage', '/usage', () => ({ days: 30 })]];",
  ].join('\n');
  assert.deepEqual(parseApiRefs(source, 'a.js'), [
    { path: '/kb/tree', file: 'a.js', line: 1, partial: false },
    { path: '/leads/', file: 'a.js', line: 2, partial: true },
    { path: '/runs/', file: 'a.js', line: 3, partial: true },
    { path: '/slides/decks/from-report', file: 'a.js', line: 4, partial: false },
    { path: '/items', file: 'a.js', line: 5, partial: false },
    { path: '/kb/docs', file: 'a.js', line: 6, partial: false },
    { path: '/usage', file: 'a.js', line: 6, partial: false },
  ]);
});

test('the real front end only calls paths the real backend declares', () => {
  const routes = listBackendRoutes(join(ROOT, 'backend', 'app'), listFiles, (file) => readFileSync(file, 'utf8'));
  const refs = listWebApiRefs(join(ROOT, 'web'));
  assert.ok(refs.length > 60, `only ${refs.length} references parsed`);
  const unknown = refs.filter((ref) => !routes.some((route) => routeMatches(ref.path, ref.partial, route)));
  const shown = unknown.map((ref) => `  ${ref.file}:${ref.line}  ${ref.path}${ref.partial ? '…' : ''}`);
  assert.deepEqual(shown, [], `the front end calls paths the backend does not declare:\n${shown.join('\n')}`);
});
