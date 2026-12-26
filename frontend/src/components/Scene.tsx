import { useEffect, useRef } from "react";
import { useReducedMotion } from "motion/react";
import { useApp } from "../store";

/**
 * Each module opens with its own generative scene, drawn on one canvas:
 *   fjord                  contour lines of a fjord, lifting under the pointer (the ground of the sky)
 *   sky       概览        the fjord under a sky of lights: what is new since the last visit
 *   radar     热点雷达    a sweep that lights up what it passes
 *   roots     Agent 雷达  filaments that keep branching as they grow
 *   threads   深度研究    many sources braided into one line
 *   ripples   技术讲解    rings spreading from a single point
 *   lattice   知识库      a crystal lattice whose nodes light up in waves
 *   dial      偏好设置    an instrument dial with slowly turning arcs
 *   lamina    幻灯片      pages of a deck in perspective, one behind another, tilting toward the pointer
 */
export type SceneKind = "fjord" | "sky" | "radar" | "roots" | "threads" | "ripples" | "lattice" | "dial" | "lamina";

/** One light of the sky: an item worth reading first. `x` and `y` place it inside the sky's box (0..1). */
export interface SkyLight {
  id: string;
  x: number;
  y: number;
  /** 0..1, from the item's attention: the size of the light. */
  weight: number;
  /** 0 glacier (papers), 1 ice (code and models), 2 aurora (everything else). */
  tone: 0 | 1 | 2;
}

export interface SkyData {
  lights: SkyLight[];
  /** How many other items arrived since the last visit. They are drawn as dust, up to a cap. */
  dust: number;
}

interface Colors {
  ink: string;
  glacier: string;
  aurora: string;
  ice: string;
}

interface Frame {
  g: CanvasRenderingContext2D;
  w: number;
  h: number;
  /** Seconds since the scene started. */
  t: number;
  /** 0 → 1 as the hero scrolls out of the viewport. */
  p: number;
  /** Pointer position across the canvas, 0..1; -1 when the pointer is elsewhere. */
  mx: number;
  my: number;
  c: Colors;
  /** How strongly to draw the quiet lines; light lines on a dark ground need more of it. */
  strength: number;
  /** Reduced motion is on: nothing may depend on time to become visible. */
  still: boolean;
}

interface Painter {
  draw(f: Frame): void;
  resize?(f: Frame): void;
  /** The light under a point of the canvas, in pixels; null when there is none. */
  hit?(x: number, y: number, w: number, h: number): number | null;
  /** The light the pointer rests on, or null. */
  focus?(index: number | null): void;
}
type Factory = (data?: unknown) => Painter;

const TWO = Math.PI * 2;
const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

