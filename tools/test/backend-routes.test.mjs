import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import test from 'node:test';
import { listBackendRoutes, parseRoutes, routeMatches } from '../lib/backend-routes.mjs';
import { ROOT, listFiles } from '../lib/paths.mjs';

const SAMPLE = `
router = APIRouter(prefix="/kb", tags=["kb"])
decks = APIRouter(prefix="/slides/decks")
other = APIRouter()

@router.get("/tree")
def tree(): ...

@decks.post("/{deck_id}/slides")
def add_slide(): ...

@other.get("")            # a router with no prefix: the path is /api
def root(): ...

@router.get(SOME_CONSTANT)  # not readable without running the code: skipped on purpose
def built(): ...

@router.get("/x", dependencies=[Depends(_guard)])
def with_deps(): ...

@decks.get(
    "/{deck_id}/download",
    responses={200: {"content": {"application/x(a;b)": {"schema": {"type": "string"}}}}},
)
def download(): ...
`;

test('a router module yields its routes with the prefix, the method and the line', () => {
  const routes = parseRoutes(SAMPLE, 'kb.py');
  assert.deepEqual(
    routes.map((r) => `${r.method} ${r.path}:${r.line}`),
    [
      'GET /api/kb/tree:6',
      'POST /api/slides/decks/{deck_id}/slides:9',
      'GET /api:12',
      'GET /api/kb/x:18',
      'GET /api/slides/decks/{deck_id}/download:21', // wrapped over several lines
    ]
  );
});

test('a domain that moved into its own package is read through its router.py', () => {
  /** @type {Record<string, string[] | string>} */
  const files = {
    '/app': ['api', 'collect', 'knowledge', 'main.py'],
    '/app/api': ['kb.py'],
    '/app/collect': ['router.py', 'ingest.py'], // only router.py holds routes
    '/app/knowledge': ['tree.py'], // no package of routes yet: nothing to read
    '/app/api/kb.py': 'router = APIRouter(prefix="/kb")\n@router.get("/tree")\ndef tree(): ...\n',
    '/app/collect/ingest.py': '@items.get("/never")\ndef never(): ...\n',
    '/app/collect/router.py': SAMPLE,
  };
  /** @param {string} dir @returns {string[]} */
  const notDirectory = (dir) => {
    if (!(dir in files)) throw Object.assign(new Error(`${dir} is not a directory`), { code: 'ENOTDIR' });
    return /** @type {string[]} */ (files[dir]);
  };
  const routes = listBackendRoutes('/app', notDirectory, (file) => /** @type {string} */ (files[file]));
  assert.deepEqual(
    routes.map((r) => `${r.file} ${r.method} ${r.path}`),
    [
      'kb.py GET /api/kb/tree',
      'collect/router.py GET /api/kb/tree',
      'collect/router.py POST /api/slides/decks/{deck_id}/slides',
      'collect/router.py GET /api',
      'collect/router.py GET /api/kb/x',
      'collect/router.py GET /api/slides/decks/{deck_id}/download',
    ]
  );
});

test('the real backend: every route is under /api, paths are unique per method, and there are at least 131', () => {
  const appDir = join(ROOT, 'backend', 'app');
  const routes = listBackendRoutes(appDir, listFiles, (file) => readFileSync(file, 'utf8'));
  assert.ok(routes.length >= 131, `only ${routes.length} routes parsed`);
  assert.ok(
    routes.every((r) => r.path.startsWith('/api')),
    'a route outside /api'
  );
  const seen = new Set();
  const doubles = routes.filter((r) => seen.has(`${r.method} ${r.path}`) || !seen.add(`${r.method} ${r.path}`));
  assert.deepEqual(doubles, [], 'two handlers for one method and path');
});

test('a literal names a route when its segments match, with {param} standing for any segment', () => {
  const route = { method: 'POST', path: '/api/slides/decks/{deck_id}/slides', file: 'x.py', line: 1 };
  assert.equal(routeMatches('/slides/decks', false, route), false);
  assert.equal(routeMatches('/slides/decks', true, route), true, 'a prefix matches the start of a route');
  assert.equal(routeMatches('/slides/decks/abc/slides', false, route), true);
  assert.equal(routeMatches('/slides/decks/abc', true, route), true);
  assert.equal(routeMatches('/slides/decks/abc/stages', true, route), false);
});

test('a path with a param that swallows a slash is still one segment', () => {
  const route = { method: 'GET', path: '/api/kb/tree/{path:path}', file: 'x.py', line: 1 };
  assert.equal(routeMatches('/kb/tree/a/b', false, route), true);
});
