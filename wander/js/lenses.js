// lenses.js — 镜头：一个条件，把符合条件的卡亮成钴蓝的点，名字先给它们，随风落到它们上。
// 条件只用当前页面已经读到的卡（hub-data.js：来源数、案例数、过时数、这个月的作者），不调接口。
// 没有镜头时地图和原来一样：今天新长的卡是唯一的钴蓝。
import * as THREE from 'three';
import { AUTHORS } from './hub-data.js';

export const LENSES = [
  { id: 'unseen', label: '没看过',           hint: '还没打开过的卡',                       test: c => !c.opened },
  { id: 'new',    label: '今天新长',         hint: '最新一期简报里新长的卡',               test: c => c.new },
  { id: 'one',    label: '只有一篇来源撑着', hint: '只靠一篇来源的卡，经不起复现',         test: c => c.itemCount === 1 },
  { id: 'cases',  label: '被案例用到',       hint: '实践案例用到的卡，用得越多站得越稳',   test: c => c.caseCount > 0, rank: c => c.caseCount },
  { id: 'stale',  label: '依据过时',         hint: '有知识点被新的一手文章标成过时',       test: c => c.staleCount > 0 || c.stale === true, rank: c => c.staleCount || 1 },
  { id: 'author', label: '按作者看',         hint: '这个月哪位官方作者的文章撑起了哪些卡；再选一位作者', pick: 'author' },
];

const NONE = { id: '', author: '', authorName: '', cards: [], ids: null, label: '' };

export function createLenses({ cards, onChange = () => {} }) {
  // 这个月每个官方作者撑起了哪些卡（/api/kb/tree 给每张卡的 publishers）
  const byAuthor = new Map();
  const nameOf = key => (AUTHORS.find(a => a.key === key) || {}).name || key;
  for (const c of cards) {
    for (const [key] of Object.entries(c.publishers || {})) {
      if (!byAuthor.has(key)) byAuthor.set(key, { key, name: nameOf(key), cards: [] });
      byAuthor.get(key).cards.push(c);
    }
  }
  const authors = [...byAuthor.values()].sort((a, b) => b.cards.length - a.cards.length);
  const def = id => LENSES.find(l => l.id === id);
  let cur = NONE;

  function compute(id, author) {
    const d = def(id);
    if (!d) return NONE;
    const list = d.pick ? (byAuthor.get(author) || { cards: [] }).cards : cards.filter(c => d.test(c));
    const rank = c => (d.rank ? d.rank(c) : 1);
    return { id, author: d.pick ? author : '', authorName: d.pick ? nameOf(author) : '', cards: list, ids: new Set(list.map(c => c.id)), label: d.label, rank };
  }
  function apply(next) { cur = next; onChange(cur); }
  return {
    LENSES, authors,
    counts() {
      const n = Object.fromEntries(LENSES.map(l => [l.id, l.pick ? authors.length : compute(l.id).cards.length]));
      return n;
    },
    state: () => cur,
    current: () => cur.id,
    set(id, author = '') { if (!def(id)) return; apply(compute(id, id === 'author' ? author || (authors[0] || {}).key || '' : '')); },
    toggle(id) { if (cur.id === id) apply(NONE); else this.set(id); },
    clear() { if (cur.id) apply(NONE); },
  };
}