/** Small deterministic generator, so a scene looks the same every time it is opened. */
function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const fjord: Factory = () => ({
  draw(f) {
    const { g, w, h, t, p, c, strength } = f;
    const rows = 26;
    const fade = 1 - p * 0.9;
    for (let i = 0; i < rows; i++) {
      const k = i / (rows - 1); // 0 = farthest line, 1 = nearest
      const baseY = h * (0.04 + k) + p * h * 0.22 * (1 - k);
      const accent = i % 6 === 3;
      g.strokeStyle = `rgba(${accent ? c.glacier : c.ink}, ${((0.05 + k * 0.2) * fade * (accent ? 1 : strength)).toFixed(3)})`;
      g.lineWidth = accent ? 1.2 : 0.7 + k * 0.6;
      g.beginPath();
      for (let x = -24; x <= w + 24; x += 8) {
        const u = x / w;
        const envelope = 0.65 + 0.7 * Math.sin(u * 0.9 + 1.7 + i * 0.045);
        const ridge =
          (Math.sin(u * 3.1 + i * 0.21 + t * 0.12) * h * 0.05 + Math.sin(u * 7.3 - i * 0.42 - t * 0.09) * h * 0.02) * envelope +
          Math.sin(u * 1.3 + t * 0.05 + k * 2.0) * h * 0.07;
        const dx = (u - f.mx) * w;
        const dy = baseY - f.my * h;
        const lift = f.mx < 0 ? 0 : Math.exp(-(dx * dx + dy * dy) / 64800) * 54;
        const y = baseY + ridge - lift;
        if (x === -24) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
      g.stroke();
    }
  },
});

const radar: Factory = () => {
  const rnd = rng(11);
  const blips = Array.from({ length: 18 }, () => ({ r: 0.12 + rnd() * 0.84, a: rnd() * TWO, s: 1.2 + rnd() * 1.8 }));
  type Conic = { createConicGradient?: (angle: number, x: number, y: number) => CanvasGradient };
  return {
    draw(f) {
      const { g, w, h, t, p, c, strength } = f;
      const fade = 1 - p * 0.85;
      const cx = w * 0.68;
      const cy = h * 0.54;
      const R = Math.min(w, h) * 0.46 * (1 + p * 0.12);
      g.lineWidth = 1;
      for (let i = 1; i <= 5; i++) {
        g.strokeStyle = `rgba(${c.ink}, ${((0.05 + i * 0.012) * fade * strength).toFixed(3)})`;
        g.beginPath();
        g.arc(cx, cy, (R * i) / 5, 0, TWO);
        g.stroke();
      }
      g.strokeStyle = `rgba(${c.ink}, ${(0.07 * fade * strength).toFixed(3)})`;
      g.beginPath();
      g.moveTo(cx - R, cy);
      g.lineTo(cx + R, cy);
      g.moveTo(cx, cy - R);
      g.lineTo(cx, cy + R);
      for (let i = 0; i < 72; i++) {
        const a = (i / 72) * TWO;
        const l = i % 6 === 0 ? 12 : 5;
        g.moveTo(cx + Math.cos(a) * (R - l), cy + Math.sin(a) * (R - l));
        g.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      }
      g.stroke();

      const ang = (t * 0.5) % TWO;
      const conic = (g as unknown as Conic).createConicGradient?.bind(g);
      if (conic) {
        // nothing ahead of the sweep line, a trail fading in behind it
        const sweep = conic(ang, cx, cy);
        sweep.addColorStop(0, `rgba(${c.glacier},0)`);
        sweep.addColorStop(0.72, `rgba(${c.glacier},0)`);
        sweep.addColorStop(1, `rgba(${c.glacier},${(0.5 * fade).toFixed(3)})`);
        g.fillStyle = sweep;
        g.beginPath();
        g.moveTo(cx, cy);
        g.arc(cx, cy, R, 0, TWO);
        g.fill();
      }
      g.strokeStyle = `rgba(${c.glacier},${(0.8 * fade).toFixed(3)})`;
      g.beginPath();
      g.moveTo(cx, cy);
      g.lineTo(cx + Math.cos(ang) * R, cy + Math.sin(ang) * R);
      g.stroke();

      for (const blip of blips) {
        const glow = Math.exp(-(((ang - blip.a + TWO) % TWO) * blip.s));
        if (glow < 0.02) continue;
        const x = cx + Math.cos(blip.a) * blip.r * R;
        const y = cy + Math.sin(blip.a) * blip.r * R;
        g.fillStyle = `rgba(${c.ice},${(glow * 0.9 * fade).toFixed(3)})`;
        g.beginPath();
        g.arc(x, y, 1.8 + glow * 1.6, 0, TWO);
        g.fill();
        g.strokeStyle = `rgba(${c.ice},${(glow * 0.35 * fade).toFixed(3)})`;
        g.beginPath();
        g.arc(x, y, 6 + (1 - glow) * 12, 0, TWO);
        g.stroke();
      }
    },
  };
};

const roots: Factory = (data) => {
  // `data: { canopy: true }` is the knowledge tree: a few trunks close together that branch more often and
  // deeper, and every branch that has finished ends in a small ring, a card of the tree.
  const canopy = Boolean((data as { canopy?: boolean } | undefined)?.canopy);
  interface Filament {
    pts: { x: number; y: number }[];
    born: number;
    depth: number;
  }
  const PERIOD = 30;
  const SPEED = 30;
  let filaments: Filament[] = [];

  function grow(x: number, y: number, dir: number, born: number, depth: number, rnd: () => number): Filament[] {
    const pts = [{ x, y }];
    const children: Filament[] = [];
    const steps = 50 + Math.floor(rnd() * 60);
    for (let i = 0; i < steps; i++) {
      dir += (rnd() - 0.5) * (canopy ? 0.62 : 0.5);
      dir += (-Math.PI / 2 - dir) * (canopy ? 0.045 : 0.06); // wander, but keep reaching upward
      x += Math.cos(dir) * 7;
      y += Math.sin(dir) * 7;
      pts.push({ x, y });
      if (depth < (canopy ? 4 : 3) && i > 10 && rnd() < (canopy ? 0.06 : 0.035)) children.push(...grow(x, y, dir + (rnd() < 0.5 ? -0.9 : 0.9), born + i / SPEED, depth + 1, rnd));
    }
    return [{ pts, born, depth }, ...children];
  }

  return {
    resize(f) {
      const rnd = rng(canopy ? 8 : 5);
      filaments = [];
      for (let seed = 0; seed < (canopy ? 4 : 11); seed++) {
        const x = canopy ? f.w * (0.6 + rnd() * 0.1) : f.w * (0.08 + rnd() * 0.84);
        filaments.push(...grow(x, f.h + 6, -Math.PI / 2 + (rnd() - 0.5) * (canopy ? 0.5 : 0.7), seed * (canopy ? 2.2 : 1.1), 0, rnd));
      }
    },
    draw(f) {
      const { g, t, p, c, strength } = f;
      const clock = t % PERIOD;
      const fade = Math.min(1, (PERIOD - clock) / 4) * (1 - p * 0.9);
      g.lineCap = "round";
      g.lineJoin = "round";
      for (const filament of filaments) {
        const count = Math.max(0, Math.min(filament.pts.length, Math.floor((clock - filament.born) * SPEED)));
        if (count < 2) continue;
        const main = filament.depth === 0;
        g.lineWidth = main ? 1 : 0.8;
        g.strokeStyle = `rgba(${main ? c.ink : c.glacier}, ${((main ? 0.16 : 0.3) * fade * (main ? strength : 1)).toFixed(3)})`;
        g.beginPath();
        g.moveTo(filament.pts[0].x, filament.pts[0].y);
        for (let i = 1; i < count; i++) g.lineTo(filament.pts[i].x, filament.pts[i].y);
        g.stroke();
        // the last stretch is bright, so the growing tip reads as a moving point
        const from = Math.max(0, count - 10);
        g.lineWidth = 1.4;
        g.strokeStyle = `rgba(${c.glacier}, ${(0.7 * fade).toFixed(3)})`;
        g.beginPath();
        g.moveTo(filament.pts[from].x, filament.pts[from].y);
        for (let i = from + 1; i < count; i++) g.lineTo(filament.pts[i].x, filament.pts[i].y);
        g.stroke();
        const tip = filament.pts[count - 1];
        g.fillStyle = `rgba(${c.glacier}, ${(0.9 * fade).toFixed(3)})`;
        g.beginPath();
        g.arc(tip.x, tip.y, 1.8, 0, TWO);
        g.fill();
        if (canopy && count === filament.pts.length) {
          g.lineWidth = 1;
          g.strokeStyle = `rgba(${filament.depth % 2 ? c.ice : c.aurora}, ${(0.55 * fade).toFixed(3)})`;
          g.beginPath();
          g.arc(tip.x, tip.y, 3 + filament.depth * 0.9, 0, TWO);
          g.stroke();
        }
      }
    },
  };
};

const threads: Factory = () => {
  interface Thread {
    y0: number;
    c1y: number;
    c2y: number;
    phase: number;
    speed: number;
    alpha: number;
  }
  let list: Thread[] = [];
  const trace = (g: CanvasRenderingContext2D, w: number, th: Thread, ex: number, ey: number) => {
    g.beginPath();
    g.moveTo(-20, th.y0);
    g.bezierCurveTo(w * 0.26, th.c1y, w * 0.5, th.c2y, ex, ey);
  };
  return {
    resize(f) {
      const rnd = rng(21);
      list = Array.from({ length: 34 }, (_, i) => ({
        y0: f.h * (0.08 + (0.84 * i) / 33) + (rnd() - 0.5) * 14,
        c1y: 0,
        c2y: 0,
        phase: rnd() * 100,
        speed: 26 + rnd() * 34,
        alpha: 0.06 + rnd() * 0.1,
      }));
      for (const th of list) {
        th.c1y = th.y0 + (rnd() - 0.5) * f.h * 0.12;
        th.c2y = f.h * 0.5 + (th.y0 - f.h * 0.5) * 0.18 + (rnd() - 0.5) * 40;
      }
    },
    draw(f) {
      const { g, w, h, t, p, c, strength } = f;
      const fade = 1 - p * 0.85;
      const ex = w * 0.72;
      const ey = h * 0.5 + p * h * 0.08;
      g.lineWidth = 1;
      for (const th of list) {
        g.strokeStyle = `rgba(${c.ink}, ${(th.alpha * fade * strength).toFixed(3)})`;
        trace(g, w, th, ex, ey);
        g.stroke();
      }
      // dashes running along every thread toward the meeting point
      g.setLineDash([3, 26]);
      g.lineWidth = 1.3;
      list.forEach((th, i) => {
        g.lineDashOffset = -(t * th.speed + th.phase);
        g.strokeStyle = `rgba(${i % 5 === 0 ? c.aurora : c.glacier}, ${(0.5 * fade).toFixed(3)})`;
        trace(g, w, th, ex, ey);
        g.stroke();
      });
      g.setLineDash([]);
      // everything gathered into a single line that carries on
      g.strokeStyle = `rgba(${c.glacier}, ${(0.85 * fade).toFixed(3)})`;
      g.lineWidth = 1.6;
      g.shadowColor = `rgba(${c.glacier},${(0.8 * fade).toFixed(3)})`;
      g.shadowBlur = 14;
      g.beginPath();
      g.moveTo(ex, ey);
      for (let x = ex; x <= w + 20; x += 12) g.lineTo(x, ey + Math.sin((x - ex) * 0.008 + t * 0.6) * 4);
      g.stroke();
      g.shadowBlur = 0;
    },
  };
};

const ripples: Factory = () => ({
  draw(f) {
    const { g, w, h, t, p, c, strength } = f;
    const fade = 1 - p * 0.85;
    const cx = w * 0.64;
    const cy = h * 0.52;
    const max = Math.min(w, h) * 0.78;
    const rings = 12;
    g.lineWidth = 1;
    for (let k = 0; k < rings; k++) {
      const r = (t * 26 + (k * max) / rings) % max;
      const a = Math.sin((Math.PI * r) / max) * 0.2 * fade;
      g.strokeStyle = `rgba(${k % 4 === 1 ? c.glacier : c.ink}, ${(a * (k % 4 === 1 ? 1 : strength)).toFixed(3)})`;
      g.beginPath();
      for (let i = 0; i <= 90; i++) {
        const ang = (i / 90) * TWO;
        const rr = r * (1 + 0.03 * Math.sin(ang * 5 + t * 0.7 + k));
        const x = cx + Math.cos(ang) * rr;
        const y = cy + Math.sin(ang) * rr * 0.6;
        if (i === 0) g.moveTo(x, y);
        else g.lineTo(x, y);
      }
      g.stroke();
    }
    g.fillStyle = `rgba(${c.glacier},${(0.8 * fade).toFixed(3)})`;
    g.beginPath();
    g.arc(cx, cy, 3, 0, TWO);
    g.fill();
  },
});

const lattice: Factory = () => {
  interface Cell {
    i: number;
    j: number;
  }
  const S = 68;
  const ROT = -0.32;
  let cells: Cell[] = [];
  return {
    resize(f) {
      const rnd = rng(31);
      cells = [];
      const cols = Math.ceil(f.w / S) + 4;
      const rows = Math.ceil(f.h / S) + 4;
      for (let i = -2; i < cols - 2; i++) for (let j = -2; j < rows - 2; j++) if (rnd() < 0.07) cells.push({ i, j });
    },
    draw(f) {
      const { g, w, h, t, p, c, strength } = f;
      const fade = 1 - p * 0.88;
      const cx = w / 2;
      const cy = h / 2;
      const cos = Math.cos(ROT);
      const sin = Math.sin(ROT);
      const at = (i: number, j: number) => ({ x: cx + (i * cos - j * sin) * S, y: cy + (i * sin + j * cos) * S });
      const span = Math.ceil(Math.hypot(w, h) / S / 2) + 1;

      g.lineWidth = 1;
      g.strokeStyle = `rgba(${c.ink}, ${(0.07 * fade * strength).toFixed(3)})`;
      g.beginPath();
      for (let i = -span; i <= span; i++) {
        const a = at(i, -span);
        const b = at(i, span);
        g.moveTo(a.x, a.y);
        g.lineTo(b.x, b.y);
        const c2 = at(-span, i);
        const d = at(span, i);
        g.moveTo(c2.x, c2.y);
        g.lineTo(d.x, d.y);
      }
      g.stroke();

      for (const cell of cells) {
        const a = at(cell.i, cell.j);
        const b = at(cell.i + 1, cell.j);
        const c2 = at(cell.i + 1, cell.j + 1);
        const d = at(cell.i, cell.j + 1);
        const pulse = 0.5 + 0.5 * Math.sin(t * 0.6 + cell.i * 0.7 + cell.j * 0.4);
        g.fillStyle = `rgba(${c.glacier}, ${(0.05 * pulse * fade).toFixed(3)})`;
        g.beginPath();
        g.moveTo(a.x, a.y);
        g.lineTo(b.x, b.y);
        g.lineTo(c2.x, c2.y);
        g.lineTo(d.x, d.y);
        g.fill();
      }

      // nodes light up as a wave passes and wherever the pointer is
      for (let i = -span; i <= span; i++) {
        for (let j = -span; j <= span; j++) {
          const q = at(i, j);
          if (q.x < -20 || q.x > w + 20 || q.y < -20 || q.y > h + 20) continue;
          const dist = Math.hypot(q.x - cx, q.y - cy);
          const wave = Math.max(0, (Math.sin(dist * 0.011 - t * 1.1) - 0.72) / 0.28);
          const near = f.mx < 0 ? 0 : Math.exp(-(Math.hypot(q.x - f.mx * w, q.y - f.my * h) ** 2) / 40500);
          const glow = Math.max(wave, near) * fade;
          if (glow < 0.04) continue;
          g.fillStyle = `rgba(${c.glacier}, ${(glow * 0.85).toFixed(3)})`;
          g.beginPath();
          g.arc(q.x, q.y, 1.5 + glow * 1.8, 0, TWO);
          g.fill();
          if (near > 0.35) {
            g.strokeStyle = `rgba(${c.glacier}, ${((near - 0.35) * 0.4 * fade).toFixed(3)})`;
            g.beginPath();
            g.arc(q.x, q.y, 9, 0, TWO);
            g.stroke();
          }
        }
      }
    },
  };
};

const dial: Factory = () => ({
  draw(f) {
    const { g, w, h, t, p, c, strength } = f;
    const fade = 1 - p * 0.85;
    const cx = w * 0.68;
    const cy = h * 0.52;
    const R = Math.min(w, h) * 0.4;
    g.lineCap = "round";
    g.lineWidth = 1;
    g.strokeStyle = `rgba(${c.ink}, ${(0.16 * fade * strength).toFixed(3)})`;
    g.beginPath();
    for (let i = 0; i < 120; i++) {
      const a = (i / 120) * TWO - Math.PI / 2;
      const l = i % 10 === 0 ? 14 : i % 5 === 0 ? 9 : 4;
      g.moveTo(cx + Math.cos(a) * (R - l), cy + Math.sin(a) * (R - l));
      g.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
    }
    g.stroke();

    const arcs: [number, number, number, string][] = [
      [0.86, 0.3, 0.18, c.glacier],
      [0.74, 0.52, -0.12, c.aurora],
      [0.62, 0.71, 0.08, c.ice],
    ];
    for (const [ring, share, speed, color] of arcs) {
      const from = t * speed;
      const to = from + TWO * share;
      g.strokeStyle = `rgba(${color}, ${(0.5 * fade).toFixed(3)})`;
      g.lineWidth = 2;
      g.beginPath();
      g.arc(cx, cy, R * ring, from, to);
      g.stroke();
      g.strokeStyle = `rgba(${color}, ${fade.toFixed(3)})`;
      g.lineWidth = 3.5;
      g.beginPath();
      g.arc(cx, cy, R * ring, to - 0.07, to);
      g.stroke();
    }

    const needle = (t * TWO) / 46 - Math.PI / 2;
    g.strokeStyle = `rgba(${c.ink}, ${(0.5 * fade * strength).toFixed(3)})`;
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(cx, cy);
    g.lineTo(cx + Math.cos(needle) * R * 0.5, cy + Math.sin(needle) * R * 0.5);
    g.stroke();
    g.strokeStyle = `rgba(${c.ink}, ${(0.1 * fade * strength).toFixed(3)})`;
    g.beginPath();
    g.arc(cx, cy, R * 0.5, 0, TWO);
    g.stroke();
    g.fillStyle = `rgba(${c.glacier},${(0.9 * fade).toFixed(3)})`;
    g.beginPath();
    g.arc(cx, cy, 3, 0, TWO);
    g.fill();
  },
});

// -- sky -------------------------------------------------------------------------------
const SKY_WIDE = { u0: 0.56, u1: 0.96, v0: 0.28, v1: 0.72 }; // right of the words, inside the canvas's visible band
const SKY_NARROW = { u0: 0.08, u1: 0.92, v0: 0.285, v1: 0.415 }; // a band above the words on a phone

/** Where the sky sits on a canvas of width `w`. The left side stays free for the words. */
export function skyBox(w: number): { u0: number; u1: number; v0: number; v1: number } {
  return w < 640 ? SKY_NARROW : SKY_WIDE;
}

function hash32(text: string): number {
  let h = 2166136261;
  for (const ch of text) {
    h ^= ch.charCodeAt(0);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** A place in the sky for each item, hashed from its id so it is the same on every visit, then pushed
 * apart from the others so no two lights overlap. */
export function skyLights(items: { id: string; source_type: string; attention_score: number }[]): SkyLight[] {
  if (!items.length) return [];
  const scores = items.map((item) => item.attention_score);
  const high = Math.max(...scores);
  const span = Math.max(high - Math.min(...scores), 0.05);
  const lights = items.map((item) => {
    const rnd = rng(hash32(item.id));
    const tone: 0 | 1 | 2 = item.source_type === "paper" ? 0 : item.source_type === "repo" || item.source_type === "model" ? 1 : 2;
    return { id: item.id, x: 0.06 + rnd() * 0.88, y: 0.06 + rnd() * 0.88, weight: 0.45 + (0.55 * (item.attention_score - high + span)) / span, tone };
  });
  // The wide box is nearly square, so one distance serves both axes.
  for (let pass = 0; pass < 80 && lights.length > 1; pass++) {
    let moved = false;
    for (let i = 0; i < lights.length; i++) {
      for (let j = i + 1; j < lights.length; j++) {
        const a = lights[i];
        const b = lights[j];
        let dx = a.x - b.x;
        let dy = a.y - b.y;
        let d = Math.hypot(dx, dy);
        if (d >= 0.2) continue;
        if (d < 1e-4) {
          dx = 0.2;
          dy = 0.05;
          d = Math.hypot(dx, dy);
        }
        const push = (0.2 - d) / 2;
        for (const [light, sign] of [
          [a, 1],
          [b, -1],
        ] as const) {
          light.x = Math.min(0.98, Math.max(0.02, light.x + (dx / d) * push * sign));
          light.y = Math.min(0.98, Math.max(0.02, light.y + (dy / d) * push * sign));
        }
        moved = true;
      }
    }
    if (!moved) break;
  }
  return lights;
}

const easeOut = (value: number) => 1 - Math.pow(1 - value, 3);

/** The fjord under a sky of lights: one light for each item worth reading first, dust for the rest of
 * what arrived. The lights come up from below when the page opens, lean toward the pointer, and answer
 * a click (the scene reports the light under the pointer). */
const sky: Factory = (data) => {
  const ground = fjord();
  const { lights, dust: dustCount } = (data ?? { lights: [], dust: 0 }) as SkyData;
  const rnd = rng(23);
  const dust = Array.from({ length: Math.min(Math.max(dustCount, 0), 120) }, () => ({
    x: rnd(),
    y: rnd(),
    r: 0.8 + rnd() * 1.1,
    a: 0.14 + rnd() * 0.18,
    phase: rnd() * TWO,
    drift: 0.02 + rnd() * 0.05,
  }));
  let box = SKY_WIDE;
  let hovered: number | null = null;
  const place = (x: number, y: number, w: number, h: number) => ({
    x: (box.u0 + x * (box.u1 - box.u0)) * w,
    y: (box.v0 + y * (box.v1 - box.v0)) * h,
  });
  return {
    resize(f) {
      box = skyBox(f.w);
    },
    focus(index) {
      hovered = index;
    },
    hit(x, y, w, h) {
      let best: number | null = null;
      let bestDistance = 22;
      lights.forEach((light, index) => {
        const point = place(light.x, light.y, w, h);
        const distance = Math.hypot(point.x - x, point.y - y);
        if (distance <= bestDistance) {
          best = index;
          bestDistance = distance;
        }
      });
      return best;
    },
    draw(f) {
      ground.draw(f);
      const { g, w, h, t, p, mx, my, c, strength, still } = f;
      const fade = 1 - p * 0.9;
      for (const mote of dust) {
        const bob = still ? 0 : Math.sin(t * 0.25 + mote.phase) * mote.drift;
        const point = place(mote.x, mote.y + bob, w, h);
        g.fillStyle = `rgba(${c.ink}, ${Math.min(1, mote.a * fade * strength).toFixed(3)})`;
        g.beginPath();
        g.arc(point.x, point.y, mote.r, 0, TWO);
        g.fill();
      }
      const rgb = [c.glacier, c.ice, c.aurora];
      const arrived = lights.map((_, index) => (still ? 1 : easeOut(clamp01((t - 0.5 - index * 0.13) / 1.5))));
      // Each light is joined to its nearest neighbour, so the lights read as a map and not as scattered dots.
      g.lineWidth = 0.8;
      lights.forEach((light, index) => {
        let nearest = -1;
        let best = Infinity;
        lights.forEach((other, otherIndex) => {
          if (otherIndex === index) return;
          const distance = Math.hypot(other.x - light.x, other.y - light.y);
          if (distance < best) {
            best = distance;
            nearest = otherIndex;
          }
        });
        if (nearest < 0 || best > 0.6) return;
        const from = place(light.x, light.y, w, h);
        const to = place(lights[nearest].x, lights[nearest].y, w, h);
        const alpha = 0.2 * fade * strength * Math.min(arrived[index], arrived[nearest]);
        if (alpha <= 0.004) return;
        g.strokeStyle = `rgba(${c.glacier}, ${alpha.toFixed(3)})`;
        g.beginPath();
        g.moveTo(from.x, from.y);
        g.lineTo(to.x, to.y);
        g.stroke();
      });
      lights.forEach((light, index) => {
        const base = place(light.x, light.y, w, h);
        const arrive = arrived[index];
        if (arrive <= 0) return;
        let { x } = base;
        let y = base.y + (1 - arrive) * h * 0.16;
        let pull = 0;
        if (mx >= 0) {
          const dx = mx * w - x;
          const dy = my * h - y;
          pull = Math.exp(-(dx * dx + dy * dy) / (h * h * 0.012));
          x += dx * pull * 0.12;
          y += dy * pull * 0.12;
        }
        const on = hovered === index ? 1 : 0;
        const r = (3.2 + 4.2 * light.weight) * (1 + 0.28 * on);
        const breathe = still ? 1 : 0.86 + 0.14 * Math.sin(t * 0.9 + index * 1.7);
        const alpha = Math.min(1, arrive * fade * breathe * (0.8 + 0.2 * pull + 0.2 * on) * strength);
        const glow = g.createRadialGradient(x, y, 0, x, y, r * 6);
        glow.addColorStop(0, `rgba(${rgb[light.tone]}, ${(0.42 * alpha).toFixed(3)})`);
        glow.addColorStop(1, `rgba(${rgb[light.tone]}, 0)`);
        g.fillStyle = glow;
        g.beginPath();
        g.arc(x, y, r * 6, 0, TWO);
        g.fill();
        g.fillStyle = `rgba(${rgb[light.tone]}, ${(0.95 * alpha).toFixed(3)})`;
        g.beginPath();
        g.arc(x, y, r, 0, TWO);
        g.fill();
        g.fillStyle = `rgba(255, 255, 255, ${(0.5 * alpha).toFixed(3)})`;
        g.beginPath();
        g.arc(x - r * 0.25, y - r * 0.25, r * 0.4, 0, TWO);
        g.fill();
        g.strokeStyle = `rgba(${rgb[light.tone]}, ${(0.55 * alpha).toFixed(3)})`;
        g.lineWidth = 1;
        g.beginPath();
        g.arc(x, y, r + 5.5 + (still ? 0 : Math.sin(t * 1.3 + index) * 0.8) + on * 3, 0, TWO);
        g.stroke();
      });
    },
  };
};

const lamina: Factory = () => {
  const rnd = rng(29);
  // a stack of 16:9 pages from near to far; the nearest is the one being made
  const plates = Array.from({ length: 6 }, (_, index) => ({
    u: 0.63 + (rnd() - 0.5) * 0.06,
    v: 0.47 + index * 0.072 + (rnd() - 0.5) * 0.02,
    w: 0.46 - index * 0.026,
    lift: 0.12 + index * 0.008, // how much higher the right edge sits than the left
    tone: (["glacier", "ice", "ink", "aurora", "ice", "glacier"] as const)[index],
    phase: rnd() * TWO,
  }));
  const rule = (f: Frame, x0: number, y0: number, x1: number, y1: number, rgb: string, alpha: number, width: number) => {
    f.g.strokeStyle = `rgba(${rgb}, ${Math.max(0, alpha).toFixed(3)})`;
    f.g.lineWidth = width;
    f.g.beginPath();
    f.g.moveTo(x0, y0);
    f.g.lineTo(x1, y1);
    f.g.stroke();
  };
  return {
    draw(f) {
      const { g, w, h, t, p, mx, my, c, strength, still } = f;
      const fade = 1 - p * 0.9;
      for (let i = plates.length - 1; i >= 0; i--) {
        const plate = plates[i];
        const near = 1 - i / (plates.length - 1); // 1 nearest, 0 farthest
        const breathe = still ? 0 : Math.sin(t * 0.32 + plate.phase) * 0.01;
        // the nearer a page, the more it follows the pointer: the difference is the depth
        const cx = (plate.u + breathe + (mx < 0 ? 0 : (mx - 0.5) * 0.06 * near)) * w;
        const cy = (plate.v - breathe + p * (0.06 + 0.12 * (1 - near)) + (my < 0 ? 0 : (my - 0.5) * 0.035 * near)) * h;
        const pw = plate.w * w * (1 + p * 0.06);
        const ph = pw * 0.5625;
        const lift = pw * plate.lift;
        const alpha = (0.14 + 0.46 * near) * fade * strength;
        const rgb = c[plate.tone];
        g.beginPath();
        g.moveTo(cx - pw / 2, cy + ph / 2);
        g.lineTo(cx + pw / 2, cy + ph / 2 - lift);
        g.lineTo(cx + pw / 2, cy - ph / 2 - lift);
        g.lineTo(cx - pw / 2, cy - ph / 2);
        g.closePath();
        g.fillStyle = `rgba(${c.ink}, ${(alpha * 0.05).toFixed(3)})`;
        g.fill();
        g.strokeStyle = `rgba(${rgb}, ${alpha.toFixed(3)})`;
        g.lineWidth = 0.7 + near * 0.9;
        g.stroke();
        if (i >= 2) continue;
        // what a page carries: a title and a few lines; the nearest one also a chart
        const left = cx - pw * 0.42;
        const top = cy - ph * 0.27;
        const slant = (length: number) => -length * (lift / pw); // a line this long rises this much
        const title = pw * (0.34 - i * 0.06);
        rule(f, left, top, left + title, top + slant(title), c.glacier, alpha * (0.9 - i * 0.3), 1.6);
        for (let k = 0; k < 3; k++) {
          const y = cy - ph * 0.05 + k * ph * 0.15;
          const length = pw * (0.3 - k * 0.05 - i * 0.08);
          rule(f, left, y, left + length, y + slant(length), c.ink, alpha * 0.42, 1);
        }
        if (i !== 0) continue;
        for (let k = 0; k < 3; k++) {
          const x = cx + pw * 0.06 + k * pw * 0.08;
          const base = cy + ph * 0.24 + slant(x - left);
          rule(f, x, base, x, base - ph * (0.12 + k * 0.07), c.ice, alpha * 0.8, pw * 0.03);
        }
      }
    },
  };
};

const PAINTERS: Record<SceneKind, Factory> = { fjord, sky, radar, roots, threads, ripples, lattice, dial, lamina };

/**
 * The scene fills its hero. It only draws while that hero is on screen, and fades as the hero scrolls away.
 * A painter that answers `hit` (the sky) reports the light under the pointer and the click on it.
 */
export function Scene({
  kind,
  data,
  onHover,
  onPick,
}: {
  kind: SceneKind;
  data?: unknown;
  onHover?: (index: number | null) => void;
  onPick?: (index: number) => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const theme = useApp().theme;
  const reduce = useReducedMotion();
  const hoverCallback = useRef(onHover);
  const pickCallback = useRef(onPick);
  hoverCallback.current = onHover;
  pickCallback.current = onPick;

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const g = canvas.getContext("2d");
    if (!g) return;
    const hero = canvas.closest<HTMLElement>(".phero");
    const painter = PAINTERS[kind](data);
    let hovered: number | null = null;
    const styles = getComputedStyle(document.documentElement);
    const read = (name: string) => styles.getPropertyValue(name).trim();
    const c: Colors = { ink: read("--rgb-ink"), glacier: read("--rgb-glacier"), aurora: read("--rgb-aurora"), ice: read("--rgb-ice") };
    const strength = document.documentElement.dataset.theme === "dark" ? 1.6 : 1;
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    let w = 0;
    let h = 0;
    let frame = 0;
    let running = false;
    let visible = true;
    let progress = 0;
    const started = performance.now();
    const mouse = { x: -1, y: -1 };

    const paint = (now: number) => {
      frame = 0;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      painter.draw({ g, w, h, t: (now - started) / 1000, p: progress, mx: mouse.x, my: mouse.y, c, strength, still: !!reduce });
      if (running && !reduce) frame = requestAnimationFrame(paint);
    };
    const kick = () => {
      if (!frame) frame = requestAnimationFrame(paint);
    };
    const sync = () => {
      running = !reduce && !document.hidden && visible;
      if (!running) {
        cancelAnimationFrame(frame);
        frame = 0;
      } else kick();
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      w = Math.max(1, Math.round(rect.width));
      h = Math.max(1, Math.round(rect.height));
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      painter.resize?.({ g, w, h, t: 0, p: progress, mx: -1, my: -1, c, strength, still: !!reduce });
      kick();
    };
    const onScroll = () => {
      progress = hero ? clamp01(window.scrollY / Math.max(hero.offsetHeight, 1)) : 0;
      if (running) kick();
    };
    const onMove = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      mouse.x = (event.clientX - rect.left) / rect.width;
      mouse.y = (event.clientY - rect.top) / rect.height;
      if (!painter.hit) return;
      const found = painter.hit(event.clientX - rect.left, event.clientY - rect.top, w, h);
      if (found === hovered) return;
      hovered = found;
      painter.focus?.(found);
      canvas.style.cursor = found === null ? "" : "pointer";
      hoverCallback.current?.(found);
      kick();
    };
    const onLeave = () => {
      mouse.x = -1;
      mouse.y = -1;
      if (hovered === null) return;
      hovered = null;
      painter.focus?.(null);
      canvas.style.cursor = "";
      hoverCallback.current?.(null);
      kick();
    };
    // A click opens the light it lands on, unless it lands on the words or a control.
    const onClick = (event: MouseEvent) => {
      if (!painter.hit || !pickCallback.current) return;
      if (event.target instanceof Element && event.target.closest("button, a, input, .phero-title, .phero-line, .phero-kicker, .phero-en")) return;
      const rect = canvas.getBoundingClientRect();
      const found = painter.hit(event.clientX - rect.left, event.clientY - rect.top, w, h);
      if (found !== null) pickCallback.current(found);
    };
    const onVisibility = () => sync();
    const observer = new IntersectionObserver(
      ([entry]) => {
        visible = entry.isIntersecting;
        sync();
      },
      { threshold: 0.02 },
    );

    resize();
    onScroll();
    observer.observe(canvas);
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("resize", resize);
    window.addEventListener("scroll", onScroll, { passive: true });
    (hero ?? canvas).addEventListener("pointermove", onMove, { passive: true });
    (hero ?? canvas).addEventListener("pointerleave", onLeave);
    (hero ?? canvas).addEventListener("click", onClick);

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("resize", resize);
      window.removeEventListener("scroll", onScroll);
      (hero ?? canvas).removeEventListener("pointermove", onMove);
      (hero ?? canvas).removeEventListener("pointerleave", onLeave);
      (hero ?? canvas).removeEventListener("click", onClick);
    };
  }, [kind, theme, reduce, data]);

  return <canvas ref={ref} className="scene" aria-hidden="true" />;
}
