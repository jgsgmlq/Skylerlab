// camera.js — 自己写的相机：轨道（拖动、滚轮、平移、带惯性）、沿路径飞行、可以随时被打断。
// 相机永远由一组轨道状态描述：看向的点 target、方位 yaw、俯仰 pitch、距离 dist。

import * as THREE from 'three';
import { clamp, ease, smoothstep } from './noise.js';

const INPUT_KEY = 'wander3d.input';
const MODES = ['auto', 'trackpad', 'mouse'];
const MIN_DIST = 9, MAX_DIST = 150;
const MIN_PITCH = 0.1, MAX_PITCH = 1.34;
const PINCH_GAIN = 0.68; // 两指间距翻倍时，画面放大约 1.6 倍
const WHEEL_STEP = 0.11; // 每格的对数距离，正反操作可抵消

function lerpPose(p, from, to, t) {
  p.target.lerpVectors(from.target, to.target, t);
  p.yaw = from.yaw + (to.yaw - from.yaw) * t;
  p.pitch = from.pitch + (to.pitch - from.pitch) * t;
  p.dist = from.dist + (to.dist - from.dist) * t;
}

export class WanderCamera {
  constructor(camera, dom, world) {
    this.camera = camera; this.dom = dom; this.world = world;
    // dom 是整个舞台。面板和导航上的事件不碰相机；落在标签上的拖动和滚轮照常。
    this.ignores = '#nav, #bar, #next, #read, #index, #toast, #guide, #map-tools, [data-ui]';
    this.cur = { target: new THREE.Vector3(0, 3, -4), yaw: 0, pitch: 0.3, dist: 64 };
    this.want = { target: this.cur.target.clone(), yaw: 0, pitch: 0.3, dist: 64 };
    this.vel = { yaw: 0, pitch: 0 };
    this.dragging = false; this.panning = false;
    this.fly = null; this.tween = null;
    this.onGrab = null;        // 用户接管时调用
    this.isMac = /Mac/i.test(navigator.platform);
    this.inputMode = 'auto';
    try {
      const saved = localStorage.getItem(INPUT_KEY);
      if (MODES.includes(saved)) this.inputMode = saved;
    } catch { /* 禁用本地存储时使用默认值 */ }
    this.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    this.pointers = new Map();
    this.suppressClick = false;
    this.lastWheel = this.lastPinch = -Infinity;
    this.gestureScale = null;
    this.camUpY = 1;
    this._ray = new THREE.Raycaster(); this._ndc = new THREE.Vector2();
    this.bind();
  }

  setInputMode(mode) {
    if (!MODES.includes(mode)) return;
    this.inputMode = mode;
    this.lastWheel = -Infinity;
    try { localStorage.setItem(INPUT_KEY, mode); } catch { /* 本次仍生效 */ }
  }

