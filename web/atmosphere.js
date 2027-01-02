// atmosphere.js — 首页第一屏的风：风场粒子，用墨线画在纸上。只在第一次打开的那一屏。
// 风的大小跟着滚动和指针走，停手时只剩一点底风（底风的大小由今天新长的卡数定，14 张时 0.35）。
// 「今天新长的」名字周围是钴蓝的风；文字周围是静风——静风区跟着每一行的行框走，行与行之间、字的两旁照常走风。
// 指针走过的路径上风转得更快、变成钴蓝：速度越快越明显，停手后不到一秒散掉。
// 系统的「减弱动效」或 ?still=1 时不是动画，是一张不动的流线图。
// 做法来自 docs/视觉研究/assets/atmosphere.js（方向 C「气象台」），去掉了等压线那一层和橙色。
(function () {
  const H = window.HUB;
  if (!H) return;
  const { $, $$, D, S, REDUCE } = H;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const easeOut = (t) => 1 - Math.pow(1 - t, 3);
  const cssColor = (name) => {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(v);
    return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : [17, 18, 20];
  };
  const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

  function makeNoise2D(random = Math.random) {
    const G2 = (3 - Math.sqrt(3)) / 6,
      F2 = 0.5 * (Math.sqrt(3) - 1);
    const grad = [
      [1, 1],
      [-1, 1],
      [1, -1],
      [-1, -1],
      [1, 0],
      [-1, 0],
      [0, 1],
      [0, -1],
    ];
    const p = new Uint8Array(256);
    for (let i = 0; i < 256; i++) p[i] = i;
    for (let i = 255; i > 0; i--) {
      const n = Math.floor(random() * (i + 1));
      const q = p[i];
      p[i] = p[n];
      p[n] = q;
    }
    const perm = new Uint8Array(512),
      pm = new Uint8Array(512);
    for (let i = 0; i < 512; i++) {
      perm[i] = p[i & 255];
      pm[i] = perm[i] % 8;
    }
    return (x, y) => {
      const s = (x + y) * F2,
        i = Math.floor(x + s),
        j = Math.floor(y + s),
        t = (i + j) * G2;
      const x0 = x - (i - t),
        y0 = y - (j - t),
        i1 = x0 > y0 ? 1 : 0,
        j1 = x0 > y0 ? 0 : 1;
      const x1 = x0 - i1 + G2,
        y1 = y0 - j1 + G2,
        x2 = x0 - 1 + 2 * G2,
        y2 = y0 - 1 + 2 * G2;
      const ii = i & 255,
        jj = j & 255;
      let n = 0,
        t0,
        g;
      t0 = 0.5 - x0 * x0 - y0 * y0;
      if (t0 > 0) {
        g = grad[pm[ii + perm[jj]]];
        t0 *= t0;
        n += t0 * t0 * (g[0] * x0 + g[1] * y0);
      }
      t0 = 0.5 - x1 * x1 - y1 * y1;
      if (t0 > 0) {
        g = grad[pm[ii + i1 + perm[jj + j1]]];
        t0 *= t0;
        n += t0 * t0 * (g[0] * x1 + g[1] * y1);
      }
      t0 = 0.5 - x2 * x2 - y2 * y2;
      if (t0 > 0) {
        g = grad[pm[ii + 1 + perm[jj + 1]]];
        t0 *= t0;
        n += t0 * t0 * (g[0] * x2 + g[1] * y2);
      }
      return 70 * n;
    };
  }
  const fbm = (noise, x, y, oct = 2) => {
    let a = 0.5,
      f = 1,
      s = 0;
    for (let i = 0; i < oct; i++) {
      s += a * noise(x * f, y * f);
      a *= 0.5;
      f *= 2.03;
    }
    return s;
  };
  const reduced = () => REDUCE || document.documentElement.classList.contains('no-scrub');
  const INK = 10,
    QUIET = 40,
    BLUE = INK,
    WAKE_INK = INK + 1,
    WAKE_BLUE = INK + 2; // strokes 的档位
  // 风速与轨迹分开。滚动只抬高底风，指针经过时局部偏转，远处的纸面继续慢慢走。
  function mount(canvas) {
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const noise = makeNoise2D(),
      hero = canvas.parentElement;
    const count = ((D.issues.find((i) => i.id === D.home_issue) || D.issues[0] || {}).lines || []).filter(
      (l) => l.kind === 'card_new'
    ).length;
    const base = clamp(0.23 + 0.009 * count, 0.23, 0.55);
    let w = 0,
      h = 0,
      pixels = 0,
      parts = [],
      quiet = [],
      accent = null;
    let strokes,
      visible = true,
      active = true,
      dirty = true,
      painted = false;
    let frame = 0,
      last = 0,
      start = 0,
      gust = 0,
      lastY = window.scrollY;
    const pen = { x: -500, y: -500, power: 0 };
    // 指针的来路：最近走过的点，带当时的速度。每帧铺到一张粗网格上，粒子查表就知道自己离这条路多近。
    const trail = [],
      TRAIL = 30,
      CELL = 24,
      WAKE_R = 130;
    const lastPointer = { t: 0, x: 0, y: 0 };
    let wake = { cols: 0, rows: 0, str: null, cx: null, cy: null };
    const guide = { y: 0, heat: 0, on: false };
    function trace(e) {
      if (still()) return;
      const item = e.target.closest('#home-index button');
      if (!item) return;
      const box = item.getBoundingClientRect();
      guide.y = box.top + box.height / 2 - canvas.getBoundingClientRect().top;
      guide.on = true;
    }
    const index = $('#home-index');
    index?.addEventListener('pointerover', trace);
    index?.addEventListener('focusin', trace);
    for (const event of ['pointerleave', 'focusout'])
      index?.addEventListener(event, () => {
        guide.on = false;
      });
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    const still = () => reduced() || motion.matches;
    // 每条流线只保留九个尾点。每帧在透明纸面重绘，长时间停留也不会积下灰色残迹。
    function spawn(p) {
      p.breeze = null;
      p.x = Math.random() * w;
      p.y = Math.random() * h;
      p.life = 80 + Math.random() * 220;
      p.strength = Math.random();
      for (let i = 0; i < p.tail.length; i += 2) {
        p.tail[i] = p.x;
        p.tail[i + 1] = p.y;
      }
      return p;
    }
    const lag = [2.7, 3.1, 3.6, 4.3, 5, 6, 7.2, 8.1, 9];
    let paths = [];
    const psi = (x, y, t) => fbm(noise, x / 330 + 3.1, y / 330 + 1.7 + t * 0.022);

    // 开场的长线分成若干段，直接用原曲线的点替换一部分风场粒子的尾迹。
    // 首帧沿原有切线前进，再逐渐交给首页的局部旋度场。
    let incoming = null;
    function receive(strands, direction) {
      if (still() || !active) return;
      incoming = { strands, direction };
      resize();
    }
    function spliceStrands() {
      const { strands, direction } = incoming;
      incoming = null;
      const box = canvas.getBoundingClientRect();
      const stride = Math.max(1, Math.ceil((strands.length * 10) / Math.max(1, parts.length * 0.55)));
      let k = 0;
      for (let line = 0; line < strands.length; line += stride) {
        const { points, blue } = strands[line];
        const n = points.length / 2;
        for (let j = 10 + (k % 7); j < n; j += 15) {
          const idx = direction > 0 ? j : n - j - 1;
          const x = points[2 * idx] - box.left,
            y = points[2 * idx + 1] - box.top;
          if (x < 0 || x > w || y < 0 || y > h) continue;
          if (!parts[k]) return;
          const p = parts[k++];
          p.x = x;
          p.y = y;
          p.life = 95 + Math.random() * 155;
          for (let i = 0; i < lag.length; i++) {
            const at = 2 * (idx - direction * (i + 1));
            p.tail[2 * i] = points[at] - box.left;
            p.tail[2 * i + 1] = points[at + 1] - box.top;
          }
          const dx = x - p.tail[0],
            dy = y - p.tail[1];
          const speed = (3.6 + Math.random() * 3.2) / Math.max(1, Math.hypot(dx, dy));
          p.breeze = { vx: dx * speed, vy: dy * speed, blue, weight: 1, loss: 0.013 + 0.009 * Math.random() };
        }
      }
    }

    function palette() {
      const factor = document.documentElement.dataset.theme === 'dark' ? 0.94 : 1;
      const ink = cssColor('--ink'),
        blue = cssColor('--accent');
      // 墨色从很淡到最浓连续分十档，再淡下去不会看出档位的边；三档钴蓝：掠过名单的、指针带起的
      const inks = Array.from({ length: INK }, (_, i) => [ink, 0.055 + (0.21 - 0.055) * Math.pow(i / (INK - 1), 1.15)]);
      strokes = [...inks, [blue, 0.32], [blue, 0.58], [blue, 0.74]].flatMap(([c, a]) =>
        [1, 0.65, 0.29].map((fade) => rgba(c, a * factor * fade))
      );
      painted = false;
    }
    function fit() {
      const width = canvas.offsetWidth,
        height = canvas.offsetHeight;
      const scale = Math.min(devicePixelRatio || 1, 2, Math.sqrt(5200000 / Math.max(1, width * height)));
      if (w === width && h === height && pixels === scale) return;
      w = width;
      h = height;
      pixels = scale;
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      const cols = Math.ceil(w / CELL) + 2,
        rows = Math.ceil(h / CELL) + 2;
      wake = {
        cols,
        rows,
        str: new Float32Array(cols * rows),
        cx: new Float32Array(cols * rows),
        cy: new Float32Array(cols * rows),
      };
      parts = Array.from({ length: clamp(Math.round((w * h) / 565), 540, 2700) }, () =>
        spawn({ tail: new Float32Array(lag.length * 2) })
      );
      painted = false;
    }
    function measure() {
      const c = canvas.getBoundingClientRect();
      quiet = [];
      const range = document.createRange();
      $$('#hero .mast, #hero-main .h, #hero-main .deck, #hero .cover-actions, #hero-side').forEach((el) => {
        range.selectNodeContents(el);
        // 一块文字里每个片段（行、span）各有一个框；按纵坐标把同一行的合并成一条，免得段与段之间的缝里风忽大忽小
        const lines = [];
        for (const r of range.getClientRects()) {
          if (r.width < 2 || r.height < 2) continue;
          const b = { x: r.left - c.left, y: r.top - c.top, right: r.right - c.left, bottom: r.bottom - c.top };
          const last = lines[lines.length - 1];
          if (last && Math.abs((last.y + last.bottom) / 2 - (b.y + b.bottom) / 2) < (b.bottom - b.y) * 0.45) {
            last.x = Math.min(last.x, b.x);
            last.right = Math.max(last.right, b.right);
            last.y = Math.min(last.y, b.y);
            last.bottom = Math.max(last.bottom, b.bottom);
          } else lines.push(b);
        }
        for (const b of lines) {
          // 行框里有行距的留白，只把字的部分当静风区
          const pad = (b.bottom - b.y) * 0.1;
          b.y += pad;
          b.bottom -= pad;
          quiet.push(b);
        }
      });
      const list = $('#home-index');
      accent =
        list && list.children.length
          ? (() => {
              const r = list.getBoundingClientRect();
              return { x: r.left - c.left, y: r.top - c.top, right: r.right - c.left, bottom: r.bottom - c.top };
            })()
          : null;
      dirty = false;
    }
    // 文字周围逐渐减淡：字上是 0，离字 QUIET 像素以外是 1，中间按平滑曲线过渡（直线的过渡在山线里看得出直边）
    function exposure(x, y) {
      let dist = Math.max(0, y - 48);
      for (const r of quiet) {
        const dx = Math.max(0, r.x - x, x - r.right),
          dy = Math.max(0, r.y - y, y - r.bottom);
        const d = Math.sqrt(dx * dx + dy * dy);
        if (d < dist) dist = d;
      }
      const t = Math.min(1, dist / QUIET);
      return t * t * (3 - 2 * t);
    }
    // 把来路铺到网格上：强度按指针的速度，离路越近越强；同时记下每格的中心，风绕着它转
    function paintWake(now) {
      const { cols, rows, str, cx, cy } = wake;
      str.fill(0);
      cx.fill(0);
      cy.fill(0);
      const reach = Math.ceil(WAKE_R / CELL);
      for (let i = trail.length - 1; i >= 0; i--) {
        const p = trail[i],
          age = (now - p.t) / 900;
        if (age >= 1) {
          trail.splice(i, 1);
          continue;
        }
        const k = p.v * p.v * (1 - age) * (1 - age); // 按速度的平方：慢移的点再密，也只积到墨色那几档
        if (k < 0.02) continue;
        const gx = Math.round(p.x / CELL),
          gy = Math.round(p.y / CELL);
        for (let j = -reach; j <= reach; j++)
          for (let q = -reach; q <= reach; q++) {
            const x = gx + q,
              y = gy + j;
            if (x < 0 || y < 0 || x >= cols || y >= rows) continue;
            const dx = x * CELL - p.x,
              dy = y * CELL - p.y,
              wght = 1 - Math.sqrt(dx * dx + dy * dy) / WAKE_R;
            if (wght <= 0) continue;
            const idx = y * cols + x,
              add = k * wght * wght;
            str[idx] += add;
            cx[idx] += p.x * add;
            cy[idx] += p.y * add;
          }
      }
      for (let i = 0; i < str.length; i++)
        if (str[i] > 0) {
          cx[i] /= str[i];
          cy[i] /= str[i];
        }
    }
    const wakeAt = (x, y) => {
      const gx = Math.round(x / CELL),
        gy = Math.round(y / CELL);
      if (gx < 0 || gy < 0 || gx >= wake.cols || gy >= wake.rows) return 0;
      return wake.str[gy * wake.cols + gx];
    };
    function step(t, dt, wind, paint = true) {
      const mix = lag.map((delay) => dt / (delay + dt));
      if (paint) {
        ctx.clearRect(0, 0, w, h);
        ctx.lineWidth = 1.02;
        paths = strokes.map(() => new Path2D());
      }
      for (const p of parts) {
        const { x, y } = p;
        const dx = x - pen.x,
          dy = y - pen.y,
          d2 = dx * dx + dy * dy;
        const swirl = pen.power * Math.max(0, 1 - d2 / 38000) ** 2;
        const wk = wakeAt(x, y),
          idx = Math.round(y / CELL) * wake.cols + Math.round(x / CELL);
        const wx = wk > 0 ? x - wake.cx[idx] : 0,
          wy = wk > 0 ? y - wake.cy[idx] : 0; // 绕来路上最近的一点转
        const stir = Math.max(swirl, wk * 1.15);
        const e = exposure(x, y);
        const focus =
          accent && guide.heat > 0.01
            ? guide.heat * Math.max(0, 1 - ((x - accent.x + 47) / 94) ** 2 - ((y - guide.y) / 68) ** 2)
            : 0;
        let vx = psi(x, y + 3, t) - psi(x, y - 3, t);
        let vy = psi(x - 3, y, t) - psi(x + 3, y, t);
        const mag = Math.sqrt(vx * vx + vy * vy) || 0.0001;
        const speed =
          ((wind * 3.65 + swirl * 2.2 + wk * 5.2 + focus * 0.86) * (0.4 + 0.6 * e) * (0.6 + Math.min(1.08, mag * 64))) /
          mag;
        const b = p.breeze,
          drift = b ? b.weight * b.weight * (3 - 2 * b.weight) : 0;
        p.x +=
          (vx * speed * (1 - drift) + (b ? b.vx * drift : 0) - (dy * swirl * 0.026 + wy * Math.min(1, wk) * 0.05)) * dt;
        p.y +=
          (vy * speed * (1 - drift) + (b ? b.vy * drift : 0) + (dx * swirl * 0.026 + wx * Math.min(1, wk) * 0.05)) * dt;
        if (b && (b.weight -= dt * b.loss) <= 0) p.breeze = null;
        const nearIndex =
          accent &&
          x < accent.x + 24 &&
          ((x - accent.x + 46) / 98) ** 2 +
            ((2 * y - accent.y - accent.bottom) / (accent.bottom - accent.y + 110)) ** 2 <
            0.72 + 0.48 * p.strength;
        const carried = drift > 0.06 + 0.38 * p.strength + 0.32 * (1 - e);
        const drawLine = paint && (carried || p.strength < 0.57 + e || nearIndex || stir > 0.1);
        const k = carried
          ? b.blue
            ? BLUE
            : INK - 1
          : wk > 0.62 && e > 0.14
            ? WAKE_BLUE
            : stir > 0.23 && e > 0.14
              ? WAKE_INK
              : nearIndex
                ? BLUE
                : Math.min(INK - 1, Math.round(e * (INK - 1)));
        let tx = p.x,
          ty = p.y;
        for (let j = 0; j < 3; j++) {
          const path = drawLine && paths[k * 3 + j];
          if (path) path.moveTo(tx, ty);
          for (let i = 3 * j; i < 3 * j + 3; i++) {
            tx = p.tail[2 * i] += (tx - p.tail[2 * i]) * mix[i];
            ty = p.tail[2 * i + 1] += (ty - p.tail[2 * i + 1]) * mix[i];
            if (path) path.lineTo(tx, ty);
          }
        }
        p.life -= dt;
        if (p.life <= 0 || p.x < -5 || p.x > w + 5 || p.y < -5 || p.y > h + 5) spawn(p);
      }
      if (paint)
        paths.forEach((path, i) => {
          ctx.strokeStyle = strokes[i];
          ctx.stroke(path);
        });
    }
    function allowed() {
      const state = document.documentElement.classList;
      return (
        active &&
        visible &&
        (!state.contains('press-wait') || state.contains('press-flow')) &&
        !document.hidden &&
        document.body.dataset.view === 'home' &&
        !document.body.classList.contains('locked')
      );
    }
    function draw(now) {
      frame = 0;
      if (!allowed()) return;
      if (dirty) {
        fit();
        measure();
      }
      const fixed = still();
      if (fixed) incoming = null;
      if (!painted || fixed) {
        pen.power = 0;
        gust = 0;
        guide.heat = 0;
        trail.length = 0;
        paintWake(now);
        // 一次静态取样，无持续的减弱动效渲染循环。
        const samples = fixed ? 30 : incoming ? 1 : 7;
        for (let i = 0; i < samples; i++) step(now / 1000, 2, base, fixed && i === samples - 1);
        painted = true;
        if (fixed) return;
      }
      if (incoming) spliceStrands();
      paintWake(now);
      const dt = last ? clamp((now - last) * 0.06, 0.3, 2.6) : 1;
      if (!start) start = now;
      last = now;
      guide.heat += (+guide.on - guide.heat) * (1 - 0.87 ** dt);
      pen.power *= Math.pow(0.93, dt);
      gust *= Math.pow(0.93, dt);
      const wake = 1 - easeOut(clamp((now - start) / 1350, 0, 1));
      step(now / 1000, dt, base + wake * 0.55 + gust);
      frame = requestAnimationFrame(draw);
    }
    function sync() {
      if (!allowed()) {
        cancelAnimationFrame(frame);
        frame = 0;
        last = 0;
        return;
      }
      if (!frame && (dirty || !painted || !still())) frame = requestAnimationFrame(draw);
    }
    function resize() {
      dirty = true;
      sync();
    }
    hero.addEventListener(
      'pointermove',
      (e) => {
        if (!allowed() || still()) return;
        const x = e.pageX - hero.offsetLeft,
          y = e.pageY - hero.offsetTop,
          now = performance.now();
        const step = Math.hypot(x - pen.x, y - pen.y);
        pen.power = Math.min(1.5, pen.power + Math.min(72, step) / 175);
        // 速度按像素每毫秒算：每秒 1400 像素以上算最快（1），每秒 200 像素约 0.14
        const v = clamp(step / Math.max(8, now - lastPointer.t) / 1.4, 0, 1);
        trail.push({ x, y, v, t: now });
        if (trail.length > TRAIL) trail.shift();
        lastPointer.t = now;
        lastPointer.x = x;
        lastPointer.y = y;
        pen.x = x;
        pen.y = y;
      },
      { passive: true }
    );
    window.addEventListener(
      'scroll',
      () => {
        if (allowed() && !still()) gust = Math.min(0.96, gust + Math.abs(window.scrollY - lastY) / 390);
        lastY = window.scrollY;
      },
      { passive: true }
    );
    if ('IntersectionObserver' in window)
      new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting;
        sync();
      }).observe(canvas);
    if ('ResizeObserver' in window) {
      const resizeObserver = new ResizeObserver(resize);
      [hero, $('#hero-main'), $('#hero-side')].forEach((el) => resizeObserver.observe(el));
    } else window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', sync);
    motion.addEventListener?.('change', resize);
    new MutationObserver(sync).observe(document.body, { attributes: true, attributeFilter: ['class', 'data-view'] });
    new MutationObserver((changes) => {
      if (changes.some((c) => c.attributeName === 'data-theme')) palette();
      resize();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'class'] });
    palette();
    resize();
    return {
      base,
      receive,
      wake() {
        start = 0;
        resize();
      },
      stop() {
        active = false;
        sync();
      },
    };
  }
  function init() {
    const hero = $('#hero');
    if (!hero || hero.querySelector('.wind')) return;
    if (S.open !== 'first') return; // 第二十次打开的那一屏没有风
    const canvas = document.createElement('canvas');
    canvas.className = 'wind';
    canvas.setAttribute('aria-hidden', 'true');
    hero.prepend(canvas);
    H.wind.instance = mount(canvas);
  }
  H.wind = { init, mount };
  init();
})();