// 左栏的一列镜头：名字和数量；「官方作者这个月」选中后再列作者。再点一次选中的就关掉。
export function mountLenses(lens, host, legend) {
  const home = legend ? legend.innerHTML : '';
  const totals = legend ? [...legend.querySelectorAll('b, span[id]')].map(el => el.textContent) : [];
  function paint() {
    const st = lens.state(), n = lens.counts();
    if (st.id === 'author') {
      // 选了作者：镜头收起，整栏列作者；「← 镜头」退回来
      host.innerHTML = '<span class="lenses-k">镜头 · 按作者看 · 这个月</span>' +
        '<button type="button" class="lp back" data-lens-back="1" title="回到镜头">← 按作者看</button>' +
        '<div class="authors" role="group" aria-label="选一位作者">' +
        lens.authors.map(a => `<button type="button" class="lp" data-author="${a.key}" aria-pressed="${st.author === a.key}">${a.name}<i>${a.cards.length}</i></button>`).join('') + '</div>';
    } else {
      host.innerHTML = '<span class="lenses-k">镜头</span>' + lens.LENSES.map(l =>
        `<button type="button" class="lp" data-lens="${l.id}" aria-pressed="${st.id === l.id}" title="${l.hint}（Esc 关掉）">${l.label}<i>${n[l.id] || 0}${l.pick ? ' 位' : ''}</i></button>`).join('');
    }
    if (!legend) return;
    if (st.id) {
      legend.innerHTML = `<span class="lens-on"><i></i>镜头 · ${st.id === 'author' ? `${st.label} · ${st.authorName}` : st.label}<b>${st.cards.length}</b> 张${st.cards.length ? '' : '，现在没有'}</span>`;
    } else if (legend.querySelector('.lens-on')) {
      legend.innerHTML = home;
      [...legend.querySelectorAll('b, span[id]')].forEach((el, i) => { if (totals[i] != null) el.textContent = totals[i]; });
    }
  }
  host.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.lens) lens.toggle(b.dataset.lens);
    else if (b.dataset.author) lens.set('author', b.dataset.author);
    else if (b.dataset.lensBack) lens.clear();
  });
  paint();
  return { paint };
}

// 山上的点：符合条件的卡各一个钴蓝圆点，跟着山面呼吸起伏。每次换镜头整个重画，不动地形本身。
export function createLensDots(scene, world, dyn) {
  const max = 2000;
  const geometry = new THREE.BufferGeometry();
  const positions = new Float32Array(max * 3);
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setDrawRange(0, 0);
  const size = 64, canvas = document.createElement('canvas');
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.beginPath(); ctx.arc(size / 2, size / 2, size * 0.36, 0, Math.PI * 2); ctx.fill();
  // 外面一圈细环：和底栏图例的钴蓝点同一个样子
  ctx.lineWidth = size * 0.045; ctx.strokeStyle = 'rgba(255,255,255,1)';
  ctx.beginPath(); ctx.arc(size / 2, size / 2, size * 0.47, 0, Math.PI * 2); ctx.stroke();
  const material = new THREE.PointsMaterial({
    size: 0.86, map: new THREE.CanvasTexture(canvas), transparent: true, alphaTest: 0.3, depthWrite: false,
    sizeAttenuation: true, toneMapped: false,
  });
  const points = new THREE.Points(geometry, material);
  points.frustumCulled = false;
  points.visible = false;
  points.renderOrder = 3;
  scene.add(points);
  const accent = () => {
    const v = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
    // 颜色按 CSS 的原值进出画布（渲染器写的是 LinearSRGB），和地形高亮的处理是同一条路
    material.color.setStyle(v || '#1f3bff', THREE.LinearSRGBColorSpace);
  };
  accent();
  document.addEventListener('wander:theme', accent);
  let cards = [];
  const base = new Map();
  const ground = c => { let h = base.get(c.id); if (h == null) { h = world.heightAt(c.x, c.z); base.set(c.id, h); } return h; };
  const out = {
    points,
    set(list) {
      cards = list || [];
      geometry.setDrawRange(0, cards.length);
      points.visible = cards.length > 0;
      out.tick();
    },
    tick() {
      for (let i = 0; i < cards.length; i++) {
        const c = cards[i];
        const p = dyn.place(c.x, c.z, ground(c));
        positions[i * 3] = p[0]; positions[i * 3 + 1] = p[1] + 0.22; positions[i * 3 + 2] = p[2];
      }
      geometry.attributes.position.needsUpdate = true;
    },
  };
  return out;
}