  bind() {
    const el = this.dom, points = this.pointers;
    const inUI = e => !!e.target.closest(this.ignores);
    const capture = id => { try { el.setPointerCapture(id); } catch { /* 接触已结束 */ } };

    el.addEventListener('pointerdown', e => {
      if (inUI(e) || e.button > 1 || points.size >= 2) return;
      if (!points.size) {
        this.suppressClick = false;
        this.panning = e.shiftKey || e.button === 1 || e.ctrlKey || e.metaKey;
        this.dragging = true;
        this.interrupt();
      } else {
        this.suppressClick = true;
        this.vel.yaw = this.vel.pitch = 0;
      }
      points.set(e.pointerId, { x: e.clientX, y: e.clientY, time: e.timeStamp });
      // 在标签上先允许正常点击，过了拖动阈值再捕获。
      if (!e.target.closest('.pin') || points.size === 2) capture(e.pointerId);
    });

    el.addEventListener('pointermove', e => {
      this.pointerX = e.clientX; this.pointerY = e.clientY;
      const p = points.get(e.pointerId);
      if (!p) return;
      const x = e.clientX, y = e.clientY;
      const dx = x - p.x, dy = y - p.y;
      if (!this.suppressClick) {
        if (Math.hypot(dx, dy) < (e.pointerType === 'touch' ? 6 : 4)) return;
        this.suppressClick = true;
        capture(e.pointerId);
      }
      if (points.size === 2) {
        const [a, b] = points.values(), q = a === p ? b : a;
        const before = Math.hypot(p.x - q.x, p.y - q.y);
        const after = Math.hypot(x - q.x, y - q.y);
        if (Math.min(before, after) > 8) {
          this.zoomBy(before / after, (p.x + q.x) / 2, (p.y + q.y) / 2);
        }
        this.panBy(dx / 2, dy / 2);
      } else if (this.panning) this.panBy(dx, dy);
      else {
        const dt = clamp((e.timeStamp - p.time) / 1000, 0.004, 0.06);
        const yaw = -dx * 0.0042, pitch = dy * 0.0032;
        this.want.yaw += yaw;
        this.want.pitch = clamp(this.want.pitch + pitch, MIN_PITCH, MAX_PITCH);
        // 速度以弧度/秒计，滤去最后一个鼠标采样的抖动。
        const k = 1 - Math.exp(-dt * 28);
        this.vel.yaw += (clamp(yaw / dt, -3, 3) - this.vel.yaw) * k;
        this.vel.pitch += (clamp(pitch / dt, -1.6, 1.6) - this.vel.pitch) * k;
      }
      p.x = x; p.y = y; p.time = e.timeStamp;
    });

    const release = e => {
      const p = points.get(e.pointerId);
      if (!p) return;
      points.delete(e.pointerId);
      this.dragging = points.size > 0;
      if (e.type !== 'pointerup' || e.timeStamp - p.time > 60) this.vel.yaw = this.vel.pitch = 0;
    };
    el.addEventListener('pointerup', release);
    el.addEventListener('pointercancel', release);
    window.addEventListener('pointerup', release);
    window.addEventListener('pointercancel', release);
    window.addEventListener('blur', () => {
      points.clear();
      this.gestureScale = null;
      this.dragging = false;
      this.vel.yaw = this.vel.pitch = 0;
    });
    el.addEventListener('click', e => {
      if (e.detail && this.suppressClick && !inUI(e)) {
        e.preventDefault();
        e.stopPropagation();
      }
    }, true);

    el.addEventListener('wheel', e => {
      if (inUI(e)) return;
      e.preventDefault();
      if (points.size >= 2 || this.gestureScale !== null) return;
      const now = performance.now();
      const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? el.clientHeight : 1;
      const dx = e.deltaX * unit, dy = e.deltaY * unit;
      if (e.ctrlKey || e.metaKey) {
        // Chromium 的捏合以 ctrl+wheel 发送，-100 × ln(scale) 为像素差。
        this.lastWheel = -Infinity;
        this.lastPinch = now;
        this.zoomBy(Math.exp(clamp(dy * PINCH_GAIN / 100, -0.25, 0.25)), e.clientX, e.clientY);
        return;
      }
      if (now - this.lastPinch < 120) return;
      // 一次手势只判断一次，快速甩动和系统惯性都沿用起始分类。
      if (now - this.lastWheel > 180) this.wheelZoom = this.isMouseWheel(e);
      this.lastWheel = now;
      if (this.wheelZoom || e.altKey) {
        // 平滑滚轮尾部可能只有一两个像素，不能把每个事件都当一整格。
        const ticks = e.deltaMode ? Math.sign(dy) : clamp(dy / 90, -1, 1);
        const delta = this.wheelZoom ? ticks * WHEEL_STEP : clamp(dy * 0.0025, -0.18, 0.18);
        if (delta) this.zoomBy(Math.exp(delta), e.clientX, e.clientY);
      } else {
        this.interrupt();
        this.scrollPan(dx, dy);
      }
    }, { passive: false });

    // Safari 的 scale 是从手势开始时累积的。触屏已由上面的指针处理。
    const gesture = e => {
      if (this.gestureScale === null && (inUI(e) || e.type !== 'gesturestart')) return;
      e.preventDefault();
      this.lastWheel = -Infinity;
      this.lastPinch = performance.now();
      const scale = e.scale > 0 ? e.scale : 1;
      if (e.type === 'gesturechange' && points.size < 2) {
        const factor = Math.pow(this.gestureScale / scale, PINCH_GAIN);
        // 部分 Safari 版本返回 (0,0)，沿用手势前最后一次指针位置。
        const located = e.clientX || e.clientY;
        this.zoomBy(factor, located ? e.clientX : this.pointerX, located ? e.clientY : this.pointerY);
      }
      this.gestureScale = e.type === 'gestureend' ? null : scale;
    };
    for (const type of ['gesturestart', 'gesturechange', 'gestureend']) {
      el.addEventListener(type, gesture, { passive: false });
    }
  }

