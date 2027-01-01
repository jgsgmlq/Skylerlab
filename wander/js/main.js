// main.js — 入口：渲染器、场景、每一帧；鼠标的物理（划过、涟漪、引力）；入场；主题；可见性；测试接口。

import * as THREE from 'three';
import { buildWorld, WORLD } from './world.js';
import { SpringField, makeDynamic } from './field.js';
import { createTerrain, THEMES } from './terrain.js';
import { createTrail } from './trail.js';
import { WanderCamera } from './camera.js';
import { createLabels } from './labels.js';
import { createUI, homePose } from './ui.js';
import { createLenses, mountLenses, createLensDots } from './lenses.js';
import { clamp } from './noise.js';

const t0 = performance.now();
const reduce = window.WANDER_HUB.REDUCE || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const canvas = document.getElementById('gl');
const renderer = new THREE.WebGLRenderer({ canvas, context: canvas.getContext('webgl2') });
renderer.outputColorSpace = THREE.LinearSRGBColorSpace;   // 颜色按 CSS 的原值进出，画面底色和页面底色一致
renderer.setClearColor(0x111113, 1);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(42, 16 / 9, 0.5, 700);

const world = buildWorld();
const field = new SpringField(96, WORLD);
const dyn = makeDynamic(world, field);
const terrain = createTerrain(renderer, scene, world, field, dyn);
const trail = createTrail(scene, world, terrain.U);
const stage = document.getElementById('stage');
const cam = new WanderCamera(camera, stage, world);

let W = 1, H = 1, dpr = 1, viewShift = 0, wantedShift = 0;
let quality = 1, redraw = true;
const stageIsMoving = () => cam.dragging || cam.tween || cam.fly || Math.abs(cam.cur.yaw-cam.want.yaw) > .0001
  || Math.abs(cam.cur.pitch-cam.want.pitch) > .0001 || Math.abs(cam.cur.dist-cam.want.dist) > .001
  || cam.cur.target.distanceToSquared(cam.want.target) > .000001;
const app = { world, cam, trail, dyn, terrain, reduce, paused: false, setViewShift };
// 镜头（lenses.js）：左栏一列条件，选中的卡在山上是钴蓝的点；labels 让它们先出名字
const lensDots = createLensDots(scene, world, dyn);
let lensPills = null;
const lens = createLenses({ cards: world.cards, onChange: state => {
  if (lensPills) lensPills.paint();
  lensDots.set(state.cards);
  redraw = true;
} });
app.lens = lens;
const labels = createLabels(document.getElementById('labels'), world, { pick: c => ui.go(c), read: c => ui.read(c) });
const ui = createUI(app);
lensPills = mountLenses(lens, document.getElementById('lenses'), document.getElementById('legend'));

