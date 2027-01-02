import assert from 'node:assert/strict';
import test from 'node:test';
import { missingKeys } from '../../web/endpoints/shape-check.js';

test('an answer that lacks a key the shape requires is named, with the keys it lacks', () => {
  const shape = { '/items': ['items', 'total'], '/kb/tree': ['roots'], '/feeds': [] };
  const reads = [
    { path: '/items', answer: { items: [] } },
    { path: '/kb/tree', answer: { roots: [], extra: 1 } },
    { path: '/kb/docs', answer: { docs: [] } },
    { path: '/feeds', answer: {} },
    { path: '/dashboard', answer: null },
    { path: '/runs', answer: [] },
  ];
  assert.deepEqual(missingKeys(shape, reads), [{ path: '/items', missing: ['total'] }]);
});
