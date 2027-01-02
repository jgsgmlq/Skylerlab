// entrance.js — 进空间的动效。探索、资料库、课题、成果共用一套骨架，各有自己的节拍。
// 只在搭一页时调：H.enter(空间的区块, { rows, by, step, from, cap, depth })。位置不动的重画调 H.enter(区块)，骨架撤掉。
// 骨架在 style.css 的「进空间的动效」一块：.enter 加上以后，标题在遮罩里升上来，切换词一个接一个顶出来，词下的粗线从左画出，
// 名单里的行（.up）按各自的节拍在自己的行框里从下往上顶出来。减弱动效或 ?still=1 时不加 .enter，全在位。
(function () {
  const H = window.HUB;
  if (!H) return;
  const REDUCE = () => H.REDUCE || document.documentElement.classList.contains('no-scrub');
  const depthOf = (el) => {
    const m = /\bd(\d+)\b/.exec(el.className);
    return m ? +m[1] : 0;
  };
  const timers = new WeakMap();
  function enter(host, o) {
    host.classList.remove('enter', 'settled');
    clearTimeout(timers.get(host));
    if (!o) return;
    const rows = [...host.querySelectorAll(o.rows)];
    // 名单里的行由动画带到在位，不进 IntersectionObserver；.in 只给 .rv 的行加（别的行加了会命中页头的 t-fade）。
    // 行框是遮罩（overflow hidden），行里的东西先整行高挪到框外（--lift），到拍子再升进来。
    // o.fade 给高的大块（课题、成果的一行 174 到 253 像素，里面是 34 的大字）：不整个从底线下顶上来（那样是一块一块闪），改成整行浮 40 像素上来、同时淡入
    rows.forEach((r) => {
      r.classList.add('up');
      if (o.fade) r.classList.add('fade');
      if (r.classList.contains('rv')) r.classList.add('in');
      r.style.setProperty('--lift', `${Math.ceil(r.offsetHeight)}px`);
    });
    if (REDUCE()) return;
    host.classList.add('enter');
    // 标题进遮罩；切换词一个一个进遮罩
    const h = host.querySelector('.lib-top .lib-h');
    if (h && !h.querySelector('.inner')) h.innerHTML = `<span class="inner">${h.innerHTML}</span>`;
    host.querySelectorAll('.lib-switch > a').forEach((a, i) => {
      const m = document.createElement('span');
      m.className = 'm';
      m.style.setProperty('--n', i);
      a.before(m);
      m.append(a);
    });
    // 行的序号 --i，按 step 一拍一拍往后排：一行一个；或者按层，深一层的序号大（一层 = depth 拍），同一层一支一拍
    if (o.by === 'depth') {
      const seen = new Map();
      rows.forEach((r) => {
        const d = depthOf(r),
          k = seen.get(d) || 0;
        seen.set(d, k + 1);
        r.style.setProperty('--i', d * (o.depth || 4) + Math.min(k, 8));
      });
    } else rows.forEach((r, i) => r.style.setProperty('--i', Math.min(i, o.cap || 14)));
    // 视口附近会真的看到动画的行标 .near：它们的元素预先提层（will-change），Chrome 不用在动画中间临时一提一拆，那一提一拆会整段卡住两三百毫秒
    const bottom = host.getBoundingClientRect().bottom + 240;
    let maxI = 0;
    rows.forEach((r) => {
      if (r.getBoundingClientRect().top < bottom) r.classList.add('near');
      maxI = Math.max(maxI, +r.style.getPropertyValue('--i') || 0);
    });
    timers.set(
      host,
      setTimeout(() => host.classList.add('settled'), (o.from || 400) + maxI * (o.step || 40) + 700)
    ); // 最长的那一行落定以后层放掉
    host.style.setProperty('--step', `${o.step || 40}ms`);
    host.style.setProperty('--from', `${o.from || 400}ms`);
    // 切换词里的数从 0 数一遍
    host.querySelectorAll('[data-count]').forEach(countUp);
  }
  // 0.9 秒数到位。数之前先把宽度留好，词不跳
  function countUp(el) {
    const target = +el.dataset.count,
      unit = el.dataset.unit || '',
      fmt = (v) => Math.round(v).toLocaleString('zh-CN') + unit;
    el.style.minWidth = `${Math.round(target).toLocaleString('zh-CN').length}ch`;
    const t0 = performance.now(),
      dur = 900,
      tick = (now) => {
        const k = Math.min(1, (now - t0) / dur),
          e = 1 - Math.pow(1 - k, 3);
        el.textContent = fmt(target * e);
        if (k < 1) requestAnimationFrame(tick);
      };
    el.textContent = fmt(0);
    requestAnimationFrame(tick);
  }
  H.enter = enter;
})();
