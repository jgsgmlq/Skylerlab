// 同源地图与 Hub 的边界。相机、滚轮和触屏事件都留在地图文档内。
let bridge;

export function openInHub(id) {
  return bridge?.open(id) ?? false;
}

// 去文字页接着走：地形图这一侧的门，带着现在这张卡
export function openTextPage(id) {
  return bridge?.textPage(id) ?? false;
}

export function initBridge() {
  const hub = window.WANDER_HUB, frame = window.frameElement;
  if (!hub || !frame || bridge) return;
  const doc = frame.ownerDocument, host = doc.defaultView;
  const explore = doc.getElementById('explore');
  const sheet = doc.getElementById('sheet'), reader = doc.getElementById('sheet-body');
  const palette = doc.getElementById('palette'), scrim = doc.getElementById('cscrim');
  const navToggle = doc.getElementById('nav-toggle');
  const map = window.__wander; // 无 WebGL 时仍使用同一套原生阅读和键盘操作
  const spaces = ['home', 'explore', 'topics', 'lib', 'studio'];
  const controller = new AbortController();
  const { signal } = controller;
  const attached = () => frame.isConnected && frame.contentWindow === window;
  const here = () => attached() && !explore.hidden && host.location.hash === '#/exp/wander';
  let returnTo = null;

  // 切换全屏时可能已换页，不能把上一页的操作带到下一页。
  function outside(action) {
    if (!document.fullscreenElement) return action();
    document.exitFullscreen().then(() => { if (here()) action(); })
      .catch(() => hub.toast('请先退出全屏。'));
  }

  function remember(panel) {
    returnTo = { panel, element: document.activeElement };
  }

  function open(id) {
    if (!here() || !id) return false;
    outside(() => {
      remember(sheet);
      hub.openCard(id, frame);
    });
    return true;
  }

  // 「更多入口」：Hub 用底片画五个起点和关联；记下回这里，Esc 和返回都回地图
  function panel() {
    if (!here() || typeof hub.explore?.entrances !== 'function') return false;
    outside(() => { remember(sheet); hub.explore.entrances(); });
    return true;
  }
  window.__wanderPanel = panel;

  function textPage(id) {
    if (!here() || !id || typeof hub.enterStroll !== 'function') return false;
    outside(() => {
      if (!sheet.hidden || returnTo?.panel === sheet) hub.closeSheet();
      returnTo = null;
      hub.enterStroll(id, 'explore', true);   // keep：接着走同一条路线
    });
    return true;
  }

  // 地形图上读卡：卡片头上第一行写「为什么在这里」，和右栏同一条。正文每次重画都可能把它冲掉，所以在 sync 里补
  function whyLine() {
    if (!map || !map.whyHere || reader.querySelector('[data-why-here]')) return;
    const text = map.whyHere(); if (!text) return;
    const sub = reader.querySelector('.sub'); if (!sub) return;
    sub.insertAdjacentHTML('afterend', `<p class="whyhere mono" data-why-here="1"><span>为什么在这里</span>${text.replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]))}</p>`);
  }

  function restoreFocus() {
    const { element, panel } = returnTo;
    returnTo = null;
    // 例如从命令面板打开了其他工具时，不把焦点抢回地图。
    const active = doc.activeElement;
    if (active !== doc.body && active !== frame && !panel.contains(active)) return;
    if (!sheet.hidden || !scrim.hidden || doc.querySelector('#chat.open')) return;
    window.focus();
    if (element?.isConnected) element.focus({ preventScroll: true });
  }

  function leave() {
    if (doc.activeElement === frame) frame.blur();
    if (hub.route) hub.route.leave(hub.S && hub.S.view === 'stroll');   // 去文字页是门，路线接着走；去了别处这条就收了
    if (returnTo?.panel === sheet && !sheet.hidden && hub.S.returnTo?.view === 'explore') {
      hub.closeSheet();
    }
    returnTo = null;
  }

  function sync() {
    if (!attached()) { dispose(); return; }
    const visible = here() && !doc.hidden && !document.hidden;
    map?.runFrames(visible && sheet.hidden && scrim.hidden);
    const theme = doc.documentElement.dataset.theme;
    if (theme && theme !== document.documentElement.dataset.theme) {
      if (map) map.setTheme(theme);
      else document.documentElement.dataset.theme = theme;
    }
    if (!here()) { leave(); return; }
    if (returnTo?.panel === sheet && !sheet.hidden) {
      // Hub 会先画加载态，再替换整块正文。每次替换都保留正确的返回操作。
      whyLine();
      const back = reader.querySelector('[data-back]');
      if (back && back.textContent !== '回到漫游') back.textContent = '回到漫游';
      const locate = reader.querySelector('[data-stroll]');
      if (locate) locate.textContent = '去文字页接着走 →';
      const todo = reader.querySelector('.todo-line .todo');
      if (todo?.textContent === '收进足迹') todo.closest('.todo-line').hidden = true;
      if (doc.activeElement === frame || doc.activeElement === doc.body) back?.focus({ preventScroll: true });
    }
    if (visible && returnTo?.panel.hidden) restoreFocus();
  }

  // Hub 在已打开的底片里切换来源时不会压入新的步骤，异步回调会被
  // curStep() 的校验挡住。先用原生缓存读完来源，再交还原生渲染。
  async function showSource(link) {
    const id = link.dataset.item;
    const current = () => here() && link.isConnected && !sheet.hidden &&
      sheet.classList.contains('open') && returnTo?.panel === sheet;
    try {
      await hub.L.loadItem(id);
      if (!current()) return;
      reader.scrollTop = 0;
      hub.openItem(id, frame);
    } catch {
      if (current()) hub.toast('来源暂时无法打开，请重试。');
    }
  }

  // 只接管由本地图打开的阅读层，其他空间的散步入口保持原有行为。
  sheet.addEventListener('click', e => {
    if (!here() || sheet.hidden || returnTo?.panel !== sheet) return;
    const link = e.target.closest('[data-stop],[data-stroll],[data-item]');
    if (!link) return;
    e.preventDefault();
    e.stopPropagation();
    if (link.dataset.item) { showSource(link); return; }
    const id = link.dataset.stop || link.dataset.stroll;
    if (!map && link.dataset.stop) { hub.openCard(id, frame); return; }
    hub.closeSheet();
    if (link.dataset.stroll) { returnTo = null; hub.enterStroll(id, 'explore', true); return; } // 门：带着这张卡去文字页，接着走同一条路线
    if (map && map.state().active !== id) map.go(id); // 推荐里的名字：在地形图上飞过去；原位置无需在来路上再记一遍
  }, { capture: true, signal });

  // 窄屏导航的“点击外部关闭”监听不到子文档内的点击。
  const menuOpen = () => navToggle?.getAttribute('aria-expanded') === 'true';
  document.addEventListener('pointerdown', () => {
    if (here() && menuOpen()) navToggle.click();
  }, { capture: true, signal });

  document.addEventListener('keydown', e => {
    if (!here() || e.isComposing || e.defaultPrevented) return;
    const key = e.key.toLowerCase();
    const consume = () => { e.preventDefault(); e.stopPropagation(); };
    if ((e.metaKey || e.ctrlKey) && key === 'k') {
      consume();
      if (!e.repeat) outside(() => { remember(palette); hub.common?.toggle('#palette'); });
      return;
    }
    if (key === 'escape') {
      if (menuOpen()) { consume(); navToggle.click(); navToggle.focus(); }
      else if (hub.common?.esc()) consume();
      else if (!sheet.hidden) { consume(); hub.closeSheet(); }
      return; // 其余 Esc 由地图按索引、设置、探索的顺序处理
    }
    // 飞行时旧标记会隐藏，键盘焦点随之退回画布。落地后可直接阅读当前卡，
    // 焦点仍在按钮或输入框上时，保留控件自己的回车行为。
    if (key === 'enter' && map && e.target === document.body &&
        !e.ctrlKey && !e.metaKey && !e.altKey && sheet.hidden && scrim.hidden &&
        document.body.dataset.state === 'explore' && !document.body.classList.contains('travelling') &&
        !document.querySelector('#index.on,.popover:not([hidden])')) {
      const id = map.state().active;
      if (id && !e.repeat) { consume(); map.read(id); }
      return;
    }
    if (!/^[1-5]$/.test(key) || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target.matches('input,textarea,select') || e.target.isContentEditable ||
        document.querySelector('#index.on,.popover:not([hidden])')) return;
    // 飞行时下一站列表尚未生成，按住数字键也不能在途中切到另一个空间。
    if (document.body.dataset.state === 'explore') return;
    const link = doc.querySelector(`#spaces [data-go="${spaces[Number(key) - 1]}"]`);
    if (!link || !sheet.hidden || !scrim.hidden) return;
    consume();
    if (!e.repeat) outside(() => link.click());
  }, { capture: true, signal });

  // 父页面隐藏探索区不会触发 iframe 的 visibilitychange。更新探索区时也可能
  // 直接替换 iframe 节点，必须同时撤销挂在父页上的事件和观察者。
  const observer = new MutationObserver(sync);
  observer.observe(doc.documentElement, { attributeFilter: ['data-theme'] });
  observer.observe(explore, { childList: true, subtree: true, attributeFilter: ['hidden'] });
  for (const panel of [sheet, palette, scrim]) observer.observe(panel, { attributeFilter: ['hidden'] });
  observer.observe(reader, { childList: true });
  host.addEventListener('hashchange', sync, { signal });
  document.addEventListener('visibilitychange', sync, { signal });
  window.addEventListener('pagehide', e => {
    if (e.persisted) map?.runFrames(false);
    else dispose();
  }, { signal });
  window.addEventListener('pageshow', sync, { signal });
  function dispose() {
    controller.abort();
    observer.disconnect();
    map?.runFrames(false);
    leave();
    bridge = null;
  }
  bridge = { open, textPage };
  sync();
  if (here() && sheet.hidden && scrim.hidden &&
      (doc.activeElement === doc.body || doc.activeElement?.matches('.lib-switch a.cur'))) {
    window.focus();
  }
}