// ── 尺寸 ────────────────────────────────────────────────────────────────
function applyOffset() { if (viewShift !== 0) camera.setViewOffset(W, H, -viewShift * W, 0, W, H); else camera.clearViewOffset(); }
function setViewShift(f) { wantedShift = f; }
function updateOffset(dt) {
  if (viewShift === wantedShift) return;
  viewShift += (wantedShift - viewShift) * (reduce ? 1 : 1 - Math.exp(-dt*6));
  if (Math.abs(viewShift-wantedShift) < .0001) viewShift = wantedShift;
  applyOffset();
}
function sizeRenderer() {
  const base = Math.min(window.devicePixelRatio || 1, 1.8, Math.sqrt(3600000 / (W * H)));
  // 普通屏过度降采样会严重模糊细线。同时保留大屏的总像素上限。
  dpr = Math.min(base, Math.max(.75, base * quality));
  redraw = true;
  renderer.setPixelRatio(dpr); renderer.setSize(W, H, false);
  terrain.sizes(W,H,dpr);
}
function resize() {
  W = window.innerWidth; H = window.innerHeight;
  sizeRenderer();
  camera.aspect = W / H; applyOffset(); camera.updateProjectionMatrix();
  ui.reframe();
  terrain.U.uFooter.value = document.getElementById("bar").offsetHeight;
}
window.addEventListener('resize', resize);
// ── 主题 ────────────────────────────────────────────────────────────────
// 界面的颜色由 ui.setTheme 换，它同时发一个 wander:theme 事件；画布擦成的底色和线、高亮的墨色
// 在这里跟着换。底栏的按钮、键盘 T、界面以外（测试接口）都走同一条路，不会再出现界面换了、画布没换。
const bgNow = new THREE.Color(THEMES.dark.bg).convertLinearToSRGB();
let themeTween = null, themeFirst = true;
function applyTheme(name) { ui.setTheme(name); }
document.addEventListener('wander:theme', (e) => {
  const first = themeFirst; themeFirst = false;
  themeTween = { t: 0, dur: first || reduce ? 0 : 0.6, from: bgNow.clone(), to: new THREE.Color(THEMES[e.detail].bg).convertLinearToSRGB(), name: e.detail };   // 初次加载不淡，和界面一起出现
});
// 切换的 0.6 秒里每帧推一步，和 html、body 的过渡一样长
function stepTheme(dt) {
  const w = themeTween;
  if (!w) return;
  w.t = w.dur > 0 ? Math.min(1, w.t + dt / w.dur) : 1;
  bgNow.copy(w.from).lerp(w.to, w.t);
  renderer.setClearColor(bgNow, 1);
  terrain.setTheme(w.name, w.t);
  if (w.t >= 1) themeTween = null;
}
applyTheme(document.documentElement.dataset.theme);
// ── 鼠标的物理 ───────────────────────────────────────────────────────────
const rayc = new THREE.Raycaster();
const ndc = new THREE.Vector2();
const movingSurface = (x,z) => dyn.height(x,z,world.heightAt(x,z));
function groundAt(cx, cy) {
  ndc.set((cx / W) * 2 - 1, -(cy / H) * 2 + 1);
  rayc.setFromCamera(ndc, camera);
  const o = rayc.ray.origin, d = rayc.ray.direction;
  return world.rayHit(o.x, o.y, o.z, d.x, d.y, d.z, 400, movingSurface);
}
const ptr = { x: -1, y: -1, inside: false, downT: 0, moved: 0, sample: null, changed: false, v: [0, 0], downV: [0, 0] };
let hoverId = null;
// 输入监听在舞台上，不在画布上：落在标签上的拖动和滚轮也要生效。面板上的不碰地面。
const inPanel = e => !!e.target.closest(cam.ignores);
function clearStroke() {
  ptr.sample = null;
  ptr.changed = false;
  ptr.v.fill(0);
  terrain.setWind(0);
}
stage.addEventListener('pointermove', e => {
  if (inPanel(e)) { ptr.inside = false; clearStroke(); return; }
  ptr.pin = e.target.closest('.pin')?.dataset.id;
  ptr.x = e.clientX; ptr.y = e.clientY; ptr.inside = true;
  ptr.moved += Math.hypot(e.movementX || 0, e.movementY || 0);
  if (e.buttons || e.pointerType === 'touch' || reduce || app.paused || ui.covered()) return;
  // 保存首尾两次采样，避免同一帧内的快速划动丢失起点。
  ptr.sample ??= {x:ptr.x,y:ptr.y,t:dyn.state.time};
  ptr.changed = true;
});
stage.addEventListener('pointerout', e => { if (e.target.closest('.pin') && !e.relatedTarget?.closest?.('.pin')) ptr.pin = null; });
stage.addEventListener('pointerleave', () => { ptr.inside = false; clearStroke(); });
stage.addEventListener('wheel', clearStroke, { passive: true });
window.addEventListener('blur', clearStroke);
stage.addEventListener('pointerdown', () => {
  ptr.downV = ptr.v.slice();
  clearStroke();
  ptr.downT = performance.now();
  ptr.moved = 0;
});
stage.addEventListener('pointerup', (e) => {
  // 在空地上点一下：一圈沿地面传开的涟漪；划得快时那圈被拉成长形。点在标签上不算。
  if (cam.suppressClick || reduce || app.paused || e.button !== 0 || ptr.moved > 6 || performance.now() - ptr.downT > 700 || inPanel(e) || e.target.closest('.pin')) return;
  const hit = groundAt(e.clientX, e.clientY); if (!hit) return;
  const sp = Math.hypot(...ptr.downV);
  const s = clamp(sp, 0, 1);
  const dx = sp > .02 ? ptr.downV[0] / sp : 1, dz = sp > .02 ? ptr.downV[1] / sp : 0;
  dyn.ripple(hit[0], hit[2], 0.85 + s * 0.7, dx, dz, 1 + s * 1.6, 9 + s * 5);
});
canvas.addEventListener('contextmenu', (e) => e.preventDefault());
stage.addEventListener('contextmenu', (e) => { if (!inPanel(e)) e.preventDefault(); });

