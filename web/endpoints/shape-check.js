// endpoints/shape-check.js — 启动时校验：每份回答的最外层有没有必有的键。键在 shape.js 里，从后端的 OpenAPI 文档生成。
// 纯函数，不碰页面；写那一行的是 boot.js。

/**
 * @param {Record<string, readonly string[]>} shape 每个读接口的回答最外层必有的键
 * @param {{ path: string, answer: any }[]} reads 启动时读到的：地址和回答
 * @returns {{ path: string, missing: string[] }[]} 缺了键的那些；没有就是空
 */
export function missingKeys(shape, reads) {
  const out = [];
  for (const { path, answer } of reads) {
    const keys = shape[path];
    if (!keys || !keys.length || !answer || typeof answer !== 'object' || Array.isArray(answer)) continue;
    const missing = keys.filter((k) => !(k in answer));
    if (missing.length) out.push({ path, missing });
  }
  return out;
}