  isMouseWheel(e) {
    if (this.inputMode !== 'auto') return this.inputMode === 'mouse';
    if (e.deltaMode !== 0) return true;
    // 浏览器无法可靠地区分设备。Mac 上优先保留双指滑动，即使纵向 delta 恰好是整数。
    if (this.isMac || e.deltaX) return false;
    const y = Math.abs(e.deltaY);
    return y >= 80 && Number.isInteger(y);
  }

  zoomBy(factor, cx, cy) {
    if (!(factor > 0) || !Number.isFinite(factor)) return;
    this.interrupt();
    const old = this.want.dist;
    this.want.dist = clamp(old * factor, MIN_DIST, MAX_DIST);
    // 限位后只移动实际缩放的比例，捏到边界不会继续滑走。
    if (old !== this.want.dist) this.anchor(cx, cy, this.want.dist / old);
  }

  anchor(cx, cy, factor) {
    const t = this.want.target, W = this.world.WORLD - 4;
    let hit;
    if (Number.isFinite(cx) && Number.isFinite(cy)) {
      const r = this.dom.getBoundingClientRect();
      this._ndc.set(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1);
      this._ray.setFromCamera(this._ndc, this.camera);
      const o = this._ray.ray.origin, d = this._ray.ray.direction;
      hit = this.world.rayHit(o.x, o.y, o.z, d.x, d.y, d.z);
    }
    // 对着天空拉近时逐渐降低注视点，避免近景只剩一片空白。
    if (!hit) {
      if (factor < 1) t.y = Math.min(t.y, this.ground(t.x, t.z) + this.want.dist * 0.3);
      return;
    }
    // 围绕命中点对相机与目标同时做等比变换，陡坡也保留高度维度。
    t.y = Math.max(t.y, this.ground(t.x, t.z) + 0.8);
    const dx = hit[0] - t.x, dz = hit[2] - t.z;
    const k = (1 - factor) * Math.min(1, this.want.dist * 1.2 / Math.max(0.01, Math.hypot(dx, dz)));
    t.x = clamp(t.x + dx * k, -W, W);
    t.z = clamp(t.z + dz * k, -W, W);
    t.y = clamp(t.y + (hit[1] - t.y) * k, 0.8, this.world.maxH + 1.1);
  }

  // 滚动 delta 表示视口的移动；拖拽 delta 表示内容的移动。
  scrollPan(dx, dy) { this.panBy(-dx, -dy); }

  panBy(dx, dy) {
    const { dist, yaw, pitch } = this.cur;
    const scale = 2 * dist * Math.tan(this.camera.fov * Math.PI / 360) / Math.max(1, this.dom.clientHeight);
    // 近平视时限制地表上的纵向位移，避免向地平线飞出去。
    const right = -dx * scale, forward = dy * scale / Math.max(0.46, Math.sin(pitch));
    const c = Math.cos(yaw), s = Math.sin(yaw), t = this.want.target;
    // 离得远时多留一圈地形。若原已停在边缘，允许向内平移且不突跳。
    const limit = this.world.WORLD - 8 - 14 * smoothstep(18, 80, dist);
    const move = (v, delta) => clamp(v + delta, Math.min(-limit, v), Math.max(limit, v));
    t.x = move(t.x, right * c - forward * s);
    t.z = move(t.z, -right * s - forward * c);
  }