function input(dt) {
  const canHover = ptr.inside && !cam.dragging && !cam.fly && !cam.tween && !app.paused && !ui.S.drift;
  const here = canHover && labels.rects.find(r => Math.hypot(r.dotX - ptr.x,r.dotY - ptr.y) < 18 ||
    (r.id === ptr.pin && Math.hypot(r.x - ptr.x,r.y - ptr.y) < 130));
  hoverId = here ? here.id : null;
  const g = dyn.state.grav;
  if (!app.paused) g.s += ((here && !reduce ? 1 : 0) - g.s) * (1 - Math.exp(-dt * 6));
  if (here) {
    if (g.s < .01) { g.x = here.card.x; g.z = here.card.z; }
    g.x += (here.card.x - g.x) * (1 - Math.exp(-dt * 10));
    g.z += (here.card.z - g.z) * (1 - Math.exp(-dt * 10));
  }
  if (!canHover || reduce || ui.covered() || stageIsMoving()) {
    if (ptr.sample) clearStroke();
    return;
  }
  const t = dyn.state.time, last = ptr.sample;
  if (!last) return;
  if (!ptr.changed) {
    if (t-last.t > .12) clearStroke();
    return;
  }
  ptr.changed = false;
  const sx = ptr.x-last.x, sy = ptr.y-last.y, elapsed = Math.max(.006,t-last.t);
  last.x = ptr.x; last.y = ptr.y; last.t = t;
  const pixels = Math.hypot(sx,sy);
  if (pixels < .5) return;
  const hit = groundAt(ptr.x,ptr.y);
  if (!hit) return;
  // 在镜头的水平基底上还原方向，避免鼠标越过近景山脊时，深度突变反转风向。
  const c = Math.cos(cam.cur.yaw), s = Math.sin(cam.cur.yaw);
  const velocity = Math.min(1.4,pixels / (elapsed * Math.max(H,450)));
  const k = 1-Math.exp(-elapsed*32);
  ptr.v[0] += ((sx*c+sy*s)/pixels*velocity - ptr.v[0])*k;
  ptr.v[1] += ((sy*c-sx*s)/pixels*velocity - ptr.v[1])*k;
  const speed = Math.hypot(...ptr.v);
  if (speed < .028) return;
  const power = Math.min(1,.16 + speed*.98);
  dyn.wind.sweep(t,hit[0],hit[2],ptr.v[0]/speed,ptr.v[1]/speed,power);
  field.push(hit[0],hit[2],-power*Math.min(dt,.04)*9,4.2);
  terrain.setWind(power);
}

// 文字页按「看地貌」过来：先落到那张卡上（整条路线第 2 批再接）。开门那一帧地形还在生长，所以落到第一帧画完再飞
const hubState = window.WANDER_HUB && window.WANDER_HUB.S;
let focusOnReady = hubState && hubState.wanderFocus && hubState.wanderFocus.id;
if (focusOnReady && hubState) hubState.wanderFocus = null;
if (hubState && hubState.routeKeep && window.WANDER_HUB.route) ui.adoptRoute(window.WANDER_HUB.route.stops());   // 接着走同一条路线
function focusFromHub(id) {
  const c = id && world.byId[id]; if (!c) return;
  if (ui.S.active && ui.S.active.id === id && ui.S.state === 'explore') return;   // 已经在这张卡上：不从来路上再记一遍
  ui.go(c, '');   // 不写来路：这一站在文字页上已经记过为什么来了
}
window.addEventListener('message', (e) => { if (e.source === window.parent && e.data && e.data.type === 'hub:focus') focusFromHub(e.data.id); });

