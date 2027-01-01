import assert from 'node:assert/strict';
import test from 'node:test';
import { parseArguments, parseDiagnostics, diffCounts, counts } from '../check-baseline.mjs';

test('tsc output: one diagnostic per message, without the line number', () => {
  const text = [
    'web/app.js(89,20): error TS2363: The right-hand side of an arithmetic operation must be of type',
    `  'any', 'number', 'bigint' or an enum type.`,
    `web/common.js(30,5): error TS2345: Argument of type 'Date' is not assignable to parameter of type 'number'.`,
    '',
    'Found 2 errors in 2 files.',
    '',
  ].join('\n');
  const list = parseDiagnostics(text);
  assert.equal(list.length, 2);
  assert.equal(list[0].code, 'TS2363');
  assert.match(list[0].message, /enum type\.$/);
  assert.equal(list[1].file, 'web/common.js');
});

test('pyright output: the rule name in parentheses is the code', () => {
  const text = [
    '  /repo/backend/app/api/kb.py:57:37 - error: Argument of type "ConversationMessage" cannot be',
    '      assigned to parameter "message" of type "TutorMessage"',
    '      (reportArgumentType)',
    '1 error, 0 warnings, 0 informations',
  ].join('\n');
  const list = parseDiagnostics(text);
  assert.equal(list.length, 1);
  assert.equal(list[0].code, 'reportArgumentType');
  assert.match(list[0].message, /"TutorMessage"$/);
});

test('the same diagnostic twice counts twice, and the diff names what is new and what is fixed', () => {
  const base = new Map([
    ['a.py reportOptionalMemberAccess x', 2],
    ['a.py reportArgumentType y', 1],
  ]);
  const now = new Map([
    ['a.py reportOptionalMemberAccess x', 1],
    ['b.py reportArgumentType y', 1],
  ]);
  assert.deepEqual(diffCounts(base, now), {
    added: ['b.py reportArgumentType y'],
    fixed: ['a.py reportOptionalMemberAccess x', 'a.py reportArgumentType y'],
  });
  assert.equal(
    counts([
      { file: 'a', code: 'c', message: 'm' },
      { file: 'a', code: 'c', message: 'm' },
    ]).get('a c m'),
    2
  );
});

test('arguments: the name, the flags, and the command after --', () => {
  assert.deepEqual(parseArguments(['tsc-web', '--save', '--', 'npx', 'tsc', '-p', 'x.json']), {
    name: 'tsc-web',
    init: false,
    save: true,
    command: ['npx', 'tsc', '-p', 'x.json'],
  });
});