  // 自动镜头交还时保留当前构图，新的手势也会制止上一次的旋转惯性。
  interrupt() {
    if (this.onGrab) this.onGrab();
    this.vel.yaw = this.vel.pitch = 0;
    if (!this.fly && !this.tween) return;
    this.fly = this.tween = null;
    this.adoptCurrent();
  }

  adoptCurrent() {
    this.want.target.copy(this.cur.target);
    this.want.yaw = this.cur.yaw; this.want.pitch = this.cur.pitch; this.want.dist = this.cur.dist;
  }

  ground(x, z) { return this.world.heightAt(x, z); }

  // 平滑地换一组轨道状态（不穿地）
  moveTo(pose, dur = 1.2, onDone) {
    this.fly = null;
    this.vel.yaw = this.vel.pitch = 0;
    const from = this.pose();
    let dyaw = pose.yaw - from.yaw;
    dyaw = Math.atan2(Math.sin(dyaw), Math.cos(dyaw));
    this.tween = { t: 0, dur, from, to: { ...pose, yaw: from.yaw + dyaw }, onDone };
  }

  // 沿一条穿过地形的路径飞到一个点：T 是最后看向的点
  // ridge：把路径的两个控制点往附近最高的地上挪，让镜头贴着山脊走
  flyTo(T, { yaw, pitch = 0.3, dist = 22, dur = 2.0, arc = 1, look = 1, ridge = false, onArrive } = {}) {
    // 让注视点沿山脊走，相机围绕它转最近的一段圆弧。分开插值两条轨迹时，
    // 相机可能追上自己的注视点，在一个画面内突然翻转。
    const from = this.pose(), p0 = from.target.clone(), p3 = T.clone();
    const dyaw = Math.atan2(Math.sin(yaw - from.yaw), Math.cos(yaw - from.yaw));
    const dir = new THREE.Vector3().subVectors(p3, p0); dir.y = 0;
    const L = dir.length(); if (L < 1e-3) dir.set(1, 0, 0); else dir.divideScalar(L);
    const perp = new THREE.Vector3(-dir.z, 0, dir.x);
    const p1 = p0.clone().addScaledVector(dir, L * 0.34).addScaledVector(perp, arc * look * L * 0.13);
    const p2 = p0.clone().addScaledVector(dir, L * 0.68).addScaledVector(perp, -arc * look * L * 0.07);
    if (ridge) for (const p of [p1, p2]) {
      let best = this.ground(p.x, p.z) - 2, bx = p.x, bz = p.z;
      for (let i = 0; i < 16; i++) for (const r of [6, 12]) {
        const a = (i / 16) * Math.PI * 2, x = p.x + Math.cos(a) * r, z = p.z + Math.sin(a) * r;
        if (Math.abs(x) > this.world.WORLD - 6 || Math.abs(z) > this.world.WORLD - 6) continue;
        const v = this.ground(x, z) - r * 0.12;
        if (v > best) { best = v; bx = x; bz = z; }
      }
      p.x = bx; p.z = bz;
    }
    // 距离远时向后拉一点，掠过山脊，再收近到目标。短途几乎不升高。
    const lift = Math.min(1, L / 44) * (ridge ? 0.6 : 1);
    p0.y = Math.max(p0.y, this.ground(p0.x, p0.z) + 0.8);
    p3.y = Math.max(p3.y, this.ground(p3.x, p3.z) + 0.8);
    p1.y = p0.y * 0.66 + p3.y * 0.34 + lift * 4;
    p2.y = p0.y * 0.32 + p3.y * 0.68 + lift * 3;
    const n = 96;
    const curve = new THREE.CatmullRomCurve3([p0, p1, p2, p3], false, 'centripetal');
    const path = curve.getSpacedPoints(n).map((target, i) => {
      const s = i / n, arcHeight = lift * Math.sin(Math.PI * s);
      return {
        target, yaw: from.yaw + dyaw * s,
        pitch: Math.min(MAX_PITCH, from.pitch + (pitch - from.pitch) * s + arcHeight * 0.24),
        dist: Math.min(MAX_DIST, from.dist + (dist - from.dist) * s + arcHeight * 14),
      };
    });
    // 检查注视点和相机两条路径的净空。提前抬升，避免碰到山坡时突然跳起。
    const rise = path.map(({target: t, dist: d, pitch: p, yaw: a}, i) => {
      const r = d * Math.cos(p);
      const h = this.ground(t.x + r * Math.sin(a), t.z + r * Math.cos(a));
      const clearance = (h + 1.9 - d * Math.sin(p) - t.y) * smoothstep(0, 9, Math.min(i, n - i));
      return Math.max(0, this.ground(t.x, t.z) + 0.8 - t.y, clearance);
    });
    for (let i = 1; i < n; i++) {
      let h = 0;
      for (let j = Math.max(1, i - 18); j <= Math.min(n - 1, i + 18); j++) {
        const r = Math.min(18, i < j ? j : n - j);
        h = Math.max(h, rise[j] * smoothstep(r, 0, Math.abs(i - j)));
      }
      path[i].target.y += h;
    }
    this.tween = null;
    this.vel.yaw = this.vel.pitch = 0;
    this.fly = { t: 0, dur, path, onArrive };
  }

