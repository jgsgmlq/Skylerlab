// terrain.js — 把高度场画出来：带有等高线和网格纹理的地表、字云、风织物。
// 三种材质共用一段位移，切换时用 mode（0 等高线、1 网格、2 字云）在中间态连续变形。

import * as THREE from 'three';
import { createStreamlines } from "./streamlines.js";
import { COMMON, MOTES_VERT, MOTES_FRAG, SURFACE_VERT, SURFACE_FRAG, LINE_VERT, LINE_FRAG, GLYPH_VERT, GLYPH_FRAG, RIBBON_VERT, RIBBON_FRAG } from './glsl.js';
import { mulberry32, clamp } from './noise.js';

export const THEMES = {
  dark:  { bg: '#111114', ink: '#ececec', accent: '#8fa2ff' },
  light: { bg: '#f3f1ec', ink: '#111214', accent: '#1f3bff' },
};
export const hex3 = (hex) => {
  const c = new THREE.Color(hex).convertLinearToSRGB();
  return new THREE.Vector3(c.r, c.g, c.b);
};

export function createShared(renderer, world, field, dyn) {
  const {wind} = dyn;
  const windTex = new THREE.DataTexture(wind.data, wind.size, wind.size, THREE.RGBAFormat, THREE.HalfFloatType);
  windTex.minFilter = windTex.magFilter = THREE.LinearFilter;
  windTex.needsUpdate = true;
  let windVersion = wind.version;
  const springTex = new THREE.DataTexture(field.off, field.size, field.size, THREE.RedFormat, THREE.FloatType);
  springTex.minFilter = springTex.magFilter = THREE.NearestFilter;
  springTex.needsUpdate = true;
  const noise3 = new THREE.Data3DTexture(Uint8Array.from(world.noise.data, x=>Math.round(255*x)), 32, 32, 32);
  noise3.format = THREE.RedFormat; noise3.type = THREE.UnsignedByteType;
  noise3.minFilter = noise3.magFilter = THREE.LinearFilter; noise3.unpackAlignment = 1;
  noise3.wrapS = noise3.wrapT = noise3.wrapR = THREE.RepeatWrapping;
  noise3.needsUpdate = true;
  const R = () => Array.from({ length: 6 }, () => new THREE.Vector4(0, 0, -9, 0));
  const U = {
    uWindMap: { value: windTex },
    uFooter: { value: 0 }, uDay: { value: 0 }, uDpr: { value: 1 }, uModes: { value: new THREE.Vector3(0, 1, 0) },
    uTime: { value: 0 }, uBreath: { value: 1 }, uGrow: { value: 0 }, uWorld: { value: world.WORLD },
    uSpringOn: { value: false }, uNoise: { value: noise3 }, uSpring: { value: springTex }, uSpringN: { value: new THREE.Vector2(field.size, field.size) },
    uGrav: { value: new THREE.Vector4(0, 0, 0, 5) }, uRipple: { value: R() }, uRipple2: { value: R() },
    uFade: { value: new THREE.Vector2(70, 200) },
    uInk: { value: hex3(THEMES.dark.ink) }, uAccent: { value: hex3(THEMES.dark.accent) },
    uGlobalAlpha: { value: 1 }, uCamUpY: { value: 1 }, uGain: { value: 1 },
    uPeelC: { value: new THREE.Vector2(0, 0) }, uPeelR: { value: 16 }, uPixel: { value: 900 }, uRes: { value: new THREE.Vector2(1600, 900) },
    uFocus: { value: new THREE.Vector3(0, 0, 0) },   // x, z, 半径：字云在这一张卡周围让开
    uAtlas: { value: null },
  };
  // 每帧把 JS 里的动态量同步到 uniform
  function sync() {
    if (wind.version !== windVersion) {
      windTex.needsUpdate = true;
      windVersion = wind.version;
    }
    U.uTime.value = dyn.state.time; U.uBreath.value = dyn.state.breath; U.uGrow.value = dyn.state.grow;
    const g = dyn.state.grav; U.uGrav.value.set(g.x, g.z, g.s, g.r);
    dyn.ripples.forEach((r, i) => {
      U.uRipple.value[i].set(r.x, r.z, r.t, r.s);
      U.uRipple2.value[i].set(r.dx, r.dz, r.stretch, r.speed);
    });
    U.uSpringOn.value = field.energy > .015;
    if (field.dirty) { springTex.needsUpdate = true; field.dirty = false; }
  }
  return { U, sync, springTex };
}

