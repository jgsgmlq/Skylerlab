// ui.js — 全景、探索、漂流、索引和足迹。阅读沿用主站底片。
// 每次「去一处」都走 go()：来路加一站、镜头沿路飞过去、到了以后给出下一站。

import * as THREE from 'three';
import { neighbours, saveVisit, loadFootprints } from './logic.js';
import { openInHub, openTextPage } from './hub-frame.js';
import { createLibrary } from './library.js';

const ESC = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const fmt = (n) => (n < 10 ? '0' + n : String(n));
const $ = (s) => document.querySelector(s);
export const homePose = () => ({
  target: new THREE.Vector3(0, 14.6, 0), yaw: -.18, pitch: .32, dist: window.innerWidth < 700 ? 73 : 64,
});
export function createUI(app) {
  const { world, cam, trail, terrain, reduce } = app;
  const S = {
    state: 'intro', active: null, trailIds: [], next: [],
    paused: false, drift: false, autoDrift: false, lastInput: performance.now(),
    pending: null, recent: [], footprints: loadFootprints(),
  };
  const body = document.body;

  // ── 状态 ───────────────────────────────────────────────────────────────
  function reframe() {
    const desktop = window.innerWidth > 850 || (window.innerHeight <= 575 && window.innerWidth > window.innerHeight);
    const exploreShift = desktop ? -($('#next').offsetWidth + Math.max(24, (innerWidth-1120)/2))/(2*innerWidth) : 0;
    app.setViewShift(S.state==='explore' ? exploreShift : 0);
  }
  function setState(name) {
    S.state = name;
    body.dataset.state = name;
    $('#labels').inert = name === 'drift';
    reframe();
    if (!S.gusting) terrain.setRibbon(0);
    if (name === 'landscape') {
      S.active = null; S.next = []; S.pending = null;
      trail.clearNext(); renderTitle(); renderNext();
    }
    if (name === 'drift') trail.clearNext();
  }
  function renderTitle() {
    $('#step').textContent = S.state === 'landscape' ? '全景' : '第 '+fmt(S.trailIds.length)+' 步';
    const bar = $('#trailbar');
    bar.innerHTML = S.trailIds.map((id, i) => {
      const c = world.byId[id];
      return `${i ? '<i class="dash">/</i>' : ''}<button class="stop${i===S.trailIds.length-1 ? ' now' : ''}" data-back="${i}"><i>${fmt(i+1)}</i>${ESC(c.name)}</button>`;
    }).join('');
    bar.scrollLeft=bar.scrollWidth;
  }
  const posOf = (c) => ({ x: c.x, z: c.z });

  // ── 去一处 ─────────────────────────────────────────────────────────────
  function go(card, via = '起点') {
    touch(); dismiss();
    const prev = S.active;
    const hub = window.WANDER_HUB;   // 路线在 Hub 里是收着的（从外面进了地形图）：这一站新开一条
    S.trailIds = (hub && hub.S && !hub.S.routeKeep ? [] : S.trailIds).concat(card.id).slice(-15);
    S.active = card; S.next = []; S.pending = card;
    S.recent = S.recent.concat(card.id).slice(-6);
    if (S.state !== 'drift') setState('explore');
    body.classList.add('travelling');
    terrain.setFocus(card.x, card.z, true);   // 字云在这张卡周围让开
    trail.setTrail(S.trailIds.map((id) => posOf(world.byId[id])));
    trail.clearNext(); renderNext(); renderTitle();
    const T = new THREE.Vector3(card.x, world.heightAt(card.x, card.z) + 1.1, card.z);
    const from = prev || { x: cam.cur.target.x, z: cam.cur.target.z };
    const ang = Math.atan2(card.x - from.x, card.z - from.z);
    const side = S.trailIds.length % 2 ? 1 : -1;
    const offset = Math.atan2(Math.sin(ang+side*1.1-cam.cur.yaw), Math.cos(ang+side*1.1-cam.cur.yaw));
    const yaw = cam.cur.yaw + Math.max(-1.2,Math.min(1.2,offset));
    cam.flyTo(T, {
      yaw, pitch: S.drift ? 0.2 + (S.trailIds.length % 3) * 0.05 : 0.33, dist: S.drift ? 26 + (S.trailIds.length % 4) * 5 : 21,
      dur: reduce ? 0.01 : S.drift ? S.driftDur || 10 : 1.65, arc: side * (S.drift ? 1.4 : 0.9), ridge: S.drift,
      onArrive: () => arrive(card, via, prev),
    });
  }
  function arrive(card, via, prev) {
    S.pending = null;
    body.classList.remove('travelling');
    S.footprints = saveVisit({ id: card.id, via, from: prev ? prev.id : null });   // 本机的「走过」记号（索引里用）；路线本身记在 Hub 的那一本账里
    // 为什么在这里：来处的话。从文字页回来看地貌时 via 是空的，去同一条路线里读这一站原来写的为什么
    const hub = window.WANDER_HUB;
    let why = via, prevName = prev ? prev.name : '';
    if (hub && hub.route) {
      S.trailIds = hub.route.arrive(card.id, card.name, via).filter((id) => world.byId[id]);
      trail.setTrail(S.trailIds.map((id) => posOf(world.byId[id])));
      const t = hub.S.trail, i = t.length - 1;
      if (!why && t[i] && t[i].step.id === card.id && t[i].via) why = t[i].via.label;
      if (!prevName) for (let j = i - 1; j >= 0; j--) if (t[j] && t[j].step.kind === 'card') { prevName = t[j].step.label; break; }
    }
    S.why = whyText(why, prevName);
    if (S.gusting) { S.gusting = false; terrain.setRibbon(0); }
    if (S.state === 'drift') { showDriftNote(card); clearTimeout(arrive.t); arrive.t = setTimeout(driftNext, 4200); return; }
    recommend(card, prev);
  }
  // 「为什么在这里」那一行的话：随风带来的、自己挑的、从上一张的下一站来的……
  const cut = (s, n) => (s.length > n ? s.slice(0, n) + '…' : s);
  function whyText(v, prevName) {
    const who = prevName ? `上一站「${cut(prevName, 16)}」` : '';
    if (!v) return '这是这次的起点';
    if (v === '随风来到') return '随风把你带到这儿';
    if (v === '起点') return '你自己在索引里挑的';
    if (/^(共用|都用在|同一支)/.test(v)) return `${who ? who + '的' : ''}下一站：${v}`;
    if (v === '下一站') return `${who ? who + '的' : ''}下一站`;
    if (v === '在条上点到的') return `在文字页的横条上从「${cut(prevName, 16)}」点过来`;
    if (v === '阅读这张卡') return '在地形图上读到这张卡';
    return v;
  }
  function recommend(card, prev) {
    const nb = neighbours(world.cards, card, prev ? prev.id : null, S.trailIds.length);
    S.next = nb;
    trail.setNext(card, nb.slice(0, 3).map((n) => n.card));
    renderNext(card, prev);
    renderTitle();
  }
  function renderNext(card, prev) {
    const el = $('#next');
    if (!card || !S.next.length || S.state === 'drift') { el.classList.remove('on'); return; }
    el.scrollTop = 0;
    el.innerHTML = `<div class="why"><span class="k mono">为什么在这里</span><p>${ESC(S.why || '')}</p></div>
      <div class="h"><span>下一站</span><span class="mono">按 1–${S.next.length} 前往</span></div>
      <ol class="stops">${S.next.map((n, i) => `<li><button data-go="${ESC(n.card.id)}"><span class="why mono ${n.reasons[0].kind}">${n.reasons.map((r) => ESC(r.label)).join(' · ')}</span><span class="nm">${ESC(n.card.name)}</span><span class="tease">${ESC(n.card.lead)}</span><i class="key mono">${i + 1}</i></button></li>`).join('')}</ol>
      <button class="go-random" data-act="gust">随风去一处　↗</button>
      <button class="tp" data-act="textpage">去文字页接着走　↗</button>`;
    el.classList.add('on');
  }
  function backTo(i) {
    const id = S.trailIds[i]; const c = world.byId[id]; if (!c) return;
    if (i===S.trailIds.length-1 && S.active===c) { read(c); return; }
    S.trailIds = S.trailIds.slice(0, i);
    if (window.WANDER_HUB && window.WANDER_HUB.route) window.WANDER_HUB.route.back(i);   // 同一条路线：后面的站也不要了
    go(c, '回到来路上的第 ' + (i + 1) + ' 步');
  }
  function goNext(i) { const n = S.next[i]; if (!n) return; go(n.card, n.reasons.map((r) => r.label).join(' · ')); }

  // 顺风去一处：另一片大陆里今天新长的一张，织物扫过来，线条剥离，再落下去
  function gust() {
    const cur = S.active;
    const pool = world.cards.filter((c) => (!cur || c.id !== cur.id) && (!cur || c.branch !== cur.branch) && !S.recent.includes(c.id));
    // 有镜头时落到镜头选中的卡里（先挑今天新长的）；没有镜头和原来一样
    const picked = app.lens && app.lens.current() ? pool.filter((c) => app.lens.state().ids.has(c.id)) : [];
    const base = picked.length ? picked : pool;
    const fresh = base.filter((c) => c.new);
    const card = (fresh.length ? fresh : base)[Math.floor(Math.random() * (fresh.length ? fresh.length : base.length))] || world.cards[0];
    const from = cur ? [cur.x, cur.z] : [cam.cur.target.x, cam.cur.target.z];
    if (!reduce && !app.paused) terrain.gust(from, [card.x, card.z]);
    S.gusting = !reduce && !app.paused;
    if (S.gusting) terrain.setRibbon(0.22, [card.x - 10, 22, card.z + 6]);   // 织物扫到要去的那座山上
    S.lastInput = performance.now();
    go(card, '随风来到');
  }
  function startRandom() {
    const seen = new Set(S.footprints.visits.map(v=>v.id));
    const un = world.cards.filter(c=>!c.opened && !seen.has(c.id));
    if (!un.length) toast('已走过全部卡片，随机重访一处。');
    const card = (un.length ? un : world.cards)[Math.floor(Math.random() * (un.length ? un.length : world.cards.length))];
    go(card, '从这里出发');
  }

  // ── 阅读 ───────────────────────────────────────────────────────────────
  function read(card) {
    dismiss();
    if (S.pending) cam.interrupt();
    openInHub(card.id);
  }

  // 页面带进来的路线（从文字页的「看地貌」或「我的 › 足迹」来）：接上，地上画出来；从别处进来是空的
  function adoptRoute(ids) {
    S.trailIds = (ids || []).filter((id) => world.byId[id]);
    trail.setTrail(S.trailIds.map((id) => posOf(world.byId[id])));
    renderTitle();
  }

  // ── 全景 ───────────────────────────────────────────────────────────────
  function home(animate = true) {
    if (S.drift) stopDrift(false);
    S.gusting = false;
    body.classList.remove('navigating', 'travelling');
    setState('landscape');
    terrain.setFocus(0, 0, false);
    cam.moveTo(homePose(), animate && !reduce ? 1.8 : 0.01);
  }

  // ── 漂流 ───────────────────────────────────────────────────────────────
  function showDriftNote(card) {
    const el = $('#drift-note');
    el.innerHTML = `<span class="k mono">${ESC(card.branchName)} › ${ESC(card.subName)}</span><em>${ESC(card.name)}</em><p>${ESC(card.lead)}</p>`;
    el.classList.add('on');
    clearTimeout(showDriftNote.t);
    showDriftNote.t = setTimeout(() => el.classList.remove('on'), 5200);
  }
  function driftNext() {
    if (!S.drift) return;
    const cur = S.active;
    const here = cam.cur.target;
    const pool = world.cards.filter((c) => (!cur || (c.id !== cur.id && !S.recent.includes(c.id))) && (!cur || c.branch !== cur.branch || Math.random() < 0.5));
    if (!pool.length) return;
    S.driftDur = 9 + Math.random() * 4;
    // 离现在 25 到 80 单位、站得稳的优先
    const w = pool.map((c) => { const d = Math.hypot(c.x - here.x, c.z - here.z); return { c, w: (0.3 + c.support01) * (d > 25 && d < 80 ? 1 : 0.3) }; });
    const total = w.reduce((a, x) => a + x.w, 0);
    let r = Math.random() * total, card = w[0].c;
    for (const x of w) { r -= x.w; if (r <= 0) { card = x.c; break; } }
    go(card, '漂流经过');
  }
  function startDrift() {
    if (S.drift) return;
    dismiss();
    S.gusting=false;
    S.drift = true; setState('drift'); trail.setTrail([]); S.trailIds = []; renderTitle();
    document.querySelector('[data-act="drift"]').classList.add('on');
    driftNext();
  }
  function stopDrift(goHome = true) {
    if (!S.drift) return;
    touch(); clearTimeout(arrive.t); clearTimeout(showDriftNote.t);
    S.drift = false; $('#drift-note').classList.remove('on');
    document.querySelector('[data-act="drift"]').classList.remove('on');
    if (goHome) home(true);
    else {
      setState(S.active ? 'explore' : 'landscape');
      if (!S.pending && S.active) recommend(S.active,world.byId[S.trailIds.at(-2)]);
    }
  }

  // ── 索引和偏好设置 ────────────────────────────────────────────────────
  const library = createLibrary({world, S, close: () => toggleIndex(false), select(card) {
    toggleIndex(false);
    go(card, '从索引来到');
  }, toast});
  const inIndex = () => $('#index').classList.contains('on');
  function toggleIndex(force = !inIndex()) {
    if (force) {
      dismiss();
      if (S.drift) stopDrift(true);
      library.open();
    } else library.hide();
    S.lastInput = performance.now();
    $('#nav [data-act="index"]').setAttribute('aria-expanded', String(force));
  }
  function setMode(m) {
    terrain.setMode(m);
    document.querySelectorAll('[data-mode]').forEach(b => {
      const on = Number(b.dataset.mode) === m;
      b.classList.toggle('on',on);
      b.setAttribute('aria-pressed',String(on));
    });
  }
  function setTheme(name) {
    document.documentElement.dataset.theme = name;
    terrain.setTheme(name, 0);


    document.dispatchEvent(new CustomEvent('wander:theme', { detail: name }));
  }
  function setPaused(p) {
    S.paused = p; app.paused = p;
    body.classList.toggle('paused',p);
    $('[data-act="pause"]').setAttribute('aria-checked',String(p));
  }
  function setAuto(on) {
    S.autoDrift = on;
    $('[data-act="auto"]').setAttribute('aria-checked',String(on));
    try { localStorage.setItem('wander3d.auto',String(on)); } catch {}
  }
  function updateInput() {
    document.querySelectorAll('[data-input]').forEach(b => {
      const on = b.dataset.input === cam.inputMode;
      b.classList.toggle('on',on);
      b.setAttribute('aria-pressed',String(on));
    });
    $('#device-note').textContent = cam.inputMode === 'mouse' ? '滚轮缩放，按住 Shift 拖动平移。' :
      cam.inputMode === 'trackpad' ? '双指滑动平移，捏合或按住 Option 滑动缩放。' :
      cam.isMac ? 'Mac 上优先按触控板处理。使用外接滚轮时可切换到鼠标。' : '自动识别滚动方式。若滑动时意外缩放，可切换到触控板。';
  }
  let openPanel = null;
  function dismiss(focus = false) {
    if (!openPanel) return;
    openPanel.hidden = true;
    const b = openPanel.id === 'guide' ? $('#help') : $('#nav [data-act="settings"]');
    b.setAttribute('aria-expanded','false');
    if (focus) b.focus({preventScroll:true});
    openPanel = null;
  }
  function togglePanel(panel, trigger) {
    const opening = openPanel !== panel;
    dismiss();
    if (!opening) return;
    openPanel = panel; panel.hidden = false;
    trigger.setAttribute('aria-expanded','true');
    panel.querySelector('button').focus({preventScroll:true});
  }
  function toast(msg) {
    const t = $('#toast'); t.textContent = msg; t.classList.add('on');
    clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove('on'), 2400);
  }

  function onAct(act) {
    if (!['settings','help','pause','auto','dismiss'].includes(act)) dismiss();
    switch (act) {
      case 'random': startRandom(); break;
      case 'gust': gust(); break;
      case 'textpage': if (S.active && S.active.id) openTextPage(S.active.id); break;   // 去文字页接着走：门在地形图这一侧
      case 'drift': if (S.drift) stopDrift(true); else startDrift(); break;
      case 'pause': setPaused(!S.paused); toast(S.paused?'已暂停环境动效':'已恢复环境动效'); break;
      case 'reset': home(true); break;
      case 'theme': window.WANDER_HUB.setTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light',true); break;
      case 'fullscreen': {
        const root = $('#stage');
        const result = document.fullscreenElement ? document.exitFullscreen() : root.requestFullscreen?.();
        if (!result) toast('当前浏览器不支持全屏。');
        else result.catch(()=>toast('当前浏览器不允许全屏。'));
        break;
      }
      case 'settings': togglePanel($('#settings'),$('#nav [data-act="settings"]')); break;
      case 'help': togglePanel($('#guide'),$('#help')); break;
      case 'dismiss': dismiss(true); break;
      case 'index': toggleIndex(); break;
      case 'auto': setAuto(!S.autoDrift); break;
      case 'zoom-in': cam.zoomBy(.82); break;
      case 'zoom-out': cam.zoomBy(1/.82); break;
    }
  }

  function touch() { S.lastInput = performance.now(); }
  document.addEventListener('pointerdown', e => {
    touch();
    if (openPanel && !e.target.closest('.popover,[data-act="settings"],#help')) dismiss();
  });
  document.addEventListener('wheel', touch, {passive:true});
  document.addEventListener('pointermove', touch, {passive:true});
  document.addEventListener('fullscreenchange', () => {
    const b = $('[data-act="fullscreen"]');
    b.title = document.fullscreenElement ? '退出全屏' : '全屏';
    b.setAttribute('aria-label', b.title);
  });
  document.addEventListener('click', e => {
    if (e.target.closest('#index')) return;
    touch();
    const el = e.target.closest('button');
    if (!el) return;
    const {act,mode,input,go:dest,back} = el.dataset;
    if (act) onAct(act);
    else if (mode !== undefined) setMode(Number(mode));
    else if (input) { cam.setInputMode(input); updateInput(); }
    else if (dest) goNext(S.next.findIndex(n => n.card.id === dest));
    else if (back !== undefined) backTo(Number(back));
  });
  document.addEventListener('keydown', e => {
    if (e.isComposing || e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
    touch();
    const k = e.key.toLowerCase();
    if (k === 'escape') {
      if (inIndex()) toggleIndex(false);
      else if (openPanel) dismiss(true);
      else if (S.drift) stopDrift(true);
      else if (S.state === 'explore' || body.classList.contains('navigating')) home(true);
      else if (S.state === 'landscape' && app.lens && app.lens.current()) app.lens.clear();   // 全景下 Esc 先退掉镜头
      return;
    }
    if (e.target.matches('input,textarea') || inIndex()) return;
    if (k === ' ' && e.target.matches('button:focus-visible')) return;
    if (S.drift) { if (k===' ' || k==='d') stopDrift(true); return; }
    if (/^[1-5]$/.test(k) && S.next.length) { goNext(Number(k)-1); return; }
    if (k==='m') setMode((terrain.mode+1)%3);
    else {
      const action = {' ':'gust',t:'theme',d:'drift',p:'pause','+':'zoom-in','=':'zoom-in','-':'zoom-out','_':'zoom-out','0':'reset',r:'reset',i:'index','?':'help'}[k];
      if (action) { e.preventDefault(); if (!e.repeat || action.startsWith('zoom')) onAct(action); }
    }
  });
  cam.onGrab = () => {
    touch(); dismiss();
    if (S.drift) stopDrift(false);
    if (S.pending) arrive(S.pending, '接管镜头', world.byId[S.trailIds.at(-2)]);
  };
  const index = $('#index');
  const covered = () => index.classList.contains('on');
  const compass = $('#compass'), coords = $('#coords');
  let homeView = homePose();
  window.addEventListener('resize', () => { homeView = homePose(); });
  const plus = $('[data-act="zoom-in"]'), minus = $('[data-act="zoom-out"]');
  let prevAngle = null;
  function tick() {
    if (body.classList.contains('dragging') !== cam.dragging) body.classList.toggle('dragging',cam.dragging);
    if (S.state === 'landscape' && !body.classList.contains('navigating') && !cam.tween) {
      const home = homeView, t = cam.want;
      if (t.target.distanceToSquared(home.target)>1 || Math.abs(t.dist-home.dist)>5 ||
          Math.abs(t.pitch-home.pitch)>.025 || Math.cos(t.yaw-home.yaw)<.9992) body.classList.add('navigating');
    }
    if (S.autoDrift && !app.paused && !openPanel && S.state==='landscape' && !S.pending && !cam.dragging && performance.now()-S.lastInput>45000 && !inIndex()) startDrift();
    const angle = cam.cur.yaw.toFixed(3);
    if (angle !== prevAngle) { compass.style.setProperty('--angle',angle+'rad'); prevAngle=angle; }
    const t = cam.cur.target;
    const text = 'X '+t.x.toFixed(1)+'   Z '+t.z.toFixed(1);
    if (coords.textContent!==text) coords.textContent=text;
    if (plus.disabled !== (cam.want.dist<=9)) plus.disabled=cam.want.dist<=9;
    if (minus.disabled !== (cam.want.dist>=150)) minus.disabled=cam.want.dist>=150;
  }

  setPaused(false);
  updateInput();
  try { S.autoDrift = !reduce && localStorage.getItem('wander3d.auto') === 'true'; } catch {}
  $('[data-act="auto"]').setAttribute('aria-checked',String(S.autoDrift));
  return { S, setState, go, adoptRoute, read, home, gust, whyHere: () => S.why || '', startDrift, stopDrift, setMode, setTheme, setPaused, toggleIndex, covered, tick, toast, arrive, renderTitle, reframe, backTo, trailSet: () => new Set(S.trailIds) };
}
