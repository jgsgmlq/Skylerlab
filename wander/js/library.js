// 索引和足迹共用同一份地图数据。保留卡的真实起伏，作为每行的小型山脊剖面。
import { clearFootprints } from './logic.js';

const esc = (text) => String(text).replace(/[&<>"']/g, c => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
})[c]);
const icon = path => `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${path}"/></svg>`;
const cross = icon('M6 6l12 12M18 6L6 18');
const arrow = icon('M5 19L19 5M6 5h13v13');
const date = new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });

function profile(world, c) {
  const heights = [];
  for (let i = -24; i <= 24; i++) {
    const h = world.heightAt(c.x + i * .55, c.z + i * .18);
    heights.push((26 - 22 * h / world.maxH).toFixed(1));
  }
  const line = 'M' + heights.map((y, x) => `${x} ${y}`).join('L');
  return `<svg class="ridge" viewBox="-1 0 50 28" aria-hidden="true">
    <path d="${line}"/><circle cx="24" cy="${heights[24]}" r="1.8" fill="currentColor" stroke="none"/>
  </svg>`;
}

// 精确名称优先。忽略大小写、全半角、连字符和空格，也允许省略标题中的字。
const fold = s => (s || '').normalize('NFKC').toLowerCase().replace(/[\s\p{P}\p{S}]/gu, '');
function rank({ names, text }, query) {
  if (!query || names.includes(query)) return 0;
  if (names.some(n => n.startsWith(query))) return 1;
  if (names.some(n => n.includes(query))) return 2;
  if (text.includes(query)) return 3;
  for (const n of names) {
    let i = 0;
    for (const ch of n) if (ch === query[i] && ++i === query.length) return 4;
  }
  return -1;
}