// 开场就可交互。短距离推镜可以被第一下手势打断。
function finishIntro() {
  dyn.state.grow = 1;
  dyn.state.breath = reduce ? 0 : 1;
  if (ui.S.state === 'intro') ui.setState('landscape');
}
finishIntro();
const home = homePose();
Object.assign(cam.cur, home);
cam.cur.dist += reduce ? 0 : 2.4;
cam.adoptCurrent();
cam.apply();
if (!reduce) cam.moveTo(homePose(), 1.25);

// ── 每帧 ────────────────────────────────────────────────────────────────
let last = performance.now(), raf = 0, running = false, ready = false, frames = 0, fps = 0, fpsT = last;
function step(dt) {
  if (!app.paused && !reduce) {
    dyn.state.time += dt;
    field.update(dt);
  }
  cam.update(dt);
  // 不移动相机。近看时按距离收住起伏，让贴近山头的文字仍易读、易点。
  if (!app.paused && !reduce) dyn.state.breath = Math.min(1,cam.cur.dist/60) ** 1.5;
  updateOffset(dt);
  input(dt);
  terrain.U.uCamUpY.value = cam.camUpY;
  terrain.update(reduce ? 10 : dt);
  stepTheme(dt);
  ui.tick();
}
function draw() {
  // 同一帧用同一张风场图，暂停与单步预览也使用同样的取样顺序。
  if (!app.paused && !reduce) dyn.wind.update(dyn.state.time,dyn.state.breath);
  terrain.sync();
  const lv = lens.state();
  lensDots.tick();
  labels.update({
    camera, W, H, state: ui.S.state, active: ui.S.state === 'explore' ? ui.S.active?.id : null,
    next: ui.S.next.map(n => n.card.id), hoverId, dyn, avoid: avoidRects(),
    maxPins: pinLimit(), trailSet: ui.trailSet(), lens: lv.id ? lv.ids : null, lensRank: lv.id ? lv.rank : null,
  });
  renderer.render(scene,camera);
}

// Retina 上给像素总量设上限。持续掉帧才分档降采样，避免单次编译影响长期画质。
let lowWindows = 0, highWindows = 0;
function measure(now) {
  frames++;
  if (now - fpsT < 1250) return;
  fps = Math.round(frames*1000/(now-fpsT));
  const continuous = frames > 1 || now - fpsT < 5000;
  frames = 0; fpsT = now;
  if (!continuous || app.paused || reduce) return;
  lowWindows = fps < 32 ? lowWindows+1 : 0;
  highWindows = fps > 55 ? highWindows+1 : 0;
  const old = quality;
  if (lowWindows >= 2) quality = quality > .8 ? .8 : .6;
  if (highWindows >= 5) quality = quality < .8 ? .8 : 1;
  if (quality !== old) {
    lowWindows = highWindows = 0;
    terrain.setDetail(quality*quality);
    sizeRenderer();
  }
}
function frame(now) {
  if (!running) return;
  raf = requestAnimationFrame(frame);
  const elapsed = Math.max(.001,(now-last)/1000);
  last=now;
  const still = (app.paused || reduce) && !stageIsMoving() && !terrain.animating &&
    !themeTween && viewShift===wantedShift;
  // 索引遮盖全屏、暂停和减少动态效果时无需持续重绘。
  if (!redraw && (ui.covered() || still)) {
    ui.tick();
    fpsT=now; frames=0; return;
  }
  const dt = Math.min(.25,elapsed);
  redraw = false;
  step(dt);
  measure(now);
  draw();
  if (!ready) {
    ready = true; document.body.dataset.ready = '1';
    if (focusOnReady) { const id = focusOnReady; focusOnReady = null; focusFromHub(id); }
  }
}
function start() { if (running) return; running = true; redraw = true; fpsT = last = performance.now(); frames = 0; raf = requestAnimationFrame(frame); }
function stop() { running = false; cancelAnimationFrame(raf); }
document.addEventListener('visibilitychange', () => { if (document.hidden) stop(); else start(); });

