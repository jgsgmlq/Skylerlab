import { useLayoutEffect, useRef } from "react";

import { prefersReducedMotion, revealRange, ScrollTrigger } from "../lib/gsap";

/** A run of text in one ink: 0 is the first marked phrase, 1 the second, 2 the rest of the sentence. */
type Segment = readonly [text: string, ink: 0 | 1 | 2];

/** A phrase of a sentence that takes one of the two colours; the rest of the sentence is the page's own text colour. */
type Mark = readonly [text: string, ink: 0 | 1];

/** The home page's sentence: the two measures, then what the page promises about them. */
const HOME_LINES: readonly Segment[][] = [
  [
    ["技术意义", 0],
    ["与", 2],
    ["社区关注", 1],
    ["，", 2],
  ],
  [
    ["始终分开呈现", 2],
    ["。", 2],
  ],
];
/** On a phone the three parts take a line each. */
const HOME_LINES_ON_A_PHONE: readonly Segment[][] = [[HOME_LINES[0][0], HOME_LINES[0][1]], [HOME_LINES[0][2], HOME_LINES[0][3]], ...HOME_LINES.slice(1)];

/** The slides page's sentence, broken by hand: a clause to a line. */
const SLIDES_LINES: readonly (readonly Segment[])[] = [
  [
    ["页面上的", 2],
    ["每个数字", 0],
    ["都要在", 2],
  ],
  [
    ["资料里", 1],
    ["找得到；", 2],
    ["对不上的，", 2],
  ],
  [["会在这一页上标出来。", 2]],
];

/** The sentence as one segment per character, with its marked phrases in their inks. */
function marked(text: string, marks: readonly Mark[]): readonly Segment[] {
  const hits = marks.map(([phrase, ink]) => {
    const at = text.indexOf(phrase);
    return at < 0 ? null : { at, end: at + phrase.length, ink };
  });
  return Array.from(text).map((ch, i): Segment => [ch, hits.find((h) => h && i >= h.at && i < h.end)?.ink ?? 2]);
}

/**
 * One stain: its centre, as a share of the sentence's width from its first character and of the lines' height
 * from the top of the first line, then its two radii in em, its colour and its strength.
 */
type Stain = readonly [x: number, y: number, rx: number, ry: number, colour: 0 | 1 | 2 | 3, strength: number];

export interface Figure {
  /** The sentence, broken into lines that fit the column. */
  readonly text: string;
  readonly marks?: readonly Mark[];
  /** In place of `text`, when the breaks are chosen by hand (and on a phone, unless `wrapOnAPhone`). */
  readonly lines?: readonly (readonly Segment[])[];
  readonly linesOnAPhone?: readonly (readonly Segment[])[];
  /** The hand-made breaks are for a wide screen; a phone breaks the sentence by its width. */
  readonly wrapOnAPhone?: boolean;
  /**
   * Two groups of stains, each breathing on its own. Each fades out before the block's own edges, even at the
   * fullest breath (five parts in a hundred), so nothing may reach above -2.3em or below 4.2em from the top of
   * the first line: the block's paddings end there.
   */
  readonly stains: readonly (readonly Stain[])[];
  /** The CSS colours of the two marked phrases and of the rest of the sentence. */
  readonly inks: readonly [string, string, string];
  /** The sentence's size as a share of the usual one, for a sentence too long to break well at full size. */
  readonly size?: number;
  /** What one dot is drawn as: a round dot, a diamond or a short stroke. */
  readonly shape: 0 | 1 | 2;
  /** Where the dots wait before their turn comes, in em from their place in the sentence. */
  readonly drift: readonly [number, number];
}

/**
 * Every page's sentence has its own figure, so a reader who has seen one knows the others are not the same
 * block again: a different shape of wash, other inks, another kind of dot.
 */
