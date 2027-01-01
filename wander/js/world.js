// world.js — 把知识树摆到地上，再算出一张高度场。
// 规则：高 = 站得稳。顶层分支是大陆，分支是山脉，卡是山脊上的峰；
// 峰高由这张卡站得多稳决定（来源多、被案例用得多就高，单一来源的矮，标过时的塌）。
// 噪声只负责基础起伏和细部，不决定造型。

import { makeNoise, clamp, smoothstep } from './noise.js';
import { BRANCHES, ALL_CARDS } from './hub-data.js';

export const WORLD = 60;   // 世界半宽（单位）
export const N = 384;      // 高度场分辨率

// 四块大陆：中心、半径、抬升、朝向、拉伸。故意不对称：搭建最大且偏左后，测评偏右后，模型小而在右前，背景是左前一道长梁。
const CONTINENTS = {
  build:   { c: [-24, -14], r: 28, h: 7.6, rot: -0.45, el: 1.30 },
  eval:    { c: [25, -24],  r: 21, h: 6.8, rot: 0.55,  el: 1.15 },
  models:  { c: [29, 23],   r: 13, h: 5.2, rot: -0.20, el: 1.00 },
  context: { c: [-20, 31],  r: 17, h: 4.0, rot: 0.95,  el: 1.55 },
  // Hub 的两个领域。大支向左前方展开，较小的一支在右后方。
  root0:   { c: [-15, -10], r: 35, h: 7.7, rot: -.32, el: 1.04 },
  root1:   { c: [26, -12],  r: 25, h: 7.4, rot: .48,  el: 1.16 },
};
// 正式树的顶层分支 id 是 ULID，对不上 root0、root1，按名字找。
const CONTINENT_BY_NAME = { 搭建: 'root0', 测评: 'root1' };
const RIDGE_CAP = 10;      // 一条山脉的卡数超过这个数就不再长高
const HEIGHT_CAP = 20;     // 整张高度场的上限。示例数据最高 16，机位是按它定的
// 离线 Hub 的五个分支按纵深分层。只指定山脊端点，卡位仍由树的次序和证据量生成。
const RIDGES = {
  group1: [-35, -27, 8, -34],   // 模型接入
  group2: [-16, -8, 1, 0],      // 知识与检索
  group3: [-33, 6, -20, 25],    // 工具连接
  group4: [-6, 22, 20, 18],     // 开发工具
  group0: [15, -16, 37, -10],  // 任务与基准
};

// 大陆之间用山脊连起来，连成一条山脉，中间的低处是垭口。
// 顺序是背景、搭建、测评、模型：从左前绕到右后，正面敞开，人站在谷口往里看。
// 脊的高度由两个分支共用多少篇来源定：有关系的高，没关系的只留一道矮的隘口。
const BRIDGE_PAIRS = [['context', 'build'], ['build', 'eval'], ['eval', 'models'], ['root0', 'root1']];
const BRIDGE_SIGMA = 5.5;   // 脊的半宽

// 一张卡站得多稳：每条知识点的来源数（最多记 3），每个案例记 2；标过时的那条几乎不算。
export function supportScore(card) {
  let s = 0;
  for (const p of card.points) s += Math.min(3, p.src.length) * (p.stale ? 0.2 : 1);
  if (!card.points.length) s += Math.min(3, card.itemCount);
  s += 2 * Math.min(3, card.caseCount);
  return s;
}
function quantile(values, q) { const a = [...values].sort((x, y) => x - y); return a.length ? a[Math.min(a.length - 1, Math.floor(q * a.length))] : 0; }
const isSingle = (card) => card.points.length > 0 && card.points.every((p) => p.src.length === 1);
const hasStale = (card) => card.points.some((p) => p.stale);

function segDist(px, pz, ax, az, bx, bz) {
  const vx = bx - ax, vz = bz - az, wx = px - ax, wz = pz - az;
  const L = vx * vx + vz * vz;
  const t = L > 0 ? clamp((wx * vx + wz * vz) / L, 0, 1) : 0;
  const dx = px - (ax + vx * t), dz = pz - (az + vz * t);
  return { d: Math.hypot(dx, dz), t };
}