export function createLibrary({ world, S, close, select, toast }) {
  const modal = document.getElementById('index');
  const body = document.getElementById('index-body');
  const find = selector => body.querySelector(selector);
  const cards = new Map(world.cards.map(c => [c.id, {
    card: c, names: [fold(c.name), fold(c.zh)], ridge: profile(world, c),
    text: [c.branchName, world.branchById[c.branch].en, c.subName, c.kind, c.lead].map(fold).join(' '),
  }]));
  const filters = [{ id: 'all', name: '全部' }, ...world.branches];
  let filter, previousFocus, background;
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.inert = true;
  body.innerHTML = `
    <div class="lib-head">
      <h2>知识索引 <em lang="en">Index</em></h2>
      <button class="dismiss" aria-label="关闭索引" title="关闭索引 (Esc)">返回漫游<kbd>Esc</kbd></button>
    </div>
    <div class="search">
      ${icon('M17.5 10.5a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM16 16l5 5')}
      <input type="search" placeholder="搜索卡片、关键词或领域" aria-label="搜索知识卡片" autocomplete="off" spellcheck="false" enterkeyhint="go">
      <button class="erase" aria-label="清空搜索" hidden>${cross}</button>
    </div>
    <div class="filters" role="group" aria-label="筛选卡片">
      ${filters.map(b => `<button data-filter="${esc(b.id)}">${esc(b.name)}</button>`).join('')}
      <button data-filter="history">足迹</button>
    </div>
    <div class="results" id="index-results"></div>
    <div class="lib-foot">
      <span role="status"></span>
      <span class="keys"><kbd>↑</kbd><kbd>↓</kbd> 选择 <kbd>↵</kbd> 前往</span>
      <button class="clear" hidden>清除足迹</button>
      <span class="confirm" hidden>清除全部足迹？<button class="cancel">取消</button><button class="delete">确认清除</button></span>
    </div>`;
  const input = find('input'), results = find('.results');
  const buttons = [...body.querySelectorAll('[data-filter]')];

  function render() {
    const query = fold(input.value);
    const history = filter === 'history';
    const rows = history
      ? S.footprints.visits.slice().reverse().filter(v => cards.has(v?.id)).map(v => ({ ...cards.get(v.id), visit: v }))
      : [...cards.values()].filter(({ card }) => filter === 'all' || card.branch === filter);
    const matches = rows.map(r => ({ ...r, score: rank(r, query) })).filter(r => r.score >= 0);
    if (!history) matches.sort((a, b) => a.score - b.score);
    for (const b of buttons) b.setAttribute('aria-pressed', String(b.dataset.filter === filter));
    find('.erase').hidden = !input.value;
    find('[role=status]').hidden = false;
    find('[role=status]').textContent = history ? `${matches.length} 条足迹 · 仅存于本机` : `${matches.length} 张卡片${window.WANDER_HUB.D.status?.demo_mode ? " · 示例数据" : ""}`;
    find('.keys').hidden = history || !matches.length;
    find('.clear').hidden = !history || !rows.length;
    find('.confirm').hidden = true;
    results.innerHTML = matches.map(({ card: c, ridge, visit }) => {
      const at = Date.parse(visit?.at);
      const detail = visit?.via || `${c.branchName} · ${c.subName}`;
      const meta = Number.isFinite(at) ? date.format(at) : c.kind;
      return `<button class="result" data-id="${esc(c.id)}" title="${esc(detail)}">
        ${ridge}<span class="summary">${esc(c.name)}${c.new ? '<span class="fresh" aria-label="今天新长">新</span>' : ''}<small>${esc(detail)}</small></span>
        <span class="meta">${esc(meta)}</span>${arrow}
      </button>`;
    }).join('');
    if (!matches.length) {
      results.innerHTML = history && !rows.length
        ? '<div class="empty">还没有足迹<p>在山上选一张卡片，就能在这里回访。</p></div>'
        : '<div class="empty">没有找到相关卡片<p><button class="reset">查看全部卡片</button></p></div>';
    }
    results.scrollTop = 0;
  }

  input.addEventListener('input', render);
  modal.addEventListener('click', e => {
    e.stopPropagation();
    const b = e.target.closest('button');
    if (e.target === modal || b === find('.dismiss')) return close();
    if (!b) return;
    if (b.dataset.id) return select(cards.get(b.dataset.id).card);
    if (b.dataset.filter) {
      filter = b.dataset.filter;
      render();
    } else if (b.matches('.erase, .reset')) {
      if (b.matches('.reset')) filter = 'all';
      input.value = '';
      render();
      input.focus();
    } else if (b.matches('.clear, .cancel')) {
      const confirm = b.matches('.clear');
      find('.confirm').hidden = !confirm;
      find('.clear').hidden = confirm;
      find('[role=status]').hidden = confirm;
      find(confirm ? '.cancel' : '.clear').focus();
    } else if (b.matches('.delete')) {
      S.footprints = clearFootprints();
      render();
      find('[data-filter=history]').focus();
      toast('已清除本机足迹');
    }
  });

  modal.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'Tab') {
      const items = [...body.querySelectorAll('button, input')].filter(b => b.getClientRects().length);
      const first = items[0], last = items[items.length - 1];
      if (e.target === (e.shiftKey ? first : last)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      }
    } else if (e.target === input && e.key === 'Enter') {
      e.preventDefault();
      find('.result')?.click();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const down = e.key === 'ArrowDown';
      const next = e.target.matches('.result')
        ? (down ? e.target.nextElementSibling : e.target.previousElementSibling)
        : (down ? find('.result') : find('.result:last-child'));
      (next || input).focus();
    }
  });

  function open() {
    if (modal.classList.contains('on')) return;
    previousFocus = document.activeElement;
    background = [...modal.parentElement.children].filter(el => el !== modal && el.id !== 'toast' && !el.inert);
    for (const el of background) el.inert = true;
    filter = 'all';
    input.value = '';
    render();
    modal.inert = false;
    modal.classList.add('on');
    (matchMedia('(pointer: coarse)').matches ? find('.dismiss') : input).focus({ preventScroll: true });
  }

  function hide() {
    if (!modal.classList.contains('on')) return;
    modal.classList.remove('on');
    modal.inert = true;
    for (const el of background) el.inert = false;
    previousFocus?.focus({ preventScroll: true });
  }
  return { open, hide };
}
