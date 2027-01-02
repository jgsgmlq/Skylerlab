// 从后端的 /api/openapi.json 生成前端的两个文件。tools/types.mjs 是读文档、写文件的那一层，这里是纯函数。
//   types.d.ts：每个读接口一行（地址、查询参数、回答的类型），组件按名字放进一个接口。
//   shape.js：每个没有路径参数的读接口，回答最外层必有的键。启动时校验用它，类型在浏览器里不存在。

/**
 * @param {any} schema
 * @returns {boolean}
 */
const isRef = (schema) => Boolean(schema && typeof schema.$ref === 'string');

/**
 * @param {any} schema
 * @returns {string}
 */
const refName = (schema) => schema.$ref.replace('#/components/schemas/', '');

/**
 * @param {any} schema
 * @returns {boolean}
 */
const isObject = (schema) =>
  !isRef(schema) &&
  Boolean(schema) &&
  (schema.type === 'object' || (schema.type === undefined && Boolean(schema.properties)));

/**
 * A property name as TypeScript writes it: bare when it can be, quoted otherwise.
 * @param {string} name
 * @returns {string}
 */
const key = (name) =>
  /^[A-Za-z_$][\w$]*$/.test(name) ? name : `'${name.replace(/\\/g, '\\\\').replace(/'/g, "\\'")}'`;

/**
 * @param {string} text
 * @returns {string}
 */
const paren = (text) => (text.includes(' | ') || text.includes(' & ') ? `(${text})` : text);

/**
 * @param {any} schema
 * @returns {string}
 */
function objectType(schema) {
  const required = new Set(schema.required || []);
  const members = Object.entries(schema.properties || {}).map(
    ([name, property]) => `${key(name)}${required.has(name) ? '' : '?'}: ${tsType(property)};`
  );
  const extra = schema.additionalProperties;
  if (!members.length && (extra === true || (extra && typeof extra === 'object'))) {
    return `Record<string, ${extra === true ? 'any' : tsType(extra)}>`; // a dictionary with nothing else described
  }
  if (extra === true) members.push('[key: string]: any;');
  else if (extra && typeof extra === 'object') members.push(`[key: string]: ${tsType(extra)};`);
  return members.length ? `{ ${members.join(' ')} }` : 'Record<string, any>';
}

/**
 * One JSON Schema as a TypeScript type. References become Schemas['Name']; a dictionary whose values the
 * back end does not describe is Record<string, any>, the same Any the back end writes.
 * @param {any} schema
 * @returns {string}
 */
export function tsType(schema) {
  if (!schema || typeof schema !== 'object') return 'any';
  if (isRef(schema)) return `Schemas['${refName(schema)}']`;
  if (Array.isArray(schema.enum) && schema.enum.length)
    return schema.enum.map((/** @type {any} */ v) => JSON.stringify(v)).join(' | ');
  if (schema.const !== undefined) return JSON.stringify(schema.const);
  const choices = schema.anyOf || schema.oneOf;
  if (Array.isArray(choices)) return choices.map(tsType).map(paren).join(' | ');
  if (Array.isArray(schema.allOf)) return schema.allOf.map(tsType).map(paren).join(' & ');
  let type;
  if (schema.type === 'array') {
    const items = tsType(schema.items);
    type = `${paren(items)}[]`;
  } else if (isObject(schema)) type = objectType(schema);
  else if (schema.type === 'integer' || schema.type === 'number') type = 'number';
  else if (schema.type === 'string' || schema.type === 'boolean' || schema.type === 'null') type = schema.type;
  else if (Array.isArray(schema.type)) {
    type = schema.type.map((/** @type {any} */ one) => tsType({ type: one })).join(' | ');
  } else type = 'any';
  return schema.nullable ? `${type} | null` : type;
}

/**
 * The address without /api, as a type: '/items', or a template when it has a placeholder, `/items/${string}`.
 * @param {string} path
 * @returns {string}
 */
const routeKey = (path) => {
  const short = path.replace(/^\/api(?=\/)/, '');
  return short.includes('{') ? `\`${short.replace(/\{[^}]+\}/g, () => '${string}')}\`` : `'${short}'`;
};

/**
 * How much of the address is written out: the patterns with the most literal text go first, so that of two
 * patterns a call matches (`/items/${string}` and `/items/${string}/content`) the fuller one is chosen.
 * @param {string} path
 * @returns {number}
 */
