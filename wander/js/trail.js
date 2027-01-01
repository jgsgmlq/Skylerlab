// trail.js — 来路（走过的路，蓝色，约两像素粗）和下一站（虚线）。它们走和地形一样的位移，所以贴着地面呼吸。

import * as THREE from 'three';
import { makeLineMaterial } from './terrain.js';

// toGeometry(lines)：几条折线，每条里面相邻两点连成段，折线之间不连
function toGeometry(lines) {
  let n = 0;
  for (const s of lines) n += Math.max(0, s.length - 1);
  const pos = new Float32Array(n * 6), base = new Float32Array(n * 2), aux = new Float32Array(n * 4), lit = new Float32Array(n * 2);
  let k = 0;
  for (const samples of lines) for (let i = 0; i < samples.length - 1; i++) {
    for (const s of [samples[i], samples[i + 1]]) {
      pos[k * 3] = s.x; pos[k * 3 + 2] = s.z; base[k] = s.h; aux[k * 2] = s.tone; aux[k * 2 + 1] = s.t; lit[k] = 1; k++;
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('aBase', new THREE.BufferAttribute(base, 1));
  g.setAttribute('aAux', new THREE.BufferAttribute(aux, 2));
  g.setAttribute('aLit', new THREE.BufferAttribute(lit, 1));
  return g;
}

// 从 a 到 b 的一条贴地弧线
function arc(world, a, b, tone, bend = 0.2, steps = 72, lift = 0) {
  const out = [];
  const mx = (a.x + b.x) / 2, mz = (a.z + b.z) / 2;
  const dx = b.x - a.x, dz = b.z - a.z, L = Math.hypot(dx, dz) || 1;
  const cx = mx - (dz / L) * L * bend, cz = mz + (dx / L) * L * bend;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps, u = 1 - t;
    const x = u * u * a.x + 2 * u * t * cx + t * t * b.x;
    const z = u * u * a.z + 2 * u * t * cz + t * t * b.z;
    out.push({ x, z, h: world.heightAt(x, z) + lift, tone, t });
  }
  return out;
}

export function createTrail(scene, world, U) {
  const mk = (dx, dy) => makeLineMaterial(U, { uInk: U.uAccent, uLift: { value: 0.07 }, uShift: { value: new THREE.Vector2(dx, dy) } });
  const trailMats = [mk(-0.8, -0.8), mk(0.8, 0.8), mk(0.6, -0.6)];
  let trailGeo = new THREE.BufferGeometry();
  const trail = trailMats.map((m, i) => {
    const l = new THREE.LineSegments(trailGeo, m);
    l.visible = false; l.frustumCulled = false; l.renderOrder = -2; scene.add(l); return l;
  });
  const nextMat = makeLineMaterial(U, { uLift: { value: 0.05 }, uDash: { value: 1 } });
  let nextGeo = new THREE.BufferGeometry();
  const next = new THREE.LineSegments(nextGeo, nextMat);
  next.visible = false; next.frustumCulled = false; next.renderOrder = -2; scene.add(next);

  let trailSamples = [];

  const api = {
    // points: 走过的卡的位置，按顺序
    setTrail(points) {
      trailSamples = [];
      let side = 1;
      for (let i = 1; i < points.length; i++) {
        const seg = arc(world, points[i - 1], points[i], 1, 0.18 * side, 80);
        side = -side;
        if (i > 1) seg.shift();
        trailSamples = trailSamples.concat(seg);
      }
      trailGeo.dispose(); trailGeo = toGeometry([trailSamples]);
      trail.forEach((l) => { l.geometry = trailGeo; l.visible = trailSamples.length > 1; });
      nextMat.uniforms.uInk = U.uInk;
    },
    // from: 现在这一张；targets: [{ x, z, dashes }]
    setNext(from, targets) {
      const lines = targets.map((t, i) => arc(world, from, t, 0.95, i % 2 ? -0.16 : 0.16, 64));
      nextGeo.dispose(); nextGeo = toGeometry(lines);
      next.geometry = nextGeo; next.visible = lines.length > 0;
      // 虚线密度：每条线大约 14 段；aAux.y 在每条线内从 0 到 1
      nextMat.uniforms.uDash.value = 14;
    },
    clearNext() { next.visible = false; },
    setTheme() { trailMats.forEach((m) => { m.uniforms.uInk = U.uAccent; }); },
  };
  return api;
}
