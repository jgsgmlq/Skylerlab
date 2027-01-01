// WebGL 2 不可用时保留索引、足迹和卡片间的导航。
import { openInHub } from './hub-frame.js';
import { buildWorld } from './world.js';
import { loadFootprints, saveVisit } from './logic.js';
import { createLibrary } from './library.js';

const world = buildWorld();
const S = { footprints: loadFootprints() };
const toast = document.getElementById('toast');
const body = document.body;
body.classList.add('static-view');
body.dataset.state = 'landscape';
document.getElementById('brand').disabled = true;
const info = document.createElement('p');
info.textContent = '当前浏览器未启用 WebGL 2，可通过知识索引阅读全部卡片。';
document.getElementById('title').append(info);

let timer;
const library = createLibrary({
  world, S, close: () => library.hide(), select: read,
  toast(msg) {
    toast.textContent = msg;
    toast.classList.add('on');
    clearTimeout(timer);
    timer = setTimeout(() => toast.classList.remove('on'), 2400);
  },
});
function read(card) {
  library.hide();
  S.footprints = saveVisit({id:card.id, via:'文字阅读'});
  openInHub(card.id);
}
document.addEventListener('click', e => {
  const button = e.target.closest('button');
  if (!button) return;
  if (button.dataset.act === 'index') library.open();
  if (button.dataset.act === 'gust') read(world.cards[Math.floor(Math.random()*world.cards.length)]);
});
document.addEventListener('keydown', e => {
  if (e.isComposing || e.ctrlKey || e.altKey || e.metaKey || e.defaultPrevented) return;
  if (document.getElementById('index').classList.contains('on')) {
    if (e.key === 'Escape') library.hide();
    return;
  }
  if (e.key.toLowerCase() === 'i') library.open();
  if (e.key === ' ' && !e.target.matches('button')) document.querySelector('.gust').click();
});