  stepFly(dt) {
    const f = this.fly;
    f.t = Math.min(1, f.t + dt / f.dur);
    const q = smoothstep(0, 1, f.t) * (f.path.length - 1);
    const i = Math.min(f.path.length - 2, Math.floor(q));
    lerpPose(this.cur, f.path[i], f.path[i + 1], q - i);
    this.apply();
    if (f.t >= 1) {
      this.fly = null;
      this.adoptCurrent();
      if (f.onArrive) f.onArrive();
    }
  }

  stepTween(dt) {
    const w = this.tween;
    w.t = Math.min(1, w.t + dt / w.dur);
    lerpPose(this.cur, w.from, w.to, ease(w.t));
    if (w.t >= 1) { this.tween = null; this.adoptCurrent(); if (w.onDone) w.onDone(); }
  }

  update(dt) {
    if (this.fly) { this.stepFly(dt); return; }
    if (this.tween) { this.stepTween(dt); this.apply(); return; }
    if (!this.dragging) {
      // 积分指数衰减，60 Hz 和 120 Hz 下滑行距离一致；系统滚动本身已有惯性。
      const decay = this.reducedMotion.matches ? 0 : Math.exp(-dt * 10);
      const travel = this.reducedMotion.matches ? 0 : (1 - decay) / 10;
      this.want.yaw += this.vel.yaw * travel;
      this.want.pitch = clamp(this.want.pitch + this.vel.pitch * travel, MIN_PITCH, MAX_PITCH);
      this.vel.yaw *= decay; this.vel.pitch *= decay;
    }
    // 距离与目标必须共享缓动系数，否则指针下的山会在缩放时前后晃动。
    const k = this.reducedMotion.matches ? 1 : 1 - Math.exp(-dt * 24);
    lerpPose(this.cur, this.cur, this.want, k);
    this.apply();
  }

  apply() {
    const p = this.cur;
    const tx = p.target.x, tz = p.target.z;
    const ty = Math.max(p.target.y, this.ground(tx, tz) + 0.8);
    const cx = tx + p.dist * Math.cos(p.pitch) * Math.sin(p.yaw), cz = tz + p.dist * Math.cos(p.pitch) * Math.cos(p.yaw);
    const cy = Math.max(ty + p.dist * Math.sin(p.pitch), this.ground(cx, cz) + 1.6);   // 山高了，镜头不进山
    this.camera.position.set(cx, cy, cz);
    this.camera.lookAt(tx, ty, tz);
    this.camera.updateMatrixWorld();
    this.camUpY = this.camera.matrixWorld.elements[5];
  }

  // 现在的轨道状态，供保存和恢复
  pose() { return { target: this.cur.target.clone(), yaw: this.cur.yaw, pitch: this.cur.pitch, dist: this.cur.dist }; }
}
