// 后端声明的 HTTP 路由，直接从源码读出来，不 import 后端。给「前端调用的路径都存在吗」这条测试用。

/**
 * One route the backend declares.
 * @typedef {{ method: string, path: string, file: string, line: number }} BackendRoute
 */

const METHODS = new Set(['get', 'post', 'put', 'patch', 'delete']);

/**
 * Find the routers one module defines: the variable name and the prefix it was created with.
 * Two routers in one file are common here (`routers = [decks, slides]`), so this returns a map.
 * @param {string} source
 * @returns {Map<string, string>} variable name → prefix ('' when none)
 */
export function parseRouterPrefixes(source) {
  const prefixes = new Map();
  const definition = /^\s*([A-Za-z_]\w*)\s*=\s*APIRouter\((.*)\)\s*$/gm;
  for (const m of source.matchAll(definition)) {
    const prefix = /\bprefix\s*=\s*["']([^"']*)["']/.exec(m[2]);
    prefixes.set(m[1], prefix ? prefix[1] : '');
  }
  return prefixes;
}

/**
 * Read the routes out of one router module's source.
 * @param {string} source
 * @param {string} file a name for the result
 * @returns {BackendRoute[]}
 */
export function parseRoutes(source, file) {
  const prefixes = parseRouterPrefixes(source);
  /** @type {BackendRoute[]} */
  const routes = [];
  const decorator = /@\s*([A-Za-z_]\w*)\.(get|post|put|patch|delete)\(/g;
  for (const m of source.matchAll(decorator)) {
    if (!METHODS.has(m[2]) || !prefixes.has(m[1])) continue;
    const call = readCall(source, m.index + m[0].length);
    const first = /^\s*(["'])([^"']*)\1/.exec(call); // the path is written first, when it is a literal
    if (!first) continue; // the path is built in an expression; not readable without running the code
    const apiPrefix = file === '__init__.py' ? '' : '/api';
    routes.push({
      method: m[2].toUpperCase(),
      path: (apiPrefix + prefixes.get(m[1]) + first[2]).replace(/\/+$/, '') || '/',
      file,
      line: source.slice(0, m.index).split('\n').length,
    });
  }
  return routes;
}

/**
 * The arguments of a call, from just after its opening parenthesis up to the matching closing one. A decorator
 * with long arguments is wrapped over several lines, and a string in-between may hold parentheses of its own.
 * @param {string} source
 * @param {number} from
 * @returns {string}
 */
function readCall(source, from) {
  let depth = 1;
  let quote = '';
  for (let i = from; i < source.length; i++) {
    const c = source[i];
    if (quote) {
      if (c === '\\') i++;
      else if (c === quote) quote = '';
      continue;
    }
    if (c === '"' || c === "'") quote = c;
    else if (c === '(') depth++;
    else if (c === ')' && --depth === 0) return source.slice(from, i);
  }
  return source.slice(from);
}

/**
 * Every route of the back end: the modules under api/, and the `router.py` of each domain that has moved into
 * its own package (`collect/router.py` and, batch by batch, the other domains).
 * @param {string} appDir path to backend/app
 * @param {(name: string) => string[]} listFiles returns the names in a directory
 * @param {(name: string) => string} read returns a file's text
 * @returns {BackendRoute[]}
 */
export function listBackendRoutes(appDir, listFiles, read) {
  /** @type {BackendRoute[]} */
  const routes = [];
  const apiDir = `${appDir}/api`;
  for (const name of listFiles(apiDir)) {
    if (!name.endsWith('.py')) continue;
    routes.push(...parseRoutes(read(`${apiDir}/${name}`), name));
  }
  for (const name of listFiles(appDir)) {
    let inside;
    try {
      inside = listFiles(`${appDir}/${name}`);
    } catch (error) {
      const code = /** @type {{ code?: string }} */ (error).code;
      if (code === 'ENOTDIR' || code === 'ENOENT') continue; // a file, or a link that leads nowhere
      throw error;
    }
    if (!inside.includes('router.py')) continue;
    routes.push(...parseRoutes(read(`${appDir}/${name}/router.py`), `${name}/router.py`));
  }
  return routes;
}

/**
 * Does one path literal used by the front end name this route? A `{param}` segment matches anything. A literal
 * that was cut off (a template or a concatenation) only has to match the beginning of the route. The front end
 * writes its paths without the `/api` the backend declares, so that segment is dropped on both sides.
 * @param {string} literal
 * @param {boolean} partial
 * @param {BackendRoute} route
 * @returns {boolean}
 */
export function routeMatches(literal, partial, route) {
  /** @param {string} path */
  const segments = (path) => path.split('/').filter((/** @type {string} */ s) => s && s !== 'api');
  const wanted = segments(literal);
  const have = segments(route.path);
  // `{name:path}` in FastAPI swallows the rest of the path, slashes included
  const swallow = have.findIndex((/** @type {string} */ s) => /^\{\w+:path\}$/.test(s));
  if (swallow >= 0)
    return (
      wanted.length >= swallow &&
      wanted.slice(0, swallow).every((/** @type {string} */ s, /** @type {number} */ i) => s === have[i])
    );
  if (partial ? have.length < wanted.length : have.length !== wanted.length) return false;
  return wanted.every(
    (/** @type {string} */ segment, /** @type {number} */ i) => segment === have[i] || /^\{[^}]+\}$/.test(have[i])
  );
}
