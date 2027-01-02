import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { ROOT } from '../lib/paths.mjs';
import { checkWebAssets, parseAssetNames, parseModuleRefs } from '../lib/static-assets.mjs';

test('a module names the files it imports, static and dynamic; a type import is not a file', () => {
  const source = [
    "import { get } from '../core/api.js';",
    "import './shape.js';",
    "const { assemble } = await import('./endpoints/assemble.js');",
    'import {',
    '  a,',
    '  b,',
    "} from './x.js';",
    "const s = 'not an import';",
    "/** @template {import('../endpoints/types').GetPath} P */",
  ].join('\n');
  assert.deepEqual(parseModuleRefs(source), ['../core/api.js', './shape.js', './endpoints/assemble.js', './x.js']);
});

test('a module that boot.js imports, or that one of those imports, and that is not on disk is reported', () => {
  const dir = mkdtempSync(join(tmpdir(), 'assets-'));
  writeFileSync(join(dir, 'index.html'), '<script src="press.js"></script>');
  writeFileSync(join(dir, 'boot.js'), "await import('./core/api.js');");
  writeFileSync(join(dir, 'press.js'), '');
  mkdirSync(join(dir, 'core'));
  writeFileSync(join(dir, 'core', 'api.js'), "import { x } from '../endpoints/gone.js';\nexport const y = 1;");
  assert.deepEqual(checkWebAssets(dir).missing, ['endpoints/gone.js']);
});

test('index.html and boot.js name the files they depend on', () => {
  const html =
    '<link rel="stylesheet" href="style.css">\n<script src="press.js"></script>\n<script src="boot.js"></script>';
  const boot = "const API_SRC = 'api.js';\nconst ORDER = ['app.js', 'entrance.js', \"library.js\"];";
  assert.deepEqual(parseAssetNames(html, boot), [
    'press.js',
    'boot.js',
    'style.css',
    'app.js',
    'entrance.js',
    'library.js',
    'api.js',
  ]);
});

test('a missing file is reported, and the injection order is returned', () => {
  const dir = mkdtempSync(join(tmpdir(), 'assets-'));
  writeFileSync(join(dir, 'index.html'), '<script src="press.js"></script>');
  writeFileSync(join(dir, 'boot.js'), "const ORDER = ['gone.js', 'later.js'];");
  writeFileSync(join(dir, 'press.js'), '');
  writeFileSync(join(dir, 'later.js'), '');
  assert.deepEqual(checkWebAssets(dir), { missing: ['gone.js'], order: ['gone.js', 'later.js'] });
});

test('the real web/ loads: every file index.html and boot.js name is on disk', () => {
  const { missing, order } = checkWebAssets(join(ROOT, 'web'));
  assert.deepEqual(missing, [], `boot or index.html name files that do not exist: ${missing.join(', ')}`);
  assert.equal(order[0], 'app.js');
  assert.ok(order.includes('paths.js') && order.includes('common.js'));
});