export function buildWorld() {
  const noise = makeNoise(7, 32);
  const n2 = (x, z) => noise.noise2(x, z);
  const cards = [], branches = [], subs = [];
  const byId = {};          // 卡，按 id
  const branchById = {};    // 顶层分支，按 id
  const branchByKey = {};   // 顶层分支，按它在 CONTINENTS 里对应的那块大陆

  // 大陆：先按 id，再按顶层分支的名字，都没有就按次序取前四块
  for (const b of BRANCHES) {
    const idx = branches.length;
    const key = b.id in CONTINENTS ? b.id : (b.name in CONTINENT_BY_NAME ? CONTINENT_BY_NAME[b.name] : Object.keys(CONTINENTS)[idx % 4]);
    const k = CONTINENTS[key];
    const br = { id: b.id, key, name: b.name, en: b.en, c: k.c, r: k.r, h: k.h, rot: k.rot, el: k.el, ca: Math.cos(k.rot), sa: Math.sin(k.rot), subs: [] };
    branches.push(br); branchById[b.id] = br; branchByKey[key] = br;
  }

  // 山脊和卡
  // 一条山脉是顶层分支下面第一层的一支，卡沿山脊按子分支的次序排开。
  // 示例数据的山脉 id 在 RIDGES 里，用手摆的端点。正式库有一百多条子分支，同一第一层的合成一条，按纵深分层，最大的支在中段。
  // 峰高按库内支撑度的 95 分位收窄，口径不随库的大小变。
  const scale = Math.max(4, quantile(ALL_CARDS.map(supportScore), 0.95));
  const hash = (i, salt) => { const v = Math.sin(i * 12.9898 + salt * 78.233) * 43758.5453; return v - Math.floor(v); };
  const orderOf = new Map();   // 卡在库里的次序，world.cards 照它排
  const rangeOrder = new Map();
  for (const b of BRANCHES) for (const s0 of b.subs) for (const c0 of s0.cards) orderOf.set(c0.id, orderOf.size);
  for (const b of BRANCHES) {
    const k = branchById[b.id];
    const ranges = new Map();
    for (const s of b.subs) {
      const g = s.cards[0]?.path?.[1] || s.name.split(' › ')[0] || b.name;
      if (!ranges.has(g)) ranges.set(g, { id: s.id, name: g, subsIn: [], cards: [], placed: RIDGES[s.id] });
      const r = ranges.get(g); r.subsIn.push(s); r.cards.push(...s.cards);
    }
    const list = [...ranges.values()], m = list.length;
    for (const g of list) rangeOrder.set(g.id, rangeOrder.size);   // world.subs 照库里的次序排
    const maxLane = Math.floor(m / 2);
    const spacing = maxLane ? (0.72 * k.r) / maxLane : 0.72 * k.r;
    const ang = k.rot + (branches.indexOf(k) % 2 ? 0.5 : -0.5);
    const d = [Math.cos(ang), Math.sin(ang)], nv = [-Math.sin(ang), Math.cos(ang)];
    // 由中段往前后摆：0, −1, +1, −2, +2 …，卡最多的支在中段
    const order = list.map((_, i) => i).sort((p, q) => list[q].cards.length - list[p].cards.length || p - q);
    order.forEach((i, j) => {
      const g = list[i];
      let jj = 0;   // 左右错开的次序，一条山脉从头数
      let sx, sz, ex, ez, varR = 13.5;
      if (g.placed) { [sx, sz, ex, ez] = g.placed; }
      else {
        const lane = j % 2 ? -((j + 1) >> 1) : (j >> 1);
        const o = maxLane ? (lane / maxLane) * 0.72 * k.r : 0;
        // 两端沿纵深各错开一点，别像一把梳子
        const bend = (hash(i, 1) - 0.5) * 0.26 * k.r;
        const half = (x) => Math.sqrt(Math.max(0, k.r * k.r - x * x)) * 0.62;
        const o1 = clamp(o + bend, -0.8 * k.r, 0.8 * k.r), o2 = clamp(o - bend, -0.8 * k.r, 0.8 * k.r);
        sx = k.c[0] + nv[0] * o1 - d[0] * half(o1); sz = k.c[1] + nv[1] * o1 - d[1] * half(o1);
        ex = k.c[0] + nv[0] * o2 + d[0] * half(o2); ez = k.c[1] + nv[1] * o2 + d[1] * half(o2);
        // 山脊挤得越近越细，相邻两条之间留出垭口
        varR = Math.min(13.5, Math.pow(0.45 * spacing, 2));
      }
      const vx = ex - sx, vz = ez - sz, L = Math.hypot(vx, vz);
      const sub = {
        id: g.id, name: g.name, branch: b.id, branchName: b.name, a: [sx, sz], b: [ex, ez], dir: [vx / L, vz / L],
        ridgeH: 2.4 + 1.3 * Math.log2(1 + Math.min(g.cards.length, RIDGE_CAP)), varR, cards: [],
      };
      const K = g.subsIn.length;
      g.subsIn.forEach((s, si) => {
        const m = s.cards.length;
        s.cards.forEach((c, j) => {
          // 沿山脊排开，左右错开一点，高矮由证据定。一条山脉上有几支时，每支占一段。
          const t = (si + (j + 0.5) / m) / K;
          const jit = ((((jj++ * 7919) % 13) / 13) - 0.5) * 2 * (0.9 + L * 0.035);
          const support = supportScore(c), s01 = clamp(support / scale, 0, 1);
          const card = {
            ...c, support, support01: s01,
            x: sx + vx * t - (vz / L) * jit, z: sz + vz * t + (vx / L) * jit,
            dir: sub.dir, stale: hasStale(c), single: isSingle(c),
            height: 1.0 + 6.4 * Math.pow(s01, 0.9), radA: 3.0 + 1.56 * s01, radP: 2.52 + 1.33 * s01,
            branch: b.id, branchName: b.name, subName: s.name, subId: s.id,
          };
          sub.cards.push(card); byId[c.id] = card;
        });
      });
      subs.push(sub); branchById[b.id].subs.push(sub);
    });
  }
  for (const c of Object.values(byId)) cards.push(c);
  cards.sort((p, q) => orderOf.get(p.id) - orderOf.get(q.id));
  subs.sort((p, q) => rangeOrder.get(p.id) - rangeOrder.get(q.id));

  // 大陆之间的山脊：两个分支共用的来源越多，脊越高。fa、fb 是两块大陆的边在这条线上的位置
  const srcSets = {};
  for (const br of branches) srcSets[br.key] = new Set(cards.filter((c) => c.branch === br.id).flatMap((c) => c.points.flatMap((p) => p.src)));
  const bridges = BRIDGE_PAIRS.filter(([a, b]) => branchByKey[a] && branchByKey[b]).map(([a, b], i) => {
    const A = branchByKey[a], B = branchByKey[b];
    let shared = 0;
    for (const id of srcSets[a]) if (srcSets[b].has(id)) shared++;
    const L = Math.hypot(B.c[0] - A.c[0], B.c[1] - A.c[1]), reach = BRIDGE_SIGMA * 3.2 + 3;
    return {
      ax: A.c[0], az: A.c[1], bx: B.c[0], bz: B.c[1], L, shared, seed: 3.1 + i * 7.7,
      h: 1.4 + 0.32 * Math.min(shared, 7), fa: A.r / L, fb: B.r / L,
      box: [Math.min(A.c[0], B.c[0]) - reach, Math.max(A.c[0], B.c[0]) + reach, Math.min(A.c[1], B.c[1]) - reach, Math.max(A.c[1], B.c[1]) + reach],
    };
  });

  // 高度场
  const step = (2 * WORLD) / (N - 1);
  const field = new Float32Array(N * N);
  const REACH = 15;
  const bbox = (x, z, r) => [x - r, x + r, z - r, z + r];
  const subBoxes = subs.map((s) => [Math.min(s.a[0], s.b[0]) - 8, Math.max(s.a[0], s.b[0]) + 8, Math.min(s.a[1], s.b[1]) - 8, Math.max(s.a[1], s.b[1]) + 8]);
  const cardBoxes = cards.map((c) => bbox(c.x, c.z, REACH));

  function baseHeight(x, z) {
    let h = 0;
    for (let i = 0; i < branches.length; i++) {
      const b = branches[i];
      const dx = x - b.c[0], dz = z - b.c[1];
      const u = dx * b.ca - dz * b.sa, v = (dx * b.sa + dz * b.ca) * b.el;
      const d = Math.hypot(u, v) / b.r;
      const coast = 1 + 0.16 * n2(x * 0.055 + 11, z * 0.055 + 3) + 0.08 * n2(x * 0.13 + 5, z * 0.13 + 9);
      const t = clamp(1 - d / coast, 0, 1);
      h += b.h * t * t * (3 - 2 * t) * (0.78 + 0.22 * t);
    }
    let ridge = 0;
    for (let i = 0; i < subs.length; i++) {
      const bx = subBoxes[i];
      if (x < bx[0] || x > bx[1] || z < bx[2] || z > bx[3]) continue;
      const s = subs[i];
      const { d, t } = segDist(x, z, s.a[0], s.a[1], s.b[0], s.b[1]);
      const env = Math.pow(Math.sin(Math.PI * clamp(t, 0, 1)), 0.7);
      const v = s.ridgeH * Math.exp(-(d * d) / s.varR) * env;   // 同一处有几条山脊，只记最高的一条
      if (v > ridge) ridge = v;
    }
    h += ridge;
    for (let i = 0; i < bridges.length; i++) {
      const g = bridges[i];
      if (x < g.box[0] || x > g.box[1] || z < g.box[2] || z > g.box[3]) continue;
      const { d, t } = segDist(x, z, g.ax, g.az, g.bx, g.bz);
      // 脊线左右摆一点，像真的山脉那样弯；两端落进大陆里，只在中间这段露出来
      const dd = d - 2.8 * n2(t * 7.0 + g.seed, g.seed);
      const taper = smoothstep(0.05, g.fa + 0.12, t) * smoothstep(0.05, g.fb + 0.12, 1 - t);
      const crest = 0.8 + 0.45 * n2(t * 5.5 + g.seed * 2, g.seed + 9);
      h += g.h * taper * crest * Math.exp(-(dd * dd) / (2 * BRIDGE_SIGMA * BRIDGE_SIGMA));
    }
    let peak = 0, w;
    for (let i = 0; i < cards.length; i++) {
      const bx = cardBoxes[i];
      if (x < bx[0] || x > bx[1] || z < bx[2] || z > bx[3]) continue;
      const c = cards[i];
      const dx = x - c.x, dz = z - c.z;
      const u = dx * c.dir[0] + dz * c.dir[1], v = -dx * c.dir[1] + dz * c.dir[0];
      w = .77 * c.height * Math.exp(-(u * u) / (2 * c.radA * c.radA) - (v * v) / (2 * c.radP * c.radP));   // 同理，峰只记最高的一座
      peak += w * w * w * w;           // 四次方再开四次方：接在一起的峰连成一道脊，接缝处没有棱；叠得再多也高不过一座峰的 1.4 倍
    }
    h += Math.pow(peak, 0.25);
    const land = smoothstep(0.4, 2.5, h);
    h += n2(x * 0.035 + 3, z * 0.035 + 7) * 0.9 * (0.2 + 0.8 * land) + n2(x * 0.11 + 9, z * 0.11 + 1) * 0.22 * (0.3 + 0.7 * land);
    // 一道道细脊：噪声过零的地方抬起来，别的地方压下去。只在陆地上，平原不动
    const rg = 1 - Math.abs(n2(x * 0.16 + 3.3, z * 0.16 + 9.1));
    h += 0.6 * (rg * rg - 0.4) * land;
    // 不同尺度的褶皱打破光滑的锥形，山脚由起伏的缓丘衔接。
    const fold = 1.5 * n2(x * .081, z * .10) + .67 * n2(x * .23, z * .28)
      + .26 * n2(x * .61, z * .67) + .09 * n2(x * 1.26, z * 1.33);
    h += fold * (.38 + 1.04 * land);
    h += (1 - land) * (1.2 + .91 * Math.sin(x * .17 + z * .29) + .6 * n2(x*.16,z*.064));
    const e = Math.max(Math.abs(x), Math.abs(z));
    h *= smoothstep(WORLD, WORLD - 12, e);
    return h > 0 ? h : h * 0.15;
  }

  let maxH = 0;
  for (let j = 0; j < N; j++) {
    const z = -WORLD + j * step;
    for (let i = 0; i < N; i++) {
      const x = -WORLD + i * step;
      const h = baseHeight(x, z);
      field[j * N + i] = h;
      if (h > maxH) maxH = h;
    }
  }
  // 示例数据最高 16，机位按它定的。库再大也不越过 HEIGHT_CAP：整张场等比压下来，山的相对高低不变。
  if (maxH > HEIGHT_CAP) { const f = HEIGHT_CAP / maxH; for (let i = 0; i < field.length; i++) field[i] *= f; maxH = HEIGHT_CAP; }
  // 梯度：中央差分，字云的明暗用。
  const grad = new Float32Array(N * N * 2);
  for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
    const i0 = Math.max(0, i - 1), i1 = Math.min(N - 1, i + 1), j0 = Math.max(0, j - 1), j1 = Math.min(N - 1, j + 1);
    const o = (j * N + i) * 2;
    grad[o] = (field[j * N + i1] - field[j * N + i0]) / ((i1 - i0) * step);
    grad[o + 1] = (field[j1 * N + i] - field[j0 * N + i]) / ((j1 - j0) * step);
  }

  // 双线性取样，和 GPU 上的 texture() 一致。
  function heightAt(x, z) {
    const gx = clamp((x + WORLD) / step, 0, N - 1.001), gz = clamp((z + WORLD) / step, 0, N - 1.001);
    const i = Math.floor(gx), j = Math.floor(gz), fx = gx - i, fz = gz - j;
    const a = field[j * N + i], b = field[j * N + i1c(i)], c = field[j1c(j) * N + i], d = field[j1c(j) * N + i1c(i)];
    return (a + (b - a) * fx) * (1 - fz) + (c + (d - c) * fx) * fz;
  }
  const i1c = (i) => Math.min(N - 1, i + 1), j1c = (j) => Math.min(N - 1, j + 1);
  function normalAt(x, z) {
    const gx = clamp((x + WORLD) / step, 0, N - 1.001), gz = clamp((z + WORLD) / step, 0, N - 1.001);
    const i = Math.floor(gx), j = Math.floor(gz);
    const o = (j * N + i) * 2;
    const nx = -grad[o], nz = -grad[o + 1], L = Math.hypot(nx, 1, nz);
    return [nx / L, 1 / L, nz / L];
  }

  // 顶点离 (x, z) 最近的地表点：沿射线找第一次落到地面以下的位置。相机和鼠标都要用。
  function rayHit(ox, oy, oz, dx, dy, dz, maxT = 400, surface = heightAt) {
    let prev = 0;
    for (let s = 2; s < maxT; s *= 1.07) {
      const x = ox + dx * s, y = oy + dy * s, z = oz + dz * s;
      if (Math.abs(x) > WORLD || Math.abs(z) > WORLD) { prev = s; continue; }
      if (y <= surface(x, z)) {
        // 在 prev 和 s 之间对分
        let a = prev, b = s;
        for (let k = 0; k < 8; k++) {
          const m = (a + b) / 2, mx = ox + dx * m, my = oy + dy * m, mz = oz + dz * m;
          if (my <= surface(mx, mz)) b = m; else a = m;
        }
        return [ox + dx * b, oy + dy * b, oz + dz * b];
      }
      prev = s;
    }
    return null;
  }

  return { WORLD, N, step, cards, branches, subs, bridges, field, grad, maxH, noise, heightAt, normalAt, rayHit, byId, branchById };
}