// 一条线的材质。extra 里可以覆盖颜色（uInk）和浓度。
export function makeLineMaterial(U, extra = {}) {
  const uniforms = {};
  for (const k of ['uTime', 'uBreath', 'uGrow', 'uWorld', 'uNoise', 'uSpring', 'uSpringOn', 'uSpringN', 'uGrav', 'uRipple', 'uRipple2', 'uFade', 'uInk', 'uGlobalAlpha', 'uCamUpY', 'uRes', 'uGain', 'uPeelC', 'uPeelR']) uniforms[k] = U[k];
  Object.assign(uniforms, {
    uWindMap: U.uWindMap, uOpacity: { value: 1 }, uPeel: { value: 0 }, uLift: { value: 0.1 }, uDash: { value: 0 }, uNear: { value: 0 },
    uShift: { value: new THREE.Vector2() },
  }, extra);
  return new THREE.ShaderMaterial({
    uniforms, vertexShader: COMMON + LINE_VERT, fragmentShader: LINE_FRAG,
    transparent: true, depthWrite: false, depthTest: true, blending: THREE.NormalBlending,
  });
}

const LIGHT = (() => { const v = [-0.55, 0.75, 0.36], L = Math.hypot(...v); return v.map((x) => x / L); })();

function litAt(world, x, z) {
  const n = world.normalAt(x, z);
  return clamp(0.5 + 0.5 * (n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]), 0, 1);
}

// 在 CPU 预存高度和法线，避免每个片元反复查表。
function buildSurface(world, N = 288) {
  const geo = new THREE.PlaneGeometry(2*world.WORLD, 2*world.WORLD, N, N).rotateX(-Math.PI/2);
  const pos = geo.attributes.position, base = new Float32Array(pos.count);
  const normals = new Float32Array(pos.count * 3);
  // 新卡附近只有部分排线着钴蓝，在网格顶点上预存影响范围。
  const fresh = new Float32Array(pos.count);
  const spots = world.cards.filter(c => c.new);
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), z = pos.getZ(i);
    base[i] = world.heightAt(x, z);
    normals.set(world.normalAt(x, z), 3*i);
    let min = 100;
    for (const c of spots) min = Math.min(min, (x-c.x)**2 + (z-c.z)**2);
    fresh[i] = Math.exp(-min/24);
  }
  geo.setAttribute('aBase', new THREE.BufferAttribute(base,1));
  geo.setAttribute('aNormal', new THREE.BufferAttribute(normals,3));
  geo.setAttribute('aNew',new THREE.BufferAttribute(fresh,1));
  return geo;
}

function buildMotes(world) {
  const rnd = mulberry32(71), n = 23000;
  const positions = new Float32Array(3*n), seeds = new Float32Array(n), base = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const x = (rnd()*2-1)*world.WORLD, z = (rnd()*2-1)*world.WORLD;
    const h = world.heightAt(x,z);
    if (h < .5 && rnd() > .19) { i--; continue; }
    positions.set([x, Math.pow(rnd(),20) * (rnd()*2.+.2), z],i*3);
    base[i] = h;
    seeds[i] = rnd();
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(positions,3));
  geo.setAttribute('aBase', new THREE.BufferAttribute(base,1));
  geo.setAttribute('aSeed', new THREE.BufferAttribute(seeds,1));
  return geo;
}