export const FIGURES = {
  home: {
    text: HOME_LINES.flat().map(([text]) => text).join(""),
    lines: HOME_LINES,
    linesOnAPhone: HOME_LINES_ON_A_PHONE,
    stains: [
      [
        [0.14, 0.46, 3.6, 2.6, 0, 0.58],
        [0.04, 0.23, 3.0, 2.0, 0, 1],
        [0.34, 1.04, 3.6, 1.5, 2, 1],
      ],
      [
        [0.72, 0.5, 3.6, 2.4, 0, 1],
        [1.1, 0.85, 3.2, 2.2, 1, 1],
        [0.59, -0.35, 3.4, 1.3, 1, 1],
        [0.97, 1.19, 4.0, 1.2, 2, 1],
      ],
    ],
    inks: ["--glacier", "--pop", "--text"],
    shape: 0,
    drift: [-0.9, 0],
  },
  /** two things done at once, lying side by side: a long flat drift that runs to the right */
  library: {
    text: "重复内容已合并，相关条目自动关联。",
    marks: [["重复内容", 0], ["相关条目", 1]],
    stains: [
      [
        [0.2, 0.4, 3.8, 1.5, 1, 1],
        [0.5, 0.75, 4.2, 1.3, 0, 1],
      ],
      [
        [0.8, 0.5, 3.6, 1.4, 1, 1],
        [1.0, 0.9, 3.2, 1.2, 2, 0.8],
      ],
    ],
    inks: ["--ice", "--glacier", "--text"],
    shape: 1,
    drift: [1.2, 0],
  },
  /** a reply standing on its sources: three thin layers, one under another */
  tutor: {
    text: "回答以已收录的原始材料为依据。",
    marks: [["原始材料", 0]],
    stains: [
      [
        [0.4, 0.25, 4.4, 1.0, 0, 0.8],
        [0.7, 0.75, 4.6, 0.9, 2, 0.9],
      ],
      [
        [0.5, 1.1, 4.8, 0.8, 1, 1],
        [0.2, -0.05, 3.4, 0.8, 0, 0.6],
      ],
    ],
    inks: ["--glacier", "--ice", "--text"],
    shape: 2,
    drift: [0, 0.8],
  },
  /** a claim traced back to what was found: a diagonal rising to the right */
  research: {
    text: "引用对不上检索记录的，会在文中标出来。",
    marks: [["检索记录", 0], ["文中标出来", 1]],
    stains: [
      [
        [0.05, 1.0, 2.6, 1.4, 3, 0.7],
        [0.35, 0.6, 2.8, 1.5, 1, 1],
      ],
      [
        [0.6, 0.3, 2.8, 1.5, 0, 1],
        [0.95, 0.05, 2.6, 1.4, 1, 0.9],
      ],
    ],
    inks: ["--pop", "--ice", "--text"],
    shape: 0,
    drift: [-1.2, -0.8],
  },
  /** one person at the centre: a halo round the sentence, lighter where the sentence is */
  preferences: {
    text: "系统只为你一个人服务，没有账号和权限。",
    marks: [["只为你一个人", 0], ["没有账号和权限", 1]],
    stains: [
      [
        [0.05, 0.5, 2.4, 2.4, 0, 1],
        [0.95, 0.5, 2.4, 2.4, 3, 1],
      ],
      [
        [0.5, -0.3, 3.6, 1.5, 1, 1],
        [0.5, 1.15, 3.6, 1.2, 0, 1],
      ],
    ],
    inks: ["--ice", "--pop", "--text"],
    shape: 1,
    drift: [0.9, -0.6],
  },
  /** pages laid one over another: three sheets that overlap */
  slides: {
    text: "页面上的每个数字都要在资料里找得到；对不上的，会在这一页上标出来。",
    lines: SLIDES_LINES,
    wrapOnAPhone: true,
    stains: [
      [
        [0.15, 0.3, 3.2, 1.6, 0, 1],
        [0.5, 0.6, 3.6, 1.7, 2, 1],
      ],
      [
        [0.85, 0.35, 3.0, 1.5, 1, 1],
        [0.7, 1.05, 3.8, 1.1, 3, 0.8],
        [0.3, 1.0, 3.0, 1.0, 0, 0.8],
      ],
    ],
    size: 0.72,
    inks: ["--pop", "--glacier", "--text"],
    shape: 2,
    drift: [0, 1.0],
  },
} satisfies Record<string, Figure>;

interface Wash {
  image: HTMLCanvasElement;
  left: number;
  top: number;
  width: number;
  height: number;
}

