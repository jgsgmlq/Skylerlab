// core/api.js — 页面和接口说话，所有的 fetch 都在这里。
// get(路径, 参数) 读；send(方法, 路径, 正文) 写。路径不带 /api 前缀，参数拼在地址后面（数组拼成同名的好几个）。
// 接口没答应（4xx、5xx）抛出的 ApiError 带着服务端的 detail；连不上（服务重启的那几秒）等 5 秒再试一次，还不行才抛。
// 读接口的回答有类型，从后端的 OpenAPI 文档生成（endpoints/types.d.ts，npm run types）。地址写成字面量或者模板字符串才对得上类型；
// '/runs/' + id 这样拼出来的是 string，回答按 any 算。写接口大多还没有响应模型，send 的回答先不给类型。
const BASE = '/api';
const WAIT = 5000;
export class ApiError extends Error {
  constructor(status, message, path) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.path = path;
  }
}
const detailOf = (data, status) => {
  const d = data && typeof data === 'object' ? data.detail : '';
  if (!d) return `接口没有答应：HTTP ${status}`;
  return typeof d === 'string' ? d : JSON.stringify(d);
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
// 同时在路上的请求最多几个：启动一次要问二十几个接口，服务端那边连库的名额有限（池子 5 加 10），一齐问会把它占满、后面的等半分钟
const LIMIT = 6;
let live = 0;
const queue = [];
const slot = () => (live < LIMIT ? (live++, Promise.resolve()) : new Promise((r) => queue.push(r)));
const release = () => {
  const n = queue.shift();
  if (n) n();
  else live--;
};
async function request(method, path, body, attempt) {
  await slot();
  let res;
  try {
    res = await fetch(BASE + path, {
      method,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (e) {
    release();
    if (attempt < 1) {
      await wait(WAIT);
      return request(method, path, body, attempt + 1);
    }
    throw new ApiError(0, `连不上接口（${e && e.message ? e.message : e}）`, path);
  }
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    data = null;
  }
  release();
  if (!res.ok) throw new ApiError(res.status, detailOf(data, res.status), path);
  return data;
}
const qs = (params) => {
  const u = new URLSearchParams();
  Object.keys(params || {}).forEach((k) => {
    const v = params[k];
    if (v === undefined || v === null || v === '') return;
    (Array.isArray(v) ? v : [v]).forEach((x) => u.append(k, x));
  });
  const s = u.toString();
  return s ? '?' + s : '';
};

/**
 * 读一个接口。类型在 endpoints/types.d.ts 的 Get 里，每个读接口一条；参数按接口声明的查，多写一个键、少写一个必填的，
 * 类型检查会说。地址写成字面量或者模板字符串才对得上其中一条。
 *
 * @type {import('../endpoints/types').Get}
 */
export const get = (path, params) => request('GET', path + qs(params), undefined, 0);

/**
 * 写一个接口。回答暂时没有类型。
 *
 * @param {string} method
 * @param {string} path
 * @param {any} [body]
 * @returns {Promise<any>}
 */
export function send(method, path, body) {
  return request(method, path, body, 0);
}

// 页面的脚本到 F2 之前还是 IIFE，从 window.HUB_API 读这三个
window.HUB_API = { get, send, ApiError };
