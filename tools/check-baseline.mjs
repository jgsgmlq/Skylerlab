// 一条检查的基线。老代码里已有的错误记在 tools/baselines/<名字>.json 里，每次运行只允许「没有新的」；
// 老的错修掉了，基线只许变短。新代码不能再往基线里加东西。
//
// 用法：node tools/check-baseline.mjs <名字> [--save] [--init] -- <命令…>
//   --init  第一次运行，把现在的错记成基线
//   --save  这一次没有新的错，把变短后的基线写回去
// 命令的输出按 tsc 或 pyright 的文本格式解析（自动识别是哪一种）。
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');

/**
 * One diagnostic, without its line number: line numbers move with every edit, and a baseline that moves is not a baseline.
 * @typedef {{ file: string, code: string, message: string }} Diagnostic
 */

const TSC = /^(.+?)\(\d+,\d+\): error (TS\d+): (.*)$/;
const PYRIGHT = /^\s*(\S+?):\d+:\d+ - error: (.*)$/;

/**
 * Parse what tsc or pyright print. A message that runs over several lines is one diagnostic.
 * @param {string} text
 * @returns {Diagnostic[]}
 */
export function parseDiagnostics(text) {
  const out = [];
  let current = null;
  for (const raw of text.split('\n')) {
    const tsc = TSC.exec(raw);
    const pyright = PYRIGHT.exec(raw);
    if (tsc) {
      current = { file: tsc[1], code: tsc[2], message: tsc[3] };
      out.push(current);
    } else if (pyright) {
      // a short message ends with its rule name on the same line; a long one prints the rule on a line of its own
      const rule = /\((\w+)\)\s*$/.exec(pyright[2]);
      current = {
        file: pyright[1],
        code: rule ? rule[1] : 'error',
        message: rule ? pyright[2].slice(0, rule.index).trim() : pyright[2].trim(),
      };
      out.push(current);
    } else if (current) {
      const rule = /^\s*\((\w+)\)\s*$/.exec(raw); // pyright ends a long message with its rule name on a line of its own
      if (rule) current.code = rule[1];
      else if (/^\s+\S/.test(raw)) current.message += ' ' + raw.trim();
    }
  }
  for (const d of out) {
    // pyright prints absolute paths and tsc paths relative to where it ran; both become relative to the repository
    const abs = join(ROOT, d.file);
    if (existsSync(abs)) d.file = relative(ROOT, abs);
  }
  return out;
}

/**
 * @param {Diagnostic[]} list
 * @returns {Map<string, number>}
 */
export function counts(list) {
  const map = new Map();
  for (const d of list) {
    const key = `${d.file} ${d.code} ${d.message}`;
    map.set(key, (map.get(key) ?? 0) + 1);
  }
  return map;
}

/**
 * Diagnostics that are new, and ones that were in the baseline and are gone now.
 * @param {Map<string, number>} base
 * @param {Map<string, number>} now
 * @returns {{ added: string[], fixed: string[] }}
 */
export function diffCounts(base, now) {
  const added = [];
  const fixed = [];
  for (const [key, n] of now) if (n > (base.get(key) ?? 0)) added.push(key);
  for (const [key, n] of base) if ((now.get(key) ?? 0) < n) fixed.push(key);
  return { added, fixed };
}

/**
 * @param {string[]} argv
 * @returns {{ name: string, init: boolean, save: boolean, command: string[] }}
 */
export function parseArguments(argv) {
  const split = argv.indexOf('--');
  const flags = split < 0 ? argv : argv.slice(0, split);
  const command = split < 0 ? [] : argv.slice(split + 1);
  const name = flags.find((f) => !f.startsWith('--'));
  if (!name || !command.length) {
    console.error('用法：node tools/check-baseline.mjs <名字> [--save | --init] -- <命令…>');
    process.exit(2);
  }
  return { name, init: flags.includes('--init'), save: flags.includes('--save'), command };
}

/**
 * Run one check against its baseline. Exit 0 when nothing new appeared, 1 when it did, 2 when the check itself broke.
 * @param {string} name
 * @param {string[]} command
 * @param {{ init: boolean, save: boolean }} options
 */
export function main(name, command, options) {
  const file = join(ROOT, 'tools', 'baselines', `${name}.json`);
  const run = spawnSync(command[0], command.slice(1), { cwd: ROOT, encoding: 'utf8', maxBuffer: 256 * 1024 * 1024 });
  const output = `${run.stdout ?? ''}${run.stderr ?? ''}`;
  const now = counts(parseDiagnostics(output));
  // tsc exits 1 or 2 and pyright 1 when they found errors, 0 when clean. A failed exit that printed no diagnostic at all
  // means the check itself broke (a missing binary, a bad config).
  const broke = Boolean(run.error) || run.status === null || run.status > 2 || (run.status !== 0 && now.size === 0);
  if (broke) {
    console.error(`${name}: the check did not run.`, String(run.error ?? ''), output.slice(0, 400));
    process.exit(2);
  }
  const total = [...now.values()].reduce((a, b) => a + b, 0);
  const record = { diagnostics: Object.fromEntries([...now].sort(([a], [b]) => (a < b ? -1 : 1))) };
  const write = () => {
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, `${JSON.stringify(record, null, 2)}\n`);
  };
  if (options.init) {
    write();
    console.log(`${name}: baseline recorded, ${total} diagnostics.`);
    return;
  }
  if (!existsSync(file)) {
    console.error(
      `${name}: tools/baselines/${name}.json does not exist. Run once with --init to record the current errors.`
    );
    process.exit(2);
  }
  /** @type {Record<string, number>} */
  const stored = existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')).diagnostics ?? {}) : {};
  const base = new Map(Object.entries(stored));
  const { added, fixed } = diffCounts(base, now);
  const baseTotal = [...base.values()].reduce((a, b) => a + b, 0);
  if (added.length) {
    console.error(
      `${name}: ${added.length} new ${added.length === 1 ? 'diagnostic' : 'diagnostics'} (${fixed.length} old ones fixed).\n`
    );
    for (const key of added.slice(0, 25)) console.error(`  NEW ${key}`);
    if (added.length > 25) console.error(`  … ${added.length - 25} more`);
    process.exit(1);
  }
  if (options.save && fixed.length) write();
  console.log(
    `${name}: ${total} known, 0 new, ${fixed.length} fixed since the baseline of ${baseTotal}${fixed.length && !options.save ? ' (run with --save to lower the baseline)' : ''}.`
  );
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const { name, command, init, save } = parseArguments(process.argv.slice(2));
  main(name, command, { init, save });
}