interface Dots {
  n: number;
  tx: Float32Array;
  ty: Float32Array;
  ox: Float32Array;
  oy: Float32Array;
  x: Float32Array;
  y: Float32Array;
  /** The scroll progress, from 0 to 1, at which a dot leaves its scattered place: in reading order, line by line. */
  at: Float32Array;
  /** How quickly a dot settles, per second. */
  rate: Float32Array;
  phase: Float32Array;
  speed: Float32Array;
  radius: Float32Array;
  on: Float32Array;
  alpha: Float32Array;
  /** Alpha in five steps, so dots of one ink are filled in five paths instead of one each. */
  step: Uint8Array;
  ink: Uint8Array;
}

const TAU = Math.PI * 2;
const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
const smooth = (value: number, from: number, to: number) => {
  const t = clamp((value - from) / (to - from), 0, 1);
  return t * t * (3 - 2 * t);
};
/** A generator that gives the same row of numbers for the same seed, so the dots keep their places from one visit to the next. */
function seeded(seed: number): () => number {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** No line may open with one of these: each closes the clause before it. */
const NO_START = "，。；：、！？）》」』";
/** No line may end with one of these: each opens the clause after it. */
const NO_END = "（《「『";

/** What a line is glad to end with: the mark that closes a clause. */
const CLAUSE_END = "，；：、";
const TIE = 40;
const BONUS = 2;
/** What one line more than the fewest costs. */
const EXTRA_LINE = 1.5;

/**
 * A sentence's characters, broken into the fewest lines that fit `max`, or one more when that lines the breaks
 * up with the clauses. A break after a clause's mark is worth more than even lines; a marked phrase is never
 * split, no line opens with a closing mark or with one character before one, is left on a single character or
 * ends on an opening one. Each of these costs a break something and gives way when nothing else fits.
 */
function wrap(units: readonly Segment[], widths: readonly number[], max: number): readonly (readonly Segment[])[] {
  const n = units.length;
  if (n === 0) return [];
  const fewest = Math.max(1, Math.ceil(widths.reduce((sum, w) => sum + w, 0) / max - 1e-6));
  const count = Math.min(n, fewest + 1);
  /** How wide the characters from `a` up to `b` are. */
  const width = (a: number, b: number) => widths.slice(a, b).reduce((sum, w) => sum + w, 0);
  // The least cost of setting the first `b` characters on `k` lines, and where that line starts.
  // `k` runs from the fewest lines to one more; the best of those wins below, each extra line costing its part.
  const best: number[][] = Array.from({ length: count + 1 }, () => new Array<number>(n + 1).fill(Infinity));
  const from: number[][] = Array.from({ length: count + 1 }, () => new Array<number>(n + 1).fill(-1));
  // The part of that cost that comes from a break's wishes (not from a line's slack): whether it broke anything.
  const harm: number[][] = Array.from({ length: count + 1 }, () => new Array<number>(n + 1).fill(Infinity));
  // How many of the breaks fall after a clause's mark.
  const clauses: number[][] = Array.from({ length: count + 1 }, () => new Array<number>(n + 1).fill(0));
  best[0][0] = 0;
  harm[0][0] = 0;
  for (let k = 1; k <= count; k++) {
    for (let b = k; b <= n; b++) {
      for (let a = k - 1; a < b; a++) {
        if (best[k - 1][a] === Infinity) continue;
        const w = width(a, b);
        if (w > max + 0.5) continue;
        let wish = 0;
        if (b - a === 1 && n > 2) wish += 4;
        if (b < n && NO_START.includes(units[b][0])) wish += TIE;
        if (NO_END.includes(units[b - 1][0])) wish += TIE;
        // a line must not open with a clause of one character
        if (b + 1 < n && CLAUSE_END.includes(units[b + 1][0])) wish += TIE;
        if (b < n && units[b][1] !== 2 && units[b][1] === units[b - 1][1]) wish += TIE;
        if (b < n && CLAUSE_END.includes(units[b - 1][0])) wish -= BONUS;
        const cost = best[k - 1][a] + Math.pow(max - w, 2) + wish * max * max;
        if (cost < best[k][b]) {
          best[k][b] = cost;
          harm[k][b] = (harm[k - 1][a] ?? 0) + wish;
          clauses[k][b] = clauses[k - 1][a] + (b < n && CLAUSE_END.includes(units[b - 1][0]) ? 1 : 0);
          from[k][b] = a;
        }
      }
    }
  }
  let rest = fewest;
  // one line more is worth it only when the fewest lines broke something, or it lines up more breaks with the clauses
  const lines = best[fewest][n] === Infinity || harm[fewest][n] > 0 || clauses[count][n] > clauses[fewest][n];
  if (lines && best[count][n] !== Infinity && best[count][n] < best[fewest][n] + EXTRA_LINE * max * max) rest = count;
  if (best[rest][n] === Infinity) return [units];
  const out: (readonly Segment[])[] = [];
  for (let k = rest, b = n; k > 0; k--) {
    const a = from[k][b];
    out.unshift(units.slice(a, b));
    b = a;
  }
  return out;
}

/**
 * A page's sentence as dots over a wash, instead of type on a band.
 *
 * The wash is a few translucent stains in the page's own colours, with a faint edge where their colour settled
 * and a paper grain over them. It spreads from the left as the block climbs the viewport, and then it breathes.
 * The dots are sampled from the sentence in the sans-serif face, so no typeface is shown: they gather in reading
 * order, each at its own speed, and scatter again when the reader scrolls back. The sentence itself stays in the
 * page as plain text for assistive technology, and the note under it is ordinary text resolved by the same
 * scroll position.
 */
export function Stardust({ figure }: { figure: Figure }) {
  const ref = useRef<HTMLCanvasElement>(null);

  // Before first paint, so the note is never seen and then hidden when the block starts inside the viewport.
  useLayoutEffect(() => {
    const canvas = ref.current;
    const host = canvas?.parentElement;
    if (!canvas || !host) return;
    const ctx = canvas.getContext("2d");
    const veil = document.createElement("canvas");
    const veilCtx = veil.getContext("2d");
    if (!ctx || !veilCtx) return;
    const still = prefersReducedMotion();
    const phone = window.matchMedia("(max-width: 640px)");
    const note = host.querySelector<HTMLElement>(".interlude-note");
    const lines: readonly (readonly Segment[])[] = figure.lines && !(phone.matches && figure.wrapOnAPhone) ? figure.lines : [marked(figure.text, figure.marks ?? [])];

    const probe = document.createElement("i");
    probe.style.cssText = "position:absolute;visibility:hidden";
    host.appendChild(probe);
    /** A length token resolved to pixels, as `clamp()` and `vw` are not resolved in a custom property's own value. */
    const pixels = (name: string) => {
      probe.style.width = `var(${name})`;
      return parseFloat(getComputedStyle(probe).width) || 0;
    };
    const token = (name: string) => getComputedStyle(host).getPropertyValue(name).trim();

    let width = 0;
    let height = 0;
    let dpr = 1;
    let em = 0;
    let gap = 0;
    let left = 0;
    let top = 0;
    let dots: Dots | null = null;
    let washes: Wash[] = [];
    let inks: readonly string[] = ["", "", ""];
    /** How wide the widest line of the sentence is, and how many lines it took. */
    let widest = 0;
    let count = 1;
    /** The block's size at the last measure, so a report of the same size is not a change. */
    let measured: [number, number] = [0, 0];
    let progress = still ? 1 : 0;
    let frame = 0;
    let last = 0;
    let near = false;
    const clock = performance.now();
    const glare = { x: 0, y: 0 };
    const pointer = { x: 0, y: 0 };

    /** Reads the sentence off screen and keeps one dot per `gap` pixels of its ink. */
    const sample = (lines: readonly (readonly Segment[])[], font: string) => {
      const off = document.createElement("canvas");
      const c = off.getContext("2d", { willReadFrequently: true });
      if (!c) return;
      const pad = Math.ceil(em * 0.4);
      const track = em * 0.05;
      const keys = ["rgb(255,0,0)", "rgb(0,255,0)", "rgb(0,0,255)"];
      const found: [x: number, y: number, weight: number, ink: number, line: number, place: number][] = [];
      c.font = `500 ${em.toFixed(2)}px ${font}`;
      const broken = figure.lines && !(phone.matches && figure.wrapOnAPhone)
        ? phone.matches
          ? figure.linesOnAPhone ?? figure.lines
          : figure.lines
        : wrap(lines.flat(), Array.from(lines.flat(), ([ch]) => c.measureText(ch).width + track), width - left * 2);
      let reach = 1;
      for (const [li, line] of broken.entries()) {
        const w = Math.ceil(width - left * 2 + pad * 2);
        const h = Math.ceil(em * 1.25 + pad * 2);
        off.width = w;
        off.height = h;
        c.clearRect(0, 0, w, h);
        // sizing the canvas resets the context, so the face is set again for every line
        c.font = `500 ${em.toFixed(2)}px ${font}`;
        c.textBaseline = "alphabetic";
        let x = pad;
        for (const [text, ink] of line) {
          c.fillStyle = keys[ink];
          for (const ch of text) {
            c.fillText(ch, x, pad + em * 0.9);
            x += c.measureText(ch).width + track;
          }
        }
        reach = x - pad - track;
        widest = Math.max(widest, reach);
        const data = c.getImageData(0, 0, w, h).data;
        for (let y = gap * 0.5; y < h; y += gap) {
          for (let xx = gap * 0.5; xx < w; xx += gap) {
            const i = ((y | 0) * w + (xx | 0)) * 4;
            if (data[i + 3] < 80) continue;
            const [r, g, b] = [data[i], data[i + 1], data[i + 2]];
            found.push([left + xx - pad, top + li * em * 1.3 + y - pad, data[i + 3] / 255, r > g && r > b ? 0 : g > b ? 1 : 2, li, clamp((xx - pad) / reach, 0, 1)]);
          }
        }
      }
      count = broken.length;
      const n = found.length;
      const d: Dots = {
        n,
        tx: new Float32Array(n), ty: new Float32Array(n), ox: new Float32Array(n), oy: new Float32Array(n),
        x: new Float32Array(n), y: new Float32Array(n), at: new Float32Array(n), rate: new Float32Array(n), phase: new Float32Array(n),
        speed: new Float32Array(n), radius: new Float32Array(n), on: new Float32Array(n), alpha: new Float32Array(n),
        step: new Uint8Array(n), ink: new Uint8Array(n),
      };
      const random = seeded(77);
      for (let i = 0; i < n; i++) {
        const [tx, ty, weight, ink, li, place] = found[i];
        const angle = random() * TAU;
        const reach = em * (1.2 + 3.4 * Math.pow(random(), 1.4));
        d.tx[i] = tx + (random() - 0.5) * gap * 0.36;
        d.ty[i] = ty + (random() - 0.5) * gap * 0.36;
        d.ox[i] = d.tx[i] + Math.cos(angle) * reach + em * figure.drift[0];
        d.oy[i] = d.ty[i] + Math.sin(angle) * reach * 0.55 + em * figure.drift[1];
        d.x[i] = d.ox[i];
        d.y[i] = d.oy[i];
        d.at[i] = clamp(0.14 + 0.72 * ((li + place) / count) + (random() - 0.5) * 0.09, 0.05, 0.92);
        d.rate[i] = 3.2 + 5.6 * random();
        d.phase[i] = random() * TAU;
        d.speed[i] = 0.7 + 1.3 * random();
        d.radius[i] = gap * 0.46 * (0.8 + 0.2 * weight) * (0.86 + 0.28 * random());
        d.ink[i] = ink;
      }
      dots = d;
    };

    /** Paints the stains into two small images, one per group, so each can breathe on its own. */
    const stain = () => {
      // Each of the page's three washes, as strong as a stain needs it to be.
      const colours = ["--wash-1", "--wash-2", "--wash-3", "--wash-4"].map((name, index) => {
        const [r, g, b, a] = token(name).match(/[\d.]+/g) ?? [];
        return [Number(r), Number(g), Number(b), (Number(a) || 0) * [2.4, 1.77, 2.9, 2.9][index]];
      });
      const random = seeded(5);
      // The stains are placed from the sentence: its width across, its lines down.
      const span = Math.max(widest, 9 * em);
      const groups = figure.stains.map((group) =>
        group.map(([x, y, rx, ry, colour, strength]) => ({ x: left + x * span, y: top + y * count * em * 1.3, rx: rx * em, ry: ry * em, rgba: colours[colour], strength })),
      );
      const bounds = groups.flat().reduce((box, s) => ({ left: Math.min(box.left, s.x - s.rx), top: Math.min(box.top, s.y - s.ry), right: Math.max(box.right, s.x + s.rx), bottom: Math.max(box.bottom, s.y + s.ry) }), { left: Infinity, top: Infinity, right: 0, bottom: 0 });
      const scale = 1 / 5;
      const w = Math.max(2, Math.ceil((bounds.right - bounds.left) * scale));
      const h = Math.max(2, Math.ceil((bounds.bottom - bounds.top) * scale));
      /** A field of unequal cells, lighter in places, that thins the stain like paper does. */
      const grain = (cells: number, least: number) => {
        const image = document.createElement("canvas");
        image.width = Math.max(2, Math.ceil(w / cells));
        image.height = Math.max(2, Math.ceil(h / cells));
        const g = image.getContext("2d");
        if (!g) return image;
        const field = g.createImageData(image.width, image.height);
        for (let i = 0; i < field.data.length; i += 4) {
          field.data[i] = field.data[i + 1] = field.data[i + 2] = 255;
          field.data[i + 3] = Math.round(255 * (least + (1 - least) * random()));
        }
        g.putImageData(field, 0, 0);
        return image;
      };
      const coarse = grain(10, 0.7);
      const fine = grain(3, 0.84);
      washes = groups.map((group) => {
        const image = document.createElement("canvas");
        image.width = w;
        image.height = h;
        const g = image.getContext("2d");
        if (!g) return { image, left: bounds.left, top: bounds.top, width: w * 5, height: h * 5 };
        g.translate(-bounds.left * scale, -bounds.top * scale);
        g.scale(scale, scale);
        for (const s of group) {
          const reach = Math.max(s.rx, s.ry);
          const [r, gg, b, a] = s.rgba;
          const at = (share: number) => `rgba(${r}, ${gg}, ${b}, ${clamp(a * s.strength * share, 0, 1).toFixed(3)})`;
          g.save();
          g.translate(s.x, s.y);
          g.scale(s.rx / reach, s.ry / reach);
          g.translate(-s.x, -s.y);
          const grd = g.createRadialGradient(s.x, s.y, 0, s.x, s.y, reach);
          grd.addColorStop(0, at(0.6));
          grd.addColorStop(0.4, at(0.66));
          grd.addColorStop(0.64, at(0.94));
          grd.addColorStop(0.8, at(0.5));
          grd.addColorStop(1, at(0));
          g.fillStyle = grd;
          g.fillRect(s.x - reach, s.y - reach, reach * 2, reach * 2);
          g.restore();
        }
        g.setTransform(1, 0, 0, 1, 0, 0);
        g.globalCompositeOperation = "destination-in";
        g.drawImage(coarse, 0, 0, w, h);
        g.drawImage(fine, 0, 0, w, h);
        return { image, left: bounds.left, top: bounds.top, width: w * 5, height: h * 5 };
      });
    };

    /** Gives both canvases the block's size for its device, once at the start of a measure and once at its end. */
    const fit = () => {
      width = host.clientWidth;
      height = host.clientHeight;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      veil.width = canvas.width;
      veil.height = canvas.height;
    };

    const measure = () => {
      const style = getComputedStyle(host);
      width = host.clientWidth;
      height = host.clientHeight;
      fit();
      if (figure.size) host.style.setProperty("--em", `calc(${figure.size} * ${phone.matches ? "clamp(30px, 11vw, 52px)" : "clamp(36px, 5.6vw, 96px)"})`);
      em = parseFloat(style.fontSize);
      gap = clamp(em * 0.034, 1.5, 2.8);
      const gutter = pixels("--gutter");
      left = Math.max(gutter, (width - pixels("--wrap")) / 2 + gutter);
      top = parseFloat(style.paddingTop);
      inks = figure.inks.map(token);
      sample(phone.matches && !figure.wrapOnAPhone ? (figure.linesOnAPhone ?? lines) : lines, style.fontFamily);
      stain();
      // the note sits under as many lines of dots as the sentence took here
      host.style.setProperty("--lines", String(count));
      // the block's height depends on the sentence's lines and size, so it is sized and read again now
      fit();
      measured = [host.clientWidth, host.clientHeight];
    };

    const paintNote = (value: number) => {
      if (!note) return;
      const s = smooth(value, 0.74, 0.95);
      note.style.opacity = s.toFixed(3);
      note.style.transform = s < 1 ? `translateY(${((1 - s) * 12).toFixed(2)}px)` : "none";
      note.style.filter = s < 1 ? `blur(${((1 - s) * 5).toFixed(2)}px)` : "none";
    };

    const request = () => {
      if (!frame && near) frame = requestAnimationFrame(paint);
    };
    const setProgress = (value: number) => {
      if (value === progress) return;
      progress = value;
      paintNote(value);
      request();
    };

    const layer = (g: CanvasRenderingContext2D, wash: Wash, grow: number, dx: number, dy: number, alpha: number) => {
      const w = wash.width * grow;
      const h = wash.height * grow;
      g.globalAlpha = clamp(alpha, 0, 1);
      g.drawImage(wash.image, wash.left + (wash.width - w) / 2 + dx, wash.top + (wash.height - h) / 2 + dy, w, h);
    };

    const paint = (now: number) => {
      frame = 0;
      const dt = last ? Math.min(0.05, (now - last) / 1000) : 0.016;
      last = now;
      const time = (now - clock) / 1000;
      // The glare's position, as the cursor's own, for a little parallax between the two groups of stains.
      const mx = parseFloat(host.style.getPropertyValue("--mx"));
      const my = parseFloat(host.style.getPropertyValue("--my"));
      if (!Number.isNaN(mx) && !Number.isNaN(my)) {
        glare.x = clamp(mx / width - 0.5, -0.5, 0.5) * 2;
        glare.y = clamp(my / height - 0.5, -0.5, 0.5) * 2;
      }
      pointer.x += (glare.x - pointer.x) * (still ? 1 : 1 - Math.exp(-7 * dt));
      pointer.y += (glare.y - pointer.y) * (still ? 1 : 1 - Math.exp(-7 * dt));

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const spread = smooth(progress, 0, 0.42);
      if (spread > 0.003 && washes.length >= 2) {
        const breathA = still ? 0 : Math.sin(time * 0.571);
        const breathB = still ? 0 : Math.sin(time * 0.465 + 1.2);
        // While the wash spreads, it ends at a front that moves to the right, and the front is soft.
        const wipe = still ? 1 : smooth(progress, 0.02, 0.6);
        const front = (washes[0]?.left ?? 0) + width * 1.4 * wipe;
        const g = front < width + width * 0.26 ? veilCtx : ctx;
        if (g !== ctx) {
          g.setTransform(dpr, 0, 0, dpr, 0, 0);
          g.clearRect(0, 0, width, height);
        }
        layer(g, washes[0], 1 + 0.035 * breathA, -pointer.x * 8, -pointer.y * 4, spread * (0.92 + 0.08 * breathA));
        layer(g, washes[1], 1 + 0.05 * breathB, 7 * breathB - pointer.x * 18, -3 * breathB - pointer.y * 9, spread * (0.82 + 0.18 * breathB));
        g.globalAlpha = 1;
        if (g !== ctx) {
          const soft = width * 0.26;
          const mask = g.createLinearGradient(front - soft, 0, front, 0);
          mask.addColorStop(0, "#000");
          mask.addColorStop(1, "transparent");
          g.globalCompositeOperation = "destination-in";
          g.fillStyle = mask;
          g.fillRect(0, 0, width, height);
          g.globalCompositeOperation = "source-over";
          ctx.drawImage(veil, 0, 0, width, height);
        }
      }

      if (dots) {
        const d = dots;
        const settle = still ? 1 : 1 - Math.exp(-9 * dt);
        for (let i = 0; i < d.n; i++) {
          const home = progress >= d.at[i] ? 1 : 0;
          d.on[i] += (home - d.on[i]) * settle;
          const tx = home ? d.tx[i] : d.ox[i];
          const ty = home ? d.ty[i] : d.oy[i];
          if (still) {
            d.x[i] = tx;
            d.y[i] = ty;
          } else {
            const f = 1 - Math.exp(-d.rate[i] * dt);
            d.x[i] += (tx + (home ? Math.sin(time * d.speed[i] + d.phase[i]) * 0.9 : 0) - d.x[i]) * f;
            d.y[i] += (ty + (home ? Math.cos(time * d.speed[i] * 0.83 + d.phase[i] * 1.7) * 0.9 : 0) - d.y[i]) * f;
          }
          const dx = d.x[i] - d.tx[i];
          const dy = d.y[i] - d.ty[i];
          const visible = clamp(1.12 - Math.sqrt(dx * dx + dy * dy) / (em * 3.4), 0, 1);
          // A slow light passes along the sentence, and each dot keeps a slower flicker of its own.
          const shimmer = still ? 1 : 0.87 + 0.09 * Math.sin(time * 0.9 - (d.tx[i] / width) * 2.4) + 0.05 * Math.sin(time * d.speed[i] * 0.9 + d.phase[i] * 2.3);
          const alpha = d.on[i] * visible * shimmer;
          d.alpha[i] = alpha;
          d.step[i] = alpha > 0.03 ? Math.min(5, Math.ceil(alpha * 5)) : 0;
        }
        for (let ink = 0; ink < 3; ink++) {
          ctx.fillStyle = inks[ink];
          for (let step = 1; step <= 5; step++) {
            ctx.globalAlpha = (step - 0.5) / 5;
            ctx.beginPath();
            for (let i = 0; i < d.n; i++) {
              if (d.ink[i] !== ink || d.step[i] !== step) continue;
              const x = d.x[i];
              const y = d.y[i];
              const r = d.radius[i] * (0.7 + 0.3 * d.alpha[i]);
              if (figure.shape === 0) {
                ctx.moveTo(x + r, y);
                ctx.arc(x, y, r, 0, TAU);
              } else if (figure.shape === 1) {
                const s = r * 1.3;
                ctx.moveTo(x + s, y);
                ctx.lineTo(x, y + s);
                ctx.lineTo(x - s, y);
                ctx.lineTo(x, y - s);
                ctx.closePath();
              } else {
                const l = r * 1.5;
                const w = r * 0.5;
                const cos = Math.cos(d.phase[i]);
                const sin = Math.sin(d.phase[i]);
                ctx.moveTo(x + cos * l - sin * w, y + sin * l + cos * w);
                ctx.lineTo(x + cos * l + sin * w, y + sin * l - cos * w);
                ctx.lineTo(x - cos * l + sin * w, y - sin * l - cos * w);
                ctx.lineTo(x - cos * l - sin * w, y - sin * l + cos * w);
                ctx.closePath();
              }
            }
            ctx.fill();
          }
        }
      }
      ctx.globalAlpha = 1;
      if (!still && near && !document.hidden) frame = requestAnimationFrame(paint);
    };

    measure();
    paintNote(still ? 1 : 0);
    const trigger = still
      ? undefined
      : ScrollTrigger.create({
          trigger: host,
          // watched from the first line of dots, not the block's top edge, so nothing forms out of sight
          ...revealRange(host, 0.96, 0.4, () => top),
          invalidateOnRefresh: true,
          onUpdate: (self) => setProgress(self.progress),
          onRefresh: (self) => setProgress(self.progress),
        });
    if (trigger) setProgress(trigger.progress);
    const sight = new IntersectionObserver(
      ([entry]) => {
        near = !!entry?.isIntersecting;
        if (near) request();
      },
      { rootMargin: "25% 0px" },
    );
    sight.observe(host);
    const size = new ResizeObserver(() => {
      if (host.clientWidth === measured[0] && host.clientHeight === measured[1]) return;
      measure();
      if (still) paint(performance.now());
      else request();
    });
    // The inks and the stains are read from the tokens when painted, so they follow a change of theme.
    const theme = new MutationObserver(() => {
      inks = figure.inks.map(token);
      stain();
      if (still) paint(performance.now());
      else request();
    });
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    size.observe(host);
    const onVisibility = () => request();
    document.addEventListener("visibilitychange", onVisibility);
    if (still) paint(performance.now());

    return () => {
      trigger?.kill();
      sight.disconnect();
      size.disconnect();
      theme.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      cancelAnimationFrame(frame);
      probe.remove();
      if (note) {
        note.style.opacity = "";
        note.style.transform = "";
        note.style.filter = "";
      }
    };
  }, []);

  return <canvas ref={ref} className="stardust-canvas" aria-hidden="true" />;
}