// ── 字云 ─────────────────────────────────────────────────────────────────
const GLYPHS = ['.', '·', ':', ';', '~', '=', '+', '*', 'x', '%', '#', '&', '@', '○', '◉', '●'];
export async function makeAtlas() {
  const cell = 128, size = cell * 4;
  const cv = document.createElement('canvas'); cv.width = cv.height = size;
  const ctx = cv.getContext('2d');
  ctx.clearRect(0, 0, size, size);
  ctx.fillStyle = '#fff'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  try { await document.fonts.load(`500 ${Math.round(cell * 0.78)}px Geist`); } catch (e) { /* 用后备字体 */ }
  ctx.font = `500 ${Math.round(cell * 0.78)}px Geist, "PingFang SC", "Helvetica Neue", monospace`;
  GLYPHS.forEach((g, i) => {
    const cx = (i % 4) * cell + cell / 2, cy = Math.floor(i / 4) * cell + cell / 2 + cell * 0.05;
    ctx.fillText(g, cx, cy);
  });
  const tex = new THREE.CanvasTexture(cv);
  tex.flipY = false; tex.generateMipmaps = true;
  tex.minFilter = THREE.LinearMipmapLinearFilter; tex.magFilter = THREE.LinearFilter;
  tex.colorSpace = THREE.NoColorSpace;
  return tex;
}

function buildGlyphs(world) {
  const rnd = mulberry32(21);
  const pos = [], base = [], aux = [];
  const maxH = world.maxH;
  const push = (x, z, kind, r) => {
    const h = world.heightAt(x, z);
    const l = litAt(world, x, z);
    const hn = Math.pow(clamp(h / maxH, 0, 1), 0.72);
    const tone = kind ? 1 : clamp(0.74 * hn + 0.4 * l - 0.3 + (r - 0.5) * 0.16, 0, 1);
    pos.push(x, 0, z); base.push(h); aux.push(tone, kind, r);
  };
  // 陆地：细格上按高度抽样，高地几乎每格一个字，山脚和低地稀疏。平原：稀格，只留点。
  const cell = 0.6;
  for (let z = -world.WORLD + 0.5; z < world.WORLD; z += cell) for (let x = -world.WORLD + 0.5; x < world.WORLD; x += cell) {
    // 越稀的地方抖得越开：低地上留一排排整齐的点，贴着地看过去会连成一列列的竖线
    const keep = 0.1 + 0.9 * Math.pow(clamp(world.heightAt(x, z) / 13, 0, 1), 1.4);
    const jit = (1 - keep) * cell * 0.95 + 0.12;
    const jx = x + (rnd() - 0.5) * jit, jz = z + (rnd() - 0.5) * jit;
    const h = world.heightAt(jx, jz);
    if (h < 0.35) continue;
    if (rnd() > keep) continue;
    push(jx, jz, 0, rnd());
  }
  // 平原：稀格，格子里随机落点（整格内抖动，不然贴着地看过去，点会排成一列列的竖线），只留点
  for (let z = -world.WORLD + 0.8; z < world.WORLD; z += 1.9) for (let x = -world.WORLD + 0.8; x < world.WORLD; x += 1.9) {
    const jx = x + (rnd() - 0.5) * 1.9, jz = z + (rnd() - 0.5) * 1.9;
    if (world.heightAt(jx, jz) >= 0.35 || rnd() > 0.5) continue;
    push(jx, jz, 0, rnd() * 0.05);
  }
  for (const c of world.cards) push(c.x, c.z, c.new ? 2 : 1, 0.5);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('aBase', new THREE.Float32BufferAttribute(base, 1));
  g.setAttribute('aAux', new THREE.Float32BufferAttribute(aux, 3));
  return g;
}