const literalLength = (path) => path.replace(/\{[^}]+\}/g, '').length;

/**
 * @param {any} doc
 * @param {any} parameter
 * @returns {any}
 */
const resolveParameter = (doc, parameter) => {
  if (!isRef(parameter)) return parameter;
  const name = parameter.$ref.replace('#/components/parameters/', '');
  return doc.components?.parameters?.[name] || {};
};

/**
 * The query string as a TypeScript object: a parameter the route requires is required here too.
 * @param {any} doc
 * @param {any} op
 * @returns {string}
 */
function queryType(doc, op) {
  const params = (op.parameters || [])
    .map((/** @type {any} */ p) => resolveParameter(doc, p))
    .filter((/** @type {any} */ p) => p.in === 'query');
  if (!params.length) return 'undefined';
  const members = params.map((/** @type {any} */ p) => `${key(p.name)}${p.required ? '' : '?'}: ${tsType(p.schema)};`);
  return `{ ${members.join(' ')} }`;
}

/**
 * @param {any} op
 * @returns {string}
 */
function responseType(op) {
  const schema = op.responses?.['200']?.content?.['application/json']?.schema;
  return schema ? tsType(schema) : 'any';
}

/**
 * The types of every read: the components as one interface, then one call signature per read.
 * @param {any} doc
 * @returns {string}
 */
export function typesDts(doc) {
  const schemas = Object.entries(doc.components?.schemas || {}).map(
    ([name, schema]) => `  ${key(name)}: ${tsType(schema)};`
  );
  const reads = Object.entries(doc.paths || {})
    .filter(([, item]) => item && item.get)
    .sort(([a], [b]) => literalLength(b) - literalLength(a) || a.localeCompare(b))
    .map(([path, item]) => {
      const params = (item.get.parameters || [])
        .map((/** @type {any} */ p) => resolveParameter(doc, p))
        .filter((/** @type {any} */ p) => p.in === 'query');
      const optional = !params.some((/** @type {any} */ p) => p.required);
      return `  (path: ${routeKey(path)}, params${optional ? '?' : ''}: ${queryType(doc, item.get)}): Promise<${responseType(item.get)}>;`;
    });
  return [
    '// 由 tools/types.mjs 从后端的 /api/openapi.json 生成，不要手改：接口改了就跑 npm run types。',
    '// Get 的每一条是一个读接口：地址、查询参数、回答。写接口大多还没有响应模型，send 的回答在这里没有类型。',
    'export interface Schemas {',
    ...schemas,
    '}',
    '',
    'export interface Get {',
    ...reads,
    '}',
    '',
  ].join('\n');
}

/**
 * Follow a reference to the schema it names.
 * @param {any} doc
 * @param {any} schema
 * @returns {any}
 */
const resolveSchema = (doc, schema) => {
  const seen = new Set();
  let s = schema;
  while (isRef(s) && !seen.has(s.$ref)) {
    seen.add(s.$ref);
    s = doc.components?.schemas?.[refName(s)] || {};
  }
  return s;
};

/**
 * The keys the answer of a read must have at its top level, for every read that has no path parameter
 * and whose answer names them.
 * @param {any} doc
 * @returns {string}
 */
export function shapeJs(doc) {
  const rows = [];
  for (const [path, item] of Object.entries(doc.paths || {})) {
    if (path.includes('{') || !item || !item.get) continue;
    const schema = resolveSchema(doc, item.get.responses?.['200']?.content?.['application/json']?.schema);
    const parts = Array.isArray(schema.allOf)
      ? [schema, ...schema.allOf.map((/** @type {any} */ p) => resolveSchema(doc, p))]
      : [schema];
    const keys = [...new Set(parts.flatMap((/** @type {any} */ p) => (Array.isArray(p.required) ? p.required : [])))]
      .map(String)
      .sort();
    if (keys.length)
      rows.push(
        `  '${path.replace(/^\/api(?=\/)/, '')}': [${keys.map((k) => `'${k.replace(/'/g, "\\'")}'`).join(', ')}],`
      );
  }
  return [
    '// 由 tools/types.mjs 从后端的 /api/openapi.json 生成，不要手改：接口改了就跑 npm run types。',
    '// 启动时读到的每一份回答，最外层必有的键。web/endpoints/shape-check.js 拿它对。',
    'export const SHAPE = {',
    ...rows,
    '};',
    '',
  ].join('\n');
}
