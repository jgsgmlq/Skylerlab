import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { ROOT } from '../lib/paths.mjs';
import { checkWebAssets, parseAssetNames } from '../lib/static-assets.mjs';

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