// ── 风织物 ───────────────────────────────────────────────────────────────
function buildRibbon(lines = 150, segs = 150) {
  const aux = new Float32Array(lines * segs * 2 * 2), pos = new Float32Array(lines * segs * 2 * 3);
  let k = 0;
  for (let i = 0; i < lines; i++) {
    const u = (i / (lines - 1)) * 2 - 1;
    const kk = Math.sign(u) * Math.pow(Math.abs(u), 1.7) / 2;
    for (let j = 0; j < segs; j++) {
      const t0 = j / segs, t1 = (j + 1) / segs;
      aux[k++] = kk; aux[k++] = t0; aux[k++] = kk; aux[k++] = t1;
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('aAux', new THREE.BufferAttribute(aux, 2));
  return g;
}

export function createTerrain(renderer, scene, world, field, dyn) {
  const { U, sync } = createShared(renderer, world, field, dyn);
  const updateStreams = createStreamlines(scene, world, dyn, U);
  const detail = buildSurface(world);
  let coarse;
  const surface = new THREE.Mesh(detail, new THREE.ShaderMaterial({
    uniforms: { ...U, uPeel: { value: 0 } }, vertexShader: COMMON + SURFACE_VERT, fragmentShader: SURFACE_FRAG,
    transparent: true, depthWrite: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
  }));
  surface.frustumCulled = false; surface.renderOrder = -10;
  scene.add(surface);
  const motes = new THREE.Points(buildMotes(world), new THREE.ShaderMaterial({
    uniforms: U, vertexShader: COMMON + MOTES_VERT, fragmentShader: MOTES_FRAG,
    transparent: true, depthWrite: false,
  }));
  motes.frustumCulled = false; motes.renderOrder = -5;
  scene.add(motes);

  const glyphMat = new THREE.ShaderMaterial({
    uniforms: Object.assign({}, Object.fromEntries(['uTime', 'uBreath', 'uGrow', 'uWorld', 'uNoise', 'uSpring', 'uSpringOn', 'uSpringN', 'uGrav', 'uRipple', 'uRipple2', 'uFade', 'uInk', 'uGlobalAlpha', 'uCamUpY', 'uPeelC', 'uPeelR', 'uFocus'].map((k) => [k, U[k]])), {
      uWindMap: U.uWindMap, uAtlas: U.uAtlas, uOpacity: { value: 0 }, uMorph: { value: 0 }, uPixel: U.uPixel, uGlyphWorld: { value: 1.25 }, uDepthBias: { value: 0.0005 }, uAccent: U.uAccent, uRise: { value: 0 },
    }),
    vertexShader: COMMON + GLYPH_VERT, fragmentShader: GLYPH_FRAG,
    transparent: true, depthWrite: false, depthTest: true,
  });
  const glyphs = new THREE.Points(buildGlyphs(world), glyphMat);
  glyphs.frustumCulled = false; glyphs.renderOrder = -3; glyphs.visible = false; scene.add(glyphs);

  const ribbonMat = new THREE.ShaderMaterial({
    uniforms: Object.assign({}, Object.fromEntries(['uTime', 'uNoise', 'uFade', 'uInk', 'uGlobalAlpha'].map((k) => [k, U[k]])), {
      uOpacity: { value: 0.32 }, uWind: { value: 0 }, uRibbonPos: { value: new THREE.Vector3(0, 16, -4) }, uRibbonScale: { value: 1 },
    }),
    vertexShader: COMMON + RIBBON_VERT, fragmentShader: RIBBON_FRAG,
    transparent: true, depthWrite: false, depthTest: true,
  });
  const ribbon = new THREE.LineSegments(buildRibbon(90, 144), ribbonMat);
  ribbon.frustumCulled = false; ribbon.renderOrder = -1; scene.add(ribbon);

  makeAtlas().then((tex) => { U.uAtlas.value = tex; glyphMat.uniforms.uAtlas.value = tex; });

  const state = { mode: 1, target: 1 };
  const fx = { gust: 0, ribbonBase: 0, wind: 0, windTarget: 0, ribbonTo: new THREE.Vector3(0, 16, -4), ribbonGain: 1, peelFrom: new THREE.Vector2(), peelTo: new THREE.Vector2(), focus: 0, focusOn: false, focusAt: new THREE.Vector2() };
  // 纸上叠线：亮纸下线一叠就发黑，整体压淡
  const api = {
    get animating() { return state.mode !== state.target || fx.gust > 0 || Math.abs(fx.focus - Number(fx.focusOn))>.001; },
    U, surface, motes, glyphs, ribbon, ribbonMat,
    sync() { sync(); updateStreams(); },
    setDetail(ratio) {
      if (ratio < .65) coarse ??= buildSurface(world, 164);
      surface.geometry = ratio < .65 ? coarse : detail;
      motes.geometry.setDrawRange(0,Math.round(motes.geometry.attributes.position.count * ratio));
    },
    get mode() { return state.target; },
    setMode(m) { state.target = clamp(m, 0, 2); },
    // k 为 0：记住现在的颜色，什么都先不改（切换的第一步）。k 在 0 到 1：从记住的颜色淡到这套主题。
    setTheme(name, k = 1) {
      const t = THEMES[name] || THEMES.dark;
      const ink = hex3(t.ink), accent = hex3(t.accent);
      const gain = name === 'light' ? 0.66 : 1, ribbon = name === 'light' ? 0.36 : 1;
      if (k <= 0) { fx.dayFrom = U.uDay.value; }
      U.uDay.value = fx.dayFrom + ((name === 'light' ? 1 : 0) - fx.dayFrom) * k;
      if (k <= 0) { fx.themeFrom = { ink: U.uInk.value.clone(), accent: U.uAccent.value.clone(), gain: U.uGain.value, ribbon: fx.ribbonGain }; return; }
      const f = fx.themeFrom;
      if (f && k < 1) {   // 亮纸下线一叠就发黑，整体压淡；切换时两个值一起淡
        U.uInk.value.copy(f.ink).lerp(ink, k); U.uAccent.value.copy(f.accent).lerp(accent, k);
        U.uGain.value = f.gain + (gain - f.gain) * k; fx.ribbonGain = f.ribbon + (ribbon - f.ribbon) * k;
      } else {
        U.uInk.value.copy(ink); U.uAccent.value.copy(accent); U.uGain.value = gain; fx.ribbonGain = ribbon; fx.themeFrom = null;
      }
    },
    sizes(w, h, pixelRatio) { U.uDpr.value = pixelRatio; U.uRes.value.set(w, h); U.uPixel.value = h * pixelRatio; },
    // 风从 from 吹向 to：剥离的中心随风力衰减从 from 走到 to
    gust(from, to) { fx.gust = 1; fx.peelFrom.set(from[0], from[1]); fx.peelTo.set(to[0], to[1]); },
    setRibbon(opacity, pos) { fx.ribbonBase = opacity; if (pos) fx.ribbonTo.set(pos[0], pos[1], pos[2]); },
    setWind(v) { fx.windTarget = v; },
    // 探索到一张卡时，字云在这张卡周围让出一块空地，名字落在干净的纸上
    setFocus(x, z, on) { fx.focusOn = !!on; fx.focusAt.set(x, z); },
    update(dt) {
      const m = state.mode, d = state.target - m;
      state.mode = Math.abs(d) < 1e-4 ? state.target : m + Math.sign(d) * Math.min(Math.abs(d), dt * 1.5);
      const mm = state.mode;
      const c = 1 - clamp(mm, 0, 1), g = 1 - clamp(Math.abs(mm - 1), 0, 1), p = clamp(mm - 1, 0, 1);
      fx.gust = Math.max(0, fx.gust - dt / 3.2);
      const gust = fx.gust * fx.gust * (3 - 2 * fx.gust);
      U.uPeelC.value.lerpVectors(fx.peelFrom, fx.peelTo, 1 - fx.gust);
      U.uModes.value.set(c, g, p);
      surface.material.uniforms.uPeel.value = 4 * gust;
      glyphs.visible = p > 0.002; glyphMat.uniforms.uOpacity.value = p; glyphMat.uniforms.uMorph.value = 1 - Math.pow(1 - p, 3);
      glyphMat.uniforms.uRise.value = gust * 7;
      fx.focus += ((fx.focusOn ? 1 : 0) - fx.focus) * (1 - Math.exp(-dt * 2.2));
      U.uFocus.value.set(fx.focusAt.x, fx.focusAt.y, 8 * fx.focus);
      fx.wind += (fx.windTarget + gust * 1.6 - fx.wind) * (1 - Math.exp(-dt * 3));
      ribbonMat.uniforms.uWind.value = fx.wind;
      ribbonMat.uniforms.uOpacity.value = (fx.ribbonBase + gust * 0.6) * fx.ribbonGain;
      ribbon.visible = ribbonMat.uniforms.uOpacity.value > .002;
      ribbonMat.uniforms.uRibbonScale.value = 1 + gust * 0.35;
      ribbonMat.uniforms.uRibbonPos.value.lerp(fx.ribbonTo, 1 - Math.exp(-dt * 1.4));
      ribbonMat.uniforms.uRibbonPos.value.y -= gust * dt * 0.4;
    },
  };
  return api;
}
