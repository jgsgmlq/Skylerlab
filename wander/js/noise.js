// noise.js — 一张 32³ 的随机格点，CPU 和 GPU 读同一份数据、做同样的三线性插值，
// 所以着色器里的呼吸量和 JS 里算出来的一致（标签和圆环才能贴在地面上）。
// 另外给一个固定种子的随机数，模拟数据的位置每次打开都一样。

export function mulberry32(a) {
  return function () {
    a |= 0; a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function makeNoise(seed = 7, size = 32) {
  const rnd = mulberry32(seed);
  const data = new Float32Array(size * size * size);
  for (let i = 0; i < data.length; i++) data[i] = rnd();
  const m = size - 1;
  const idx = (a, b, c) => ((a & m) * size + (b & m)) * size + (c & m);
  function noise3(x, y, z) {
    const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z);
    let fx = x - i, fy = y - j, fz = z - k;
    fx = fx * fx * (3 - 2 * fx); fy = fy * fy * (3 - 2 * fy); fz = fz * fz * (3 - 2 * fz);
    const v000 = data[idx(i, j, k)], v100 = data[idx(i + 1, j, k)], v010 = data[idx(i, j + 1, k)], v110 = data[idx(i + 1, j + 1, k)];
    const v001 = data[idx(i, j, k + 1)], v101 = data[idx(i + 1, j, k + 1)], v011 = data[idx(i, j + 1, k + 1)], v111 = data[idx(i + 1, j + 1, k + 1)];
    const a = v000 + (v100 - v000) * fx, b = v010 + (v110 - v010) * fx, c = v001 + (v101 - v001) * fx, d = v011 + (v111 - v011) * fx;
    const e = a + (b - a) * fy, f = c + (d - c) * fy;
    return (e + (f - e) * fz) * 2 - 1;
  }
  return { data, size, noise3, noise2: (x, y) => noise3(x, y, 0.5) };
}

export const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
export const lerp = (a, b, t) => a + (b - a) * t;
export const smoothstep = (e0, e1, x) => { const t = clamp((x - e0) / (e1 - e0), 0, 1); return t * t * (3 - 2 * t); };
// easeInOutCubic
export const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
