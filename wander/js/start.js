import {initBridge} from './hub-frame.js';
import {ALL_CARDS} from './hub-data.js';

const gl = document.getElementById('gl').getContext('webgl2', {
  alpha: false, antialias: false, powerPreference: 'high-performance',
});
document.getElementById('new-count').textContent = ALL_CARDS.filter(c => c.new).length;
document.getElementById('map-total').textContent = ALL_CARDS.length;
// 更多入口：五个起点和「关联」的一块面板（Hub 的底片），地形图这一侧经桥接打开
document.querySelectorAll('[data-list]').forEach(b => b.onclick = () => { if (window.__wanderPanel) window.__wanderPanel(); else parent.location.hash = '#/exp/wander'; });
const ready = gl ? import('./main.js') : import('./static.js');
ready.then(initBridge);
