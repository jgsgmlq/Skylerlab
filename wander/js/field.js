// field.js — 鼠标的物理：一张 CPU 上的弹簧网格，每帧积分后传给着色器；
// 以及 displace() 的 JS 孪生，给标签、圆环和相机算「这一点现在在哪」。

import { clamp, smoothstep } from './noise.js';
import { WindField } from './wind.js';

export class SpringField {
  constructor(size, world) {
    this.size = size; this.world = world;
    const n = size * size;
    this.off = new Float32Array(n);
    this.vel = new Float32Array(n);
    this.dirty = false;
  }
  // 固定子步长，帧率变化不影响手感
  update(dt) {
    if (!this.dirty && !(this.energy > .015)) return;
    const h = 1 / 120;
    let steps = clamp(Math.round(dt / h), 1, 4);
    for (let s = 0; s < steps; s++) this.step(h);
  }
  step(dt) {
    const G = this.size, off = this.off, vel = this.vel, n = G * G;
    const k = 26, c2 = 46, damp = 1.7;
    let energy = 0;
    for (let j = 1; j < G - 1; j++) {
      for (let i = 1; i < G - 1; i++) {
        const o = j * G + i;
        const lap = (off[o - 1] + off[o + 1] + off[o - G] + off[o + G]) * 0.25 - off[o];
        vel[o] += (-k * off[o] + c2 * lap - damp * vel[o]) * dt;
      }
    }
    for (let o = 0; o < n; o++) { vel[o] *= 0.9995; off[o] += vel[o] * dt; energy += Math.abs(off[o]) + Math.abs(vel[o]); }
    this.energy = energy;
    this.dirty = true;
  }
  // 给 (x, z) 附近一格速度。amount 为负是往下按。
  push(x, z, amount, radius) {
    const G = this.size, cell = (2 * this.world) / (G - 1);
    const ci = (x + this.world) / cell, cj = (z + this.world) / cell, R = Math.max(1, radius / cell);
    const i0 = Math.max(1, Math.floor(ci - R)), i1 = Math.min(G - 2, Math.ceil(ci + R));
    const j0 = Math.max(1, Math.floor(cj - R)), j1 = Math.min(G - 2, Math.ceil(cj + R));
    for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) {
      const d = Math.hypot(i - ci, j - cj) / R;
      if (d >= 1) continue;
      const f = (1 - d * d) * (1 - d * d);
      this.vel[j * G + i] += amount * f;
    }
    this.dirty = true;
  }
  // 双线性，和着色器里的 springAt 一致
  sample(x, z) {
    const G = this.size;
    const uvx = clamp(x / (2 * this.world) + 0.5, 0, 1), uvz = clamp(z / (2 * this.world) + 0.5, 0, 1);
    const gx = uvx * (G - 1), gz = uvz * (G - 1);
    const i = Math.floor(gx), j = Math.floor(gz);
    const fx = gx - i, fz = gz - j;
    const i1 = Math.min(G - 1, i + 1), j1 = Math.min(G - 1, j + 1);
    const o = this.off;
    const a = o[j * G + i], b = o[j * G + i1], c = o[j1 * G + i], d = o[j1 * G + i1];
    return (a + (b - a) * fx) * (1 - fz) + (c + (d - c) * fx) * fz;
  }
}

// displace() 的 JS 孪生。数字必须和 glsl.js 里的一致。
export function makeDynamic(world, field) {
  const wind = new WindField(world);
  const windAt = (x,z) => wind.height(x,z);
  const ripples = Array.from({ length: 6 }, () => ({ x: 0, z: 0, t: -9, s: 0, dx: 1, dz: 0, stretch: 1.2, speed: 9 }));
  let rippleIdx = 0;
  const state = { time: 0, breath: 1, grow: 0, grav: { x: 0, z: 0, s: 0, r: 5 } };

  function growAt(x, z) {
    const r = Math.hypot(x, z) / (world.WORLD * 1.45);
    const g = clamp(state.grow * 1.7 - r * 0.7, 0, 1);
    return g * g * (3 - 2 * g);
  }
  function breathAt(x, z, base) {
    // 远近的山脊先后起伏。风从左向右穿过山谷，沿途挟带更小的波纹。
    const land = smoothstep(.1, 3.5, base);
    const n = world.noise.noise3, t = state.time;
    const n1 = n(x*.029-t*.041, z*.029+t*.013, t*.051);
    const n2 = n(x*.088+31.7-t*.16, z*.088+31.7, t*.12+13.1);
    const swell = Math.sin(t*.68 - x*.074 - z*.043 + .58*n1);
    const counter = Math.sin(t*.427 + x*.067 - z*.093 + 1.6 + .5*n2);
    const wind = Math.sin(x*.24 + z*.08 - t*1.24 + 1.1*n1);
    const rise = swell*(.73+.29*smoothstep(3,14,base)) + .33*counter + .15*wind;
    return (land*rise + (.36*n1+.20*n2)*(.24+.76*land)) * state.breath;
  }
  function rippleAt(x, z) {
    let s = 0;
    for (const r of ripples) {
      if (r.s <= 0) continue;
      const age = state.time - r.t;
      if (age < 0 || age > 3.2) continue;
      const dx = x - r.x, dz = z - r.z;
      const along = dx * r.dx + dz * r.dz;
      const across = dx * -r.dz + dz * r.dx;
      const dd = Math.hypot(along * r.stretch, across);
      const w = (dd - age * r.speed) / 1.3;
      s += r.s * Math.exp(-w * w) * Math.cos(w * Math.PI) * Math.exp(-age * 1.3) / (1 + dd * 0.1);
    }
    return s;
  }
  function height(x, z, base) {
    const g = growAt(x, z);
    let h = base * g;
    const sp = field.sample(x, z) + breathAt(x, z, base) + rippleAt(x, z) + windAt(x,z);
    h += sp * (0.3 + 0.7 * g);
    const gr = state.grav;
    if (gr.s > 0.001) {
      const gd = Math.hypot(x - gr.x, z - gr.z);
      const k = Math.exp(-(gd * gd) / (gr.r * gr.r)) * gr.s;
      h += k * 0.8 * smoothstep(0.2, 3, base);
    }
    return h;
  }
  // 这一点在世界里的位置（含引力造成的横向弯曲）
  function place(x, z, base) {
    const gr = state.grav;
    let px = x, pz = z;
    if (gr.s > 0.001) {
      const gd = Math.hypot(x - gr.x, z - gr.z);
      const k = Math.exp(-(gd * gd) / (gr.r * gr.r)) * gr.s;
      px += (gr.x - x) * k * 0.1; pz += (gr.z - z) * k * 0.1;
    }
    return [px, height(x, z, base), pz];
  }
  function ripple(x, z, strength, dx = 1, dz = 0, stretch = 1.2, speed = 9) {
    const r = ripples[rippleIdx % 6]; rippleIdx++;
    Object.assign(r, { x, z, t: state.time, s: strength, dx, dz, stretch, speed });
  }
  return { state, ripples, wind, windAt, growAt, breathAt, rippleAt, height, place, ripple };
}