// ── 测试接口（截图脚本用） ──────────────────────────────────────────────
window.__wander = {
  get ready() { return ready; },
  stats: () => ({ cards: world.cards.length, surface: terrain.surface.geometry.attributes.position.count, particles: terrain.motes.geometry.attributes.position.count, glyphs: terrain.glyphs.geometry.attributes.position.count, calls: renderer.info.render.calls, tris: renderer.info.render.triangles, fps, buildMs: Math.round(tBuild) }),
  state: () => ({ state: ui.S.state, active: ui.S.active && ui.S.active.id, trail: ui.S.trailIds.slice(), next: ui.S.next.map((n) => n.card.id), mode: terrain.mode, theme: document.documentElement.dataset.theme, time: +dyn.state.time.toFixed(2), dist: +cam.cur.dist.toFixed(1), yaw: cam.cur.yaw, pitch: +cam.cur.pitch.toFixed(2), target: [+cam.cur.target.x.toFixed(1), +cam.cur.target.z.toFixed(1)], wantDist: +cam.want.dist.toFixed(1), paused: ui.S.paused, drift: ui.S.drift, fps, pins: labels.rects.length }),
  teleport: (x, z, yaw, pitch, dist, y = world.heightAt(x, z) + 1.2) => { const t = new THREE.Vector3(x, y, z); cam.moveTo({ target: t, yaw, pitch, dist }, 0.01); },
  rayHit: (...args) => world.rayHit(...args),
  labelsView: () => ({ camera, W, H, state: ui.S.state, active: ui.S.active && (ui.S.state === 'explore' || ui.S.state === 'drift') ? ui.S.active.id : null, next: ui.S.next.map((q) => q.card.id), hoverId, dyn, avoid: avoidRects(), maxPins: pinLimit(), trailSet: ui.trailSet() }),
  hideUI: (on) => { document.body.classList.toggle('noui', !!on); },
  stepFrames: (n) => {
    for (let i = 0; i < n; i++) step(1 / 60);
    draw();
    return true;
  },
  runFrames: (on) => { if (on) start(); else stop(); },
  freeze: (on) => { app.paused = !!on; },
  go: (x) => { const c = typeof x === 'number' ? world.cards[x] : world.byId[x]; ui.go(c, '起点'); return c.id; },
  read: (x) => { const c = typeof x === 'number' ? world.cards[x] : world.byId[x]; ui.read(c); return c.id; },
  whyHere: () => ui.whyHere(),
  next: (i) => { const n = ui.S.next[i]; if (n) ui.go(n.card, n.reasons.map((r) => r.label).join(' · ')); return n && n.card.id; },
  home: () => ui.home(false),
  setMode: (m) => ui.setMode(m), setTheme: (n) => applyTheme(n),
  gust: () => { ui.gust(); return true; },
  lens: (id, author) => { if (!id) lens.clear(); else lens.set(id, author); return lens.current(); },
  lensState: () => { const s = lens.state(); return { id: s.id, author: s.author, n: s.cards.length, ids: s.cards.slice(0, 8).map(c => c.id), counts: lens.counts(), authors: lens.authors.slice(0, 5).map(a => a.key + ':' + a.cards.length) }; },
  drift: (on) => { if (on) ui.startDrift(); else ui.stopDrift(true); return ui.S.drift; },
  pause: (p) => ui.setPaused(!!p),
  index: (on) => ui.toggleIndex(!!on),
  skipIntro: () => finishIntro(),
  shake: (x, z, amount) => field.push(x, z, amount, 6),
  ripple: (x, z, s) => dyn.ripple(x, z, s || 1, 1, 0, 1.2, 9),
};
const tBuild = performance.now() - t0;
resize();
start();
document.fonts.ready.then(() => resize());
canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); stop(); ui.toast('图形渲染中断，正在等待恢复。'); });
canvas.addEventListener('webglcontextrestored', () => { if (!document.hidden) start(); });

function pinLimit() {
  return Math.min(W < 600 ? 3 : W < 900 ? 4 : 6, Math.round(clamp(460/cam.cur.dist, 4, 10)));
}

function avoidRects() {
  const selectors = [];
  selectors.push('#nav .right');
  if (ui.S.state === 'landscape') selectors.push('#map-tools', document.body.classList.contains('navigating') ? '#brand' : '#title', '#lenses');   // 名字不压镜头这一列
  if (ui.S.state === 'explore') selectors.push('#next','#journey');
  selectors.push('#bar');
  return selectors.map(selector => document.querySelector(selector)).filter(Boolean).map(el => {
    const r = el.getBoundingClientRect();
    return {x1:r.left-10,x2:r.right+16,y1:r.top-12,y2:r.bottom+12};
  });
}
