// 接口的前后比对：录下前端读的每一个接口在一套数据上的返回，改前录一次，改后再录一次，逐字节比。
// 给动接口层的批次做验收用（B2 起）。只对着隔离实例跑。
//
//   node tools/contract-check.mjs record http://127.0.0.1:8031 /tmp/contract-before.json
//   node tools/contract-check.mjs diff /tmp/contract-before.json /tmp/contract-after.json
//   node tools/contract-check.mjs time http://127.0.0.1:8031 20     几个大接口的中位耗时，改前改后各量一次
//
// 录的时候按接口自己挑 id（条目、卡片、课题、任务、演示、对话），所以同一份库副本录两次才有可比性：
// 两次录制之间要把库还原。tools/dev-instance.sh fresh 会重新复制，录 second 之前用它。
// 每一条记的是未经解析的正文，所以 diff 比的是字节；正文不同时再按 JSON 比一次，分出「只是键的顺序不同」。
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/** The read endpoints the front end uses, as [name, path, query]. `{x}` is filled from the instance's own data. */
const READS = [
  ['status', '/system/status', ''],
  ['models', '/system/models', ''],
  ['usage', '/usage', '?days=30&tz=480'],
  ['backups', '/backups', ''],
  ['runs', '/runs', '?type=research&limit=100'],
  ['run', '/runs/{run}', ''],
  ['run-events', '/runs/{run}/events', ''],
  ['items', '/items', '?unopened=1&page_size=14&days=30&sort=attention'],
  ['item', '/items/{item}', ''],
  ['item-content', '/items/{item}/content', ''],
  ['item-related', '/items/{item}/related', ''],
  ['radar-runs', '/radar/runs', '?scope=industry&limit=100'],
  ['presets', '/radar/presets', ''],
  ['questions', '/agent-questions', ''],
  ['leads', '/leads', ''],
  ['feeds', '/feeds', ''],
  ['topics', '/topics', ''],
  ['tree', '/kb/tree', ''],
  ['cases', '/kb/cases', '?limit=12'],
  ['authors', '/kb/authors', '?days=30'],
  ['node', '/kb/nodes/{card}', ''],
  ['points', '/kb/points', ''],
  ['proposals', '/kb/proposals', '?status=applied&limit=6'],
  ['research-topics', '/research-topics', ''],
  ['research-topic', '/research-topics/{topic}', ''],
  ['topic-card-search', '/research-topics/{topic}/card-search', '?q=agent'],
  ['topic-diff', '/research-topics/{topic}/diff', '?from=1&to=2'],
  ['topic-estimate', '/research-topics/{topic}/estimate', ''],
  ['topic-version', '/research-topics/{topic}/versions/{n}', ''],
  ['research-list', '/research', ''],
  ['docs', '/kb/docs', ''],
  ['decks', '/slides/decks', ''],
  ['deck', '/slides/decks/{deck}', ''],
  ['slide', '/slides/{slide}', ''],
  ['deck-plan', '/slides/decks/plan/{report}', ''],
  ['deck-download', '/slides/decks/{deck}/download', ''],
  ['deck-asset', '/slides/decks/{deck}/assets/{asset}', ''],
  ['reviews', '/reviews', ''],
  ['review-material', '/reviews/material', '?days=30'],
  ['dashboard', '/dashboard', '?days=7'],
  ['trails', '/trails', ''],
  ['conversations', '/conversations', ''],
  ['conversation-current', '/conversations/current', ''],
  ['conversation-messages', '/conversations/{conversation}/messages', ''],
  ['explainer', '/items/{item}/explainer', ''],
  ['tutor-messages', '/items/{item}/tutor/messages', ''],
  ['preferences', '/preferences', ''],
  ['briefs', '/briefs', '?scope=industry&limit=100&full=1'],
];

/** The reads big enough for the model's check to be felt; [name, path]. */
const TIMED = [
  ['tree', '/kb/tree'],
  ['items', '/items?unopened=1&page_size=14&days=30&sort=attention'],
  ['dashboard', '/dashboard?days=7'], // notes a home visit on the instance it is asked of
];

/** @param {string} base @param {string} path @returns {Promise<any>} */
const get = async (base, path) => (await fetch(`${base}/api${path}`)).json();

/**
 * The ids the templated paths need, taken from the instance so the list holds on any database.
 * @param {string} base
 * @returns {Promise<Record<string, string>>}
 */
