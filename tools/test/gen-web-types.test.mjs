import assert from 'node:assert/strict';
import test from 'node:test';
import { shapeJs, typesDts } from '../lib/gen-web-types.mjs';

const DOC = {
  openapi: '3.1.0',
  paths: {
    '/api/items': {
      get: {
        parameters: [
          { name: 'unopened', in: 'query', required: false, schema: { type: 'integer', default: 0 } },
          { name: 'ids', in: 'query', required: false, schema: { type: 'array', items: { type: 'string' } } },
        ],
        responses: {
          200: {
            description: 'OK',
            content: { 'application/json': { schema: { $ref: '#/components/schemas/ItemsResponse' } } },
          },
        },
      },
    },
    '/api/items/{item_id}': {
      get: {
        parameters: [{ name: 'item_id', in: 'path', required: true, schema: { type: 'string' } }],
        responses: {
          200: {
            description: 'OK',
            content: { 'application/json': { schema: { $ref: '#/components/schemas/ItemDetail' } } },
          },
        },
      },
      post: {
        responses: {
          200: {
            description: 'OK',
            content: { 'application/json': { schema: { type: 'object', additionalProperties: true } } },
          },
        },
      },
    },
    '/api/reviews/material': {
      get: {
        parameters: [{ name: 'days', in: 'query', required: true, schema: { type: 'integer' } }],
        responses: {
          200: {
            description: 'OK',
            content: { 'application/json': { schema: { $ref: '#/components/schemas/Free' } } },
          },
        },
      },
    },
    '/api/decks/{deck_id}/download': {
      get: {
        responses: {
          200: {
            description: 'OK',
            content: { 'application/octet-stream': { schema: { type: 'string', format: 'binary' } } },
          },
        },
      },
    },
  },
  components: {
    schemas: {
      ItemsResponse: {
        type: 'object',
        required: ['items', 'total'],
        properties: {
          items: { type: 'array', items: { $ref: '#/components/schemas/ItemRow' } },
          total: { type: 'integer' },
          page: { type: 'integer', default: 1 },
        },
      },
      ItemRow: {
        type: 'object',
        required: ['id', 'title', 'starred', 'note'],
        properties: {
          id: { type: 'string' },
          title: { type: 'string' },
          starred: { type: 'boolean' },
          note: { anyOf: [{ type: 'string' }, { type: 'null' }] },
          summary: { type: 'string', default: '' },
          meta: { type: 'object', additionalProperties: true },
          tags: { type: 'object', additionalProperties: { type: 'string' } },
          kind: { type: 'string', enum: ['paper', 'repo'] },
          published_at: { type: 'string', format: 'date-time' },
          'x-y': { type: 'number' },
        },
      },
      ItemDetail: {
        allOf: [
          { $ref: '#/components/schemas/ItemRow' },
          {
            type: 'object',
            required: ['text'],
            properties: { text: { type: 'string' }, next: { $ref: '#/components/schemas/ItemDetail' } },
          },
        ],
      },
      Free: { type: 'object', additionalProperties: true },
    },
  },
};

/** @param {string} s */
const flat = (s) => s.replace(/\s+/g, ' ');

test('components become one interface; a reference names its member', () => {
  const t = flat(typesDts(DOC));
  assert.match(
    t,
    /export interface Schemas \{ ItemsResponse: \{ items: Schemas\['ItemRow'\]\[\]; total: number; page\?: number; \};/
  );
  assert.match(
    t,
    /ItemRow: \{ id: string; title: string; starred: boolean; note: string \| null; summary\?: string; meta\?: Record<string, any>; tags\?: Record<string, string>; kind\?: ['"]paper['"] \| ['"]repo['"]; published_at\?: string; ['"]x-y['"]\?: number; \};/
  );
  assert.match(
    t,
    /ItemDetail: Schemas\['ItemRow'\] & \{ text: string; next\?: Schemas\['ItemDetail'\]; \}; Free: Record<string, any>; \}/
  );
});

test('every read is one call signature: the address without /api, its query, its answer', () => {
  const t = flat(typesDts(DOC));
  assert.match(
    t,
    /export interface Get \{ \(path: '\/reviews\/material', params: \{ days: number; \}\): Promise<Schemas\['Free'\]>; /
  );
  assert.match(t, /\(path: `\/decks\/\$\{string\}\/download`, params\?: undefined\): Promise<any>; /);
  assert.match(t, /\(path: `\/items\/\$\{string\}`, params\?: undefined\): Promise<Schemas\['ItemDetail'\]>; /);
  assert.match(
    t,
    /\(path: '\/items', params\?: \{ unopened\?: number; ids\?: string\[\]; \}\): Promise<Schemas\['ItemsResponse'\]>; \}/
  );
  assert.ok(!t.includes("'/items/{item_id}'"), 'the placeholder becomes a template pattern');
  assert.ok(
    t.indexOf('`/items/${string}`') < t.indexOf("'/items'"),
    'the fuller pattern stands before the shorter one it contains'
  );
  assert.ok(!t.includes('post'), 'a write has no signature yet');
});

test('shape.js lists, per read without a path parameter, the keys its answer must have', () => {
  const s = shapeJs(DOC);
  assert.match(s, /export const SHAPE = \{\n {2}'\/items': \['items', 'total'\],\n\};\n$/);
  assert.ok(!s.includes('/items/${string}'), 'a read with a path parameter is not in the table');
  assert.ok(!s.includes('/reviews/material'), 'a free-form answer has nothing to check');
  assert.ok(!s.includes('download'), 'a file is not a read the page makes through get()');
});
