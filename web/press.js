// 动版刊头。停留时可拨动流线，确认进入后才将字形和风线交给首页。
(() => {
  const root = document.documentElement,
    replay = document.querySelector('#play-wind');
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const params = new URLSearchParams(location.search);
  const eligible = () => !reduced.matches && !params.has('still');
  const sessionKey = 'hub.press.v3';
  let seen = false,
    running = false;
  try {
    seen = sessionStorage.getItem(sessionKey) === '1';
  } catch {}
  const ctrl = (window.HubPress = { ready: null });
  const clamp = (v) => Math.max(0, Math.min(1, v));
  function ease(a, b, x) {
    const t = clamp((x - a) / (b - a));
    return t * t * (3 - 2 * t);
  }

  // 动画和取样用同一张透明字版。每一个碎片均来自真实字形，有自己的脱落时刻。
  function typeset(canvas, block, ratio, color) {
    const ctx = canvas.getContext('2d');
    const rect = block.getBoundingClientRect(),
      row = rect.height / 3;
    ctx.font = '160px Smiley, sans-serif';
    ctx.letterSpacing = '.96px';
    ctx.lineWidth = 1.9;
    ctx.fillStyle = ctx.strokeStyle = color;
    ctx.lineJoin = 'round';
    const lines = ['AI', 'INTELLIGENCE', 'HUB'].map((text, i) => {
      const m = ctx.measureText(text);
      const asc = m.actualBoundingBoxAscent || 125,
        desc = m.actualBoundingBoxDescent || 1;
      const left = m.actualBoundingBoxLeft || 0,
        width = m.actualBoundingBoxRight + left || m.width;
      const span = i === 1 ? rect.width * 0.993 : Math.min(rect.width * (i ? 0.585 : 0.39), row * (i ? 2.12 : 1.28));
      const height = row * 0.89;
      return {
        text,
        x: rect.left + rect.width * 0.003 + (span * left) / width,
        y: rect.top + row * i,
        sx: span / width,
        sy: height / (asc + desc),
        baseline: (row - height) / 2 + (asc * height) / (asc + desc),
      };
    });
    return (ms) => {
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      lines.forEach(({ text, x, y, sx, sy, baseline }, i) => {
        const t = 1 - clamp((ms - i * 90) / 620),
          lift = t * t * t * t;
        ctx.save();
        ctx.beginPath();
        ctx.rect(rect.left - 2, y, rect.width + 4, row);
        ctx.clip();
        ctx.translate(x + lift * rect.width * 0.05, y + baseline + row * lift * 1.04);
        ctx.transform(sx, 0, -0.18 * lift, sy, 0, 0);
        ctx.strokeText(text, 0, 0);
        ctx.fillText(text, 0, 0);
        ctx.restore();
      });
    };
  }

  function scatter(canvas, ratio, w, h, origin, direction, slope) {
    const ctx = canvas.getContext('2d');
    const step = Math.max(3, Math.round(ratio * Math.sqrt((w * h) / 103000)));
    const mask = document.createElement('canvas');
    mask.width = Math.ceil(canvas.width / step);
    mask.height = Math.ceil(canvas.height / step);
    const sample = mask.getContext('2d', { willReadFrequently: true });
    sample.imageSmoothingQuality = 'high';
    sample.drawImage(canvas, 0, 0, canvas.width / step, canvas.height / step);
    const pixels = sample.getImageData(0, 0, mask.width, mask.height).data;
    const grains = [],
      size = step / ratio;
    const { sin, cos, random } = Math;
    const shear = direction > 0 ? 0 : 1;
    for (let j = 0; j < mask.height; j++) {
      for (let i = 0; i < mask.width; i++) {
        const alpha = pixels[(j * mask.width + i) * 4 + 3] / 255;
        if (!alpha) continue;
        const x = (i + 0.5) * size,
          y = (j + 0.5) * size;
        const u = x / w,
          v = y / h,
          f = shear + direction * u;
        const d = Math.hypot(x - origin.x, y - origin.y) / w;
        // 由落点向外撕开的斜风锋。相邻颗粒共享长波，边缘以细小的随机差错落脱离。
        const wave = 0.069 * sin(11 * v + 4 * f) + 0.032 * sin(21 * f - 19 * v) + 0.018 * cos(59 * v + 24 * f);
        const time = 0.018 + 0.508 * clamp(0.53 * f + 0.49 * d + 0.11 * v + wave + random() * 0.076 - 0.082);
        grains.push({
          x,
          y,
          col: i * step,
          row: j * step,
          time,
          life: 0.21 + random() * 0.28,
          speed: 0.53 + random() * 0.89,
          jitter: random() - 0.5,
          width: alpha * (0.51 + 0.49 * random()),
          blue: random() < 0.112,
          vx: 0,
          vy: 0,
          loose: false,
        });
      }
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    // 两个反向的涡心随风平移，碎屑先从纸面抬起，再沿弯曲的轨迹拉成细丝。
    const cx = origin.x * 0.39 + (direction > 0 ? 0.29 : 0.32) * w;
    const cy = origin.y * 0.42 + 0.18 * h;
    const radius = 1 / (h * 0.25);
    return (plot, p, dt, ink, blue) => {
      if (p > 0.53 && !canvas.hidden) {
        canvas.hidden = true;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
      }
      const paths = Array.from({ length: 18 }, () => new Path2D());
      const c1 = cx + direction * w * (p - 0.25) * 0.42,
        c2 = w * 0.58 + direction * w * (p - 0.36) * 0.58;
      const y1 = cy + slope * h * p * 0.54,
        y2 = h * 0.78 + slope * h * p * 0.43;
      const speed = Math.min(w, 2 * h);
      for (const g of grains) {
        if (p < g.time) continue;
        if (!g.loose) {
          ctx.clearRect(g.col - 1, g.row - 1, step + 2, step + 2);
          g.loose = true;
        }
        const a = (p - g.time) / g.life;
        if (a >= 1 || a > 0.38 + g.width * 1.26) continue;
        const ax = (g.x - c1) * radius,
          ay = (g.y - y1) * radius;
        const bx = (g.x - c2) * radius,
          by = (g.y - y2) * radius;
        const first = 1.65 / (1 + ax * ax + ay * ay) ** 2,
          second = 1.42 / (1 + bx * bx + by * by) ** 2;
        const ripple = sin(g.y * 0.018 + g.x * 0.009 - 9 * p);
        const lift = 0.24 + 0.76 * ease(0, 0.32, a);
        const vx = direction * speed * lift * (0.39 * g.speed + 0.085 * ripple - ay * first + by * second);
        const vy =
          speed *
          lift *
          (slope * 0.44 +
            direction * (ax * first - bx * second) +
            g.jitter * 0.16 +
            0.122 * cos(g.x * 0.012 - 8 * p) +
            0.065 * ripple);
        const k = Math.min(1, dt * 26);
        g.vx += (vx - g.vx) * k;
        g.vy += (vy - g.vy) * k;
        g.x += g.vx * dt;
        g.y += g.vy * dt;
        if (g.x < -50 || g.x > w + 50 || g.y < -50 || g.y > h + 50) continue;
        const age = Math.min(8, Math.floor(a * 9));
        const path = paths[age + (g.blue ? 9 : 0)];
        const len = (0.002 + 0.021 * ease(0, 0.48, a)) * (0.28 + g.width);
        path.moveTo(g.x, g.y);
        path.lineTo(g.x - g.vx * len - 0.7 * direction, g.y - g.vy * len);
      }
      plot.setLineDash([]);
      paths.forEach((path, i) => {
        const a = (i % 9) / 9;
        plot.strokeStyle = i < 9 ? ink : blue;
        plot.lineCap = a < 0.23 ? 'round' : 'butt';
        plot.lineWidth = 0.78 + (size * 0.82 - 0.78) * (1 - a) ** 5;
        plot.globalAlpha = 0.93 * (1 - a) ** 1.58;
        plot.stroke(path);
      });
      plot.globalAlpha = 1;
    };
  }

  // 同一股流线在停留时随指针偏转，放行后向手势方向加速并分成短线。
  function drawWind(ctx, w, h, seconds, point, direction, slope, p, colors, collect) {
    const { sin, cos, PI } = Math;
    const surge = ease(0, 0.65, p);
    const phase = 0.62 + 1.06 * sin(seconds * 0.51 - 0.52) - direction * surge * 1.4;
    const distance = Math.min(260, w * 0.17);
    const scale = 1 / (distance * distance);
    const amplitude = point.force;
    const strands = [];
    const fade = 1 - ease(0.265, 0.447, p);
    ctx.lineCap = 'round';
    const length = 148;
    for (let g = 0; g < 2; g++) {
      const main = !g,
        n = main ? 80 : 54;
      for (let i = 0; i < n; i++) {
        const f = i / (n - 1),
          s = f - 0.5;
        const path = new Path2D(),
          points = collect ? new Float32Array(2 * (length + 1)) : null;
        const bold = i % 11 === 2,
          cobalt = main ? i % 9 !== 0 : i % 8 === 0;
        for (let j = 0; j <= length; j++) {
          const u = (j / length) * 1.14 - 0.07;
          const q = u + phase * 0.037;
          const bend = sin(q * PI * 2.5 + phase * 0.43);
          const v = main
            ? 0.44 -
              0.26 * u +
              0.087 * bend +
              0.067 * sin(q * 10 + f * 4.2 - 1.6 + phase * 0.51) +
              s * (0.155 + 0.13 * cos(q * 9 - phase * 0.36)) +
              0.035 * sin(q * 18 + f * 3.2 - phase * 0.42)
            : 0.86 -
              0.13 * u +
              0.128 * cos(q * 6.7 + phase * 0.63) +
              s * (0.23 + 0.14 * sin(9 * q)) +
              0.062 * sin(11 * q + f * 3 + phase * 0.8);
          let x = w * (u + 0.023 * sin(phase + f * 4 + u * 9));
          let y = h * (v + surge * (slope * 0.28 + (main ? 0.08 : -0.13) + 0.093 * sin(u * 14 + f * 2.3 + g)));
          const dx = x - point.x,
            dy = y - point.y;
          const weight = amplitude * Math.max(0, 1 - (dx * dx + dy * dy) * scale) ** 2;
          x += (dy * 0.72 + point.vx * 32) * weight;
          y -= (dx * 0.85 - point.vy * 42) * weight;
          if (!j) path.moveTo(x, y);
          else path.lineTo(x, y);
          if (points) {
            points[j * 2] = x;
            points[j * 2 + 1] = y;
          }
        }
        if (collect) strands.push({ points, blue: cobalt });
        ctx.lineWidth = bold ? 1.3 : 0.76;
        ctx.setLineDash([]);
        ctx.strokeStyle = cobalt ? (main && f <= 0.3 ? colors.deep : colors.blue) : colors.ink;
        ctx.globalAlpha =
          (main ? 0.82 : 0.3) * (0.48 + 0.48 * sin(f * PI)) * (bold ? 1 : 0.72) * (1 - ease(0.155, 0.4, p));
        if (ctx.globalAlpha > 0) ctx.stroke(path);
        ctx.setLineDash([w * (0.028 + (0.08 * (i % 9)) / 9), w * (0.26 + (0.12 * (i % 13)) / 13)]);
        ctx.lineDashOffset = w * (f * 2.8 - 0.25 * seconds - direction * surge * 0.68);
        ctx.globalAlpha = (main ? 0.97 : 0.49) * fade;
        ctx.stroke(path);
      }
    }
    ctx.globalAlpha = 1;
    return strands;
  }

  function play() {
    if (running || !eligible() || document.body.dataset.view !== 'home') return;
    const stage = document.createElement('dialog');
    stage.id = 'press';
    stage.setAttribute('aria-label', 'AI Intelligence Hub · 风场开场');
    stage.innerHTML = `<canvas class="p-plot" aria-hidden="true"></canvas>
      <canvas class="p-type" aria-hidden="true"></canvas>
      <svg class="p-pull" width="1" height="1" aria-hidden="true"></svg>
      <div class="p-bar p-head"><span class="p-topbrand">AI Intelligence Hub</span><button type="button" class="p-skip">跳过</button></div>
      <div class="p-block" aria-hidden="true">
        <div class="p-speed"><svg viewBox="0 0 100 100"><path d="M1 82 58 25H14V3H97V86H75V42L18 99Z"/></svg></div>
        <div class="p-edition"></div>
      </div>
      <div class="p-bar p-tail"><span class="p-date"></span>
        <button class="p-enter" type="button" autofocus aria-keyshortcuts="Enter Space">
          <svg viewBox="0 0 44 20" aria-hidden="true"><path d="M1 8Q8 8 17 5T43 4"/><path d="M1 10C17 10 26 8 43 10"/><path d="M1 12Q8 12 17 15T43 16"/></svg>
          拖动或点击进入<span aria-hidden="true">↵</span>
        </button><span>DAILY BRIEF</span></div>`;
    const canvas = stage.querySelector('.p-plot'),
      ctx = canvas.getContext('2d');
    const type = stage.querySelector('.p-type');
    if (!ctx || !type.getContext('2d') || !stage.showModal) return;
    const edition = stage.querySelector('.p-edition'),
      block = stage.querySelector('.p-block');
    const number = document.querySelector('#mast-no');
    const update = () => {
      const n = number.textContent.match(/\d+/)?.[0];
      if (n && +n) {
        const label = document.createElement('small');
        label.textContent = 'No.';
        edition.replaceChildren(label, n);
      }
    };
    // 从按下的位置牵出一束细丝，松开后的第一阵风沿同一个方向。
    const thread = stage.querySelector('.p-pull');
    const filaments = Array.from({ length: 15 }, (_, i) => {
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('stroke', i % 6 === 0 ? 'var(--p-ink)' : 'var(--p-blue)');
      path.setAttribute('stroke-width', i % 4 === 0 ? '1.45' : '.82');
      thread.append(path);
      return path;
    });
    const issue = new MutationObserver(update);
    issue.observe(number, { childList: true, subtree: true, characterData: true });
    update();
    const date = new Date();
    stage.querySelector('.p-date').textContent = [date.getFullYear(), date.getMonth() + 1, date.getDate()]
      .map((n) => String(n).padStart(2, '0'))
      .join('.');
    document.body.append(stage);
    running = true;
    root.classList.add('press-wait', 'press-open');
    stage.showModal();
    const enter = stage.querySelector('.p-enter'),
      skip = stage.querySelector('.p-skip');
    const abort = new AbortController();
    const listen = (el, ev, fn, passive = false) =>
      el.addEventListener(ev, fn, { capture: true, passive, signal: abort.signal });
    let w, h, ratio, colors, print, particles;
    let frame = 0,
      started = 0,
      activated = 0,
      limit = 0,
      last = 0,
      lastPaint = 0;
    let finished = false,
      opened = false,
      printed = false,
      origin = null,
      down = null,
      direction = 1,
      slope = -0.15;
    const point = { x: -500, y: -500, tx: -500, ty: -500, vx: 0, vy: 0, force: 0, inside: false };
    let handed = false;
    const release = () => {
      if (opened) return;
      opened = true;
      root.classList.remove('press-wait', 'press-flow');
      const fn = ctrl.ready;
      ctrl.ready = null;
      fn?.();
      if (!handed) window.HUB?.wind?.instance?.wake?.();
    };
    function finish() {
      if (finished) return;
      finished = true;
      running = false;
      clearTimeout(limit);
      cancelAnimationFrame(frame);
      abort.abort();
      issue.disconnect();
      stage.close();
      stage.remove();
      root.classList.remove('press-open');
      release();
      try {
        sessionStorage.setItem(sessionKey, '1');
      } catch {}
    }

    function fit() {
      if (finished || activated) return;
      w = stage.offsetWidth;
      h = stage.offsetHeight;
      ratio = Math.min(devicePixelRatio || 1, 2, Math.sqrt(3800000 / Math.max(w * h, 1)));
      type.width = Math.round(w * ratio);
      type.height = Math.round(h * ratio);
      const traceRatio = Math.min(ratio, Math.sqrt(1650000 / Math.max(1, w * h)));
      canvas.width = Math.round(w * traceRatio);
      canvas.height = Math.round(h * traceRatio);
      ctx.setTransform(traceRatio, 0, 0, traceRatio, 0, 0);
      const css = getComputedStyle(stage);
      colors = {
        ink: css.getPropertyValue('--p-ink').trim(),
        blue: css.getPropertyValue('--p-blue').trim(),
        deep: root.dataset.theme === 'dark' ? '#445fff' : '#2142fa',
      };
      print = typeset(type, block, ratio, colors.ink);
      printed = false;
    }

    function begin(x, y, dx = 0, dy = 0) {
      if (finished || origin) return;
      origin = { x, y, when: performance.now() };
      direction = dx < -10 ? -1 : 1;
      const dist = Math.hypot(dx, dy);
      if (dist > 12) slope = (0.72 * dy) / dist;
      stage.classList.add('leave');
      stage.classList.remove('pull');
      // 只在有明确操作后设置故障超时。等待互动的时间不受限制。
      limit = setTimeout(finish, 3400);
    }

    function draw(now) {
      frame = 0;
      if (finished || document.hidden) return;
      const ms = Math.max(0, now - started);
      // 无人操作时让风缓慢流动，静止时降低重绘频率。
      if (
        !origin &&
        ms > 900 &&
        now - lastPaint < 31 &&
        !down &&
        Math.hypot(point.tx - point.x, point.ty - point.y) < 1
      ) {
        frame = requestAnimationFrame(draw);
        return;
      }
      lastPaint = now;
      const dt = Math.min(0.05, Math.max(0, (now - last) / 1000));
      last = now;
      const follow = 1 - Math.exp(-dt * 12);
      point.vx = (point.tx - point.x) / 120;
      point.vy = (point.ty - point.y) / 120;
      point.x += (point.tx - point.x) * follow;
      point.y += (point.ty - point.y) * follow;
      const wanted = origin ? 0 : down ? 1.6 : point.inside ? Math.min(1, 0.32 + Math.hypot(point.vx, point.vy)) : 0;
      point.force += (wanted - point.force) * follow;
      if (!printed) {
        const stamp = ms + (origin ? Math.max(0, now - origin.when) * 2 : 0);
        print(stamp);
        printed = stamp >= 800;
      }
      // 提前点击也要得到完整的字形，不能采到一个尚未升起的空字版。
      if (origin && printed && !activated) {
        activated = now;
        particles = scatter(type, ratio, w, h, origin, direction, slope);
        stage.classList.add('gust');
      }
      const p = activated ? clamp((now - activated) / 2070) : 0;
      if (p >= 1) {
        finish();
        return;
      }
      ctx.clearRect(0, 0, w, h);
      if (!handed) {
        const transfer = p >= 0.367;
        const lines = drawWind(ctx, w, h, ms * 0.001, point, direction, slope, p, colors, transfer);
        if (transfer) {
          handed = true;
          root.classList.add('press-flow');
          const field = window.HUB?.wind?.instance;
          field?.receive?.(lines, direction);
          field?.wake?.();
        }
      }
      if (!opened && p >= 0.475) release();
      if (particles) {
        particles(ctx, p, dt, colors.ink, colors.blue);
        stage.style.setProperty('--veil', 1 - ease(0.26, 0.475, p));
      }
      frame = requestAnimationFrame(draw);
    }
    function cursor(e) {
      if (origin || !e.isPrimary) return;
      if (!point.inside) {
        point.x = e.clientX;
        point.y = e.clientY;
      }
      point.inside = true;
      point.tx = e.clientX;
      point.ty = e.clientY;
      if (down) {
        const x = e.clientX - down.x,
          y = e.clientY - down.y,
          length = Math.hypot(x, y);
        const bulge = Math.min(82, length * 0.18);
        thread.style.transform = `translate(${down.x}px,${down.y}px) rotate(${Math.atan2(y, x)}rad)`;
        thread.style.opacity = 0.87 * ease(6, 80, length);
        filaments.forEach((path, i) => {
          const s = i / 14 - 0.5;
          path.setAttribute(
            'd',
            `M0 0 C${length * 0.34} ${(s * 2.4 - 0.85) * bulge} ${length * 0.63} ${(0.67 - s * 1.63) * bulge} ${length} ${s * 10}`
          );
        });
      }
      stage.style.setProperty('--aim-x', (e.clientX / innerWidth - 0.5) * 20 + 'px');
      stage.style.setProperty('--aim-y', (e.clientY / innerHeight - 0.5) * 18 + 'px');
    }
    function resetPull() {
      down = null;
      stage.classList.remove('pull');
      point.inside = false;
      thread.style.opacity = 0;
    }
    listen(stage, 'pointermove', cursor);
    listen(stage, 'pointerleave', () => {
      if (!down) point.inside = false;
    });
    listen(stage, 'pointerdown', (e) => {
      if (!e.isPrimary || e.button !== 0 || origin || e.target.closest('button')) return;
      cursor(e);
      down = { x: e.clientX, y: e.clientY, id: e.pointerId };
      stage.classList.add('pull');
      stage.setPointerCapture(e.pointerId);
    });
    listen(stage, 'pointerup', (e) => {
      if (down?.id !== e.pointerId) return;
      begin(down.x, down.y, e.clientX - down.x, e.clientY - down.y);
      resetPull();
    });
    listen(stage, 'pointercancel', resetPull);
    listen(window, 'blur', (e) => {
      if (e.target === window) resetPull();
    });
    listen(stage, 'click', (e) => {
      e.stopPropagation();
      if (e.target.closest('.p-skip')) {
        finish();
        return;
      }
      if (e.target.closest('.p-enter') || !e.detail) begin(innerWidth * 0.3, innerHeight * 0.58);
      else begin(e.clientX, e.clientY);
    });
    let wheel = 0,
      previous = 0;
    listen(window, 'wheel', (e) => {
      if (e.ctrlKey) return;
      e.preventDefault();
      e.stopPropagation();
      if (origin) return;
      if (e.timeStamp - previous > 220) wheel = 0;
      previous = e.timeStamp;
      wheel += Math.abs(e.deltaY) * (e.deltaMode ? 32 : 1);
      if (wheel >= 36) begin(e.clientX, e.clientY, 64, e.deltaY > 0 ? -30 : 30);
    });
    listen(window, 'keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Tab') {
        stage.classList.add('keyed');
        e.preventDefault();
        (document.activeElement === skip ? enter : skip).focus();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        finish();
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        if (e.repeat) return;
        if (document.activeElement === skip) finish();
        else begin(innerWidth * 0.3, innerHeight * 0.58);
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') e.preventDefault();
    });
    listen(stage, 'cancel', finish);
    listen(window, 'hashchange', finish);
    listen(reduced, 'change', finish);
    listen(document, 'visibilitychange', () => {
      cancelAnimationFrame(frame);
      if (document.hidden) resetPull();
      else if (started && !finished) frame = requestAnimationFrame(draw);
    });
    listen(window, 'resize', () => {
      if (started) fit();
    });
    const fonts = Promise.all([
      document.fonts.load('160px Smiley', 'AI HUB'),
      document.fonts.load('italic 44px Instr'),
    ]);
    Promise.race([fonts.catch(() => {}), new Promise((done) => setTimeout(done, 240))]).then(() => {
      if (finished) return;
      fit();
      stage.classList.add('run');
      last = started = performance.now();
      frame = requestAnimationFrame(draw);
    });
    fonts.then(
      () => {
        if (started) fit();
      },
      () => {}
    );
  }

  function available() {
    replay.hidden = !eligible();
  }
  available();
  reduced.addEventListener?.('change', available);
  replay.addEventListener('click', play);
  if (
    !location.hash.replace(/^#\/?$/, '') &&
    !params.has('go') &&
    params.get('intro') !== '0' &&
    (!seen || params.get('intro') === '1')
  )
    play();
})();