async function pickIds(base) {
  /** @param {any} list @param {(row: any) => boolean} [ok] */
  const first = (list, ok = () => true) =>
    Array.isArray(list) ? (list.find((/** @type {any} */ row) => ok(row))?.id ?? '') : '';
  const [items, tree, topics, runs, decks, conversations, docs] = await Promise.all([
    get(base, '/items?page_size=200'),
    get(base, '/kb/tree'),
    get(base, '/research-topics'),
    get(base, '/runs?type=research&limit=50'),
    get(base, '/slides/decks'),
    get(base, '/conversations'),
    get(base, '/kb/docs'),
  ]);
  /** @type {any} */
  let firstCard = null;
  /** @param {any} node */
  const walk = (node) => {
    if (!node || firstCard || typeof node !== 'object') return;
    const kind = node.n?.kind ?? node.kind;
    if (kind === 'card') {
      firstCard = node;
      return;
    }
    for (const child of node.children ?? []) walk(child);
  };
  (tree.roots ?? []).forEach(walk);
  const withReport = (runs.runs ?? []).find((/** @type {any} */ r) => r.has_report);
  const deckId = first(decks.decks);
  const deck = deckId ? await get(base, `/slides/decks/${deckId}`) : null;
  const topicWithVersion = (topics.topics ?? []).find(
    (/** @type {any} */ t) => (t.versions ?? t.version_count ?? 0) > 0 || t.current_version
  );
  return {
    item:
      first(items.items, (/** @type {any} */ row) => row.has_content ?? row.content_status === 'fetched') ||
      first(items.items),
    card: firstCard ? (firstCard.n?.id ?? firstCard.id) : '',
    topic: (topicWithVersion ?? topics.topics?.[0])?.id ?? '',
    n: '1',
    run: withReport?.id ?? first(runs.runs),
    report: withReport?.id ?? '',
    deck: deckId,
    slide: first(deck?.slides),
    asset: first(deck?.assets ?? [], () => true) ?? '',
    conversation: first(conversations.conversations ?? []),
    doc: first(docs.docs),
  };
}

/** @param {string} base @param {string} path @returns {Promise<{ status: number, type: string, ms: number, text: string | null, bytes: number | null }>} */
async function readOne(base, path) {
  const started = performance.now();
  const response = await fetch(`${base}/api${path}`);
  const type = response.headers.get('content-type') ?? '';
  const buffer = Buffer.from(await response.arrayBuffer());
  const isJson = type.includes('json') || type.includes('text');
  return {
    status: response.status,
    type,
    ms: Math.round((performance.now() - started) * 10) / 10,
    text: isJson ? buffer.toString('utf8') : null,
    bytes: isJson ? null : buffer.length,
  };
}

/**
 * @param {string} template
 * @param {Record<string, string>} ids
 * @returns {string[]}
 */
const missing = (template, ids) => [...template.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).filter((k) => !ids[k]);

/**
 * Paths that differ on every call for reasons that are not the interface: a clock, a counter that this very call moves.
 * They are recorded and diffed like the others, but the diff names them so nobody chases them.
 */
export const VOLATILE = new Set(['status', 'usage', 'dashboard', 'conversation-current']);

/**
 * @param {string} base
 * @param {string} outFile
 */
export async function record(base, outFile) {
  const ids = await pickIds(base);
  /** @type {Record<string, any>} */
  const responses = {};
  for (const [name, path, query] of READS) {
    const gap = missing(path, ids);
    if (gap.length) {
      responses[name] = { skipped: `no id for ${gap.join(', ')}` };
      continue;
    }
    const filled = path.replace(/\{(\w+)\}/g, (_, key) => ids[key]) + query;
    try {
      responses[name] = { path: filled, ...(await readOne(base, filled)) };
    } catch (error) {
      responses[name] = { path: filled, error: error instanceof Error ? error.message : String(error) };
    }
  }
  writeFileSync(outFile, `${JSON.stringify({ base, recorded: new Date().toISOString(), ids, responses }, null, 1)}\n`);
  const skipped = Object.entries(responses)
    .filter(([, r]) => r.skipped)
    .map(([name, r]) => `${name} (${r.skipped})`);
  console.log(
    `recorded ${Object.keys(responses).length - skipped.length} of ${READS.length} reads${skipped.length ? `; skipped ${skipped.join(', ')}` : ''}`
  );
}

/**
 * Compare two recordings byte by byte; where the bytes differ, say whether the JSON is still equal (key order only).
 * @param {string} beforeFile
 * @param {string} afterFile
 * @returns {{ same: string[], reordered: string[], changed: string[], skipped: string[], missing: string[] }}
 */
export function compare(beforeFile, afterFile) {
  /** @type {any} */
  const before = JSON.parse(readFileSync(beforeFile, 'utf8'));
  /** @type {any} */
  const after = JSON.parse(readFileSync(afterFile, 'utf8'));
  /** @param {any} value @returns {any} */
  const sorted = (value) => {
    if (Array.isArray(value)) return value.map(sorted);
    if (value && typeof value === 'object') {
      return Object.fromEntries(
        Object.keys(value)
          .sort()
          .map((key) => [key, sorted(value[key])])
      );
    }
    return value;
  };
  const same = [];
  const reordered = [];
  const changed = [];
  const skipped = [];
  const missing = [];
  for (const [name] of READS) {
    const a = before.responses[name];
    const b = after.responses[name];
    if (!a || !b) {
      missing.push(name);
    } else if (a.skipped || b.skipped || a.error || b.error) {
      skipped.push(name);
    } else if (a.status === b.status && a.type === b.type && a.text === b.text && a.bytes === b.bytes) {
      same.push(name);
    } else if (
      a.status === b.status &&
      JSON.stringify(sorted(JSON.parse(a.text))) === JSON.stringify(sorted(JSON.parse(b.text)))
    ) {
      reordered.push(name);
    } else {
      changed.push(name);
    }
  }
  return { same, reordered, changed, skipped, missing };
}

/**
 * The median and the shortest of several requests per read, after two warm-up rounds.
 * @param {string} base
 * @param {number} runs
 */
export async function timing(base, runs = 12) {
  for (const [name, path] of TIMED) {
    const times = [];
    let kilobytes = 0;
    for (let round = 0; round < runs + 2; round++) {
      const started = performance.now();
      const response = await fetch(`${base}/api${path}`);
      kilobytes = Buffer.from(await response.arrayBuffer()).byteLength / 1024;
      if (round >= 2) times.push(performance.now() - started);
    }
    times.sort((a, b) => a - b);
    const median = times[Math.floor(times.length / 2)];
    console.log(
      `${name.padEnd(10)} median ${median.toFixed(1)} ms   shortest ${times[0].toFixed(1)} ms   ${kilobytes.toFixed(0)} KB`
    );
  }
}

/** @param {Awaited<ReturnType<typeof compare>>} result @param {string} beforeFile @param {string} afterFile */
function report(result, beforeFile, afterFile) {
  console.log(
    `same: ${result.same.length}  key order only: ${result.reordered.length}  changed: ${result.changed.length}  skipped: ${result.skipped.length}  missing: ${result.missing.length}`
  );
  if (result.reordered.length) console.log(`key order only: ${result.reordered.join(', ')}`);
  if (result.skipped.length) console.log(`skipped: ${result.skipped.join(', ')}`);
  if (result.missing.length) console.log(`missing on one side: ${result.missing.join(', ')}`);
  /** @type {any} */
  const before = JSON.parse(readFileSync(beforeFile, 'utf8'));
  /** @type {any} */
  const after = JSON.parse(readFileSync(afterFile, 'utf8'));
  for (const name of result.changed) {
    const a = before.responses[name];
    const b = after.responses[name];
    const note = VOLATILE.has(name) ? '  (changes on every call: clock or counter)' : '';
    console.log(
      `CHANGED ${name}  ${a.path}  ${a.status} ${a.text?.length ?? a.bytes} -> ${b.status} ${b.text?.length ?? b.bytes}${note}`
    );
    if (a.text && b.text) {
      try {
        const leaves = differing(JSON.parse(a.text), JSON.parse(b.text), '$', 0);
        for (const leaf of leaves.slice(0, 8)) console.log(`    ${leaf}`);
        if (leaves.length > 8) console.log(`    … ${leaves.length - 8} more`);
      } catch {
        console.log('    (not JSON)');
      }
    }
  }
}

/**
 * @param {any} a
 * @param {any} b
 * @param {string} path
 * @param {number} depth
 * @param {any[]} [out]
 * @returns {string[]}
 */
function differing(a, b, path, depth, out = []) {
  if (out.length >= 400 || a === b) return out;
  if (typeof a !== typeof b || a === null || b === null || typeof a !== 'object') {
    out.push(`${path}: ${JSON.stringify(a)?.slice(0, 60)} -> ${JSON.stringify(b)?.slice(0, 60)}`);
    return out;
  }
  if (Array.isArray(a) || Array.isArray(b)) {
    const n = Math.max(a.length, b.length);
    if (a.length !== b.length) out.push(`${path}: ${a.length} -> ${b.length} items`);
    for (let i = 0; i < n && out.length < 400; i++) differing(a[i], b[i], `${path}[${i}]`, depth + 1, out);
    return out;
  }
  for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
    if (depth > 12) break;
    differing(a[key], b[key], `${path}.${key}`, depth + 1, out);
  }
  return out;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const [command, x, y] = process.argv.slice(2);
  if (command === 'record' && x && y) {
    await record(x, y);
  } else if (command === 'diff' && x && y) {
    const result = compare(x, y);
    report(result, x, y);
    process.exit(result.changed.length ? 1 : 0);
  } else if (command === 'time' && x) {
    await timing(x, Number(y) || 12);
  } else {
    console.error(
      '用法：node tools/contract-check.mjs record <base> <out.json> | diff <before.json> <after.json> | time <base> [轮数]'
    );
    process.exit(2);
  }
}
