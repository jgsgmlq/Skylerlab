// 标签和地面使用同一套位移。由近到远逐个排布，已显示的标签保留少量优先权。
import * as THREE from 'three';

export function createLabels(layer, world, handlers) {
  const pins = new Map();
  for (const card of world.cards) {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'pin';
    el.dataset.id = card.id;
    if (card.new) el.classList.add('fresh');
    el.style.setProperty('--delay', (-pins.size * .73).toFixed(2)+'s');
    el.innerHTML = '<span class="preview" aria-hidden="true"><b></b><span></span></span><span class="nm"></span><span class="sub"></span><span class="act">阅读这张卡　→</span><i class="lead"></i><i class="ring"></i>';
    el.querySelector('.preview b').textContent = card.branchName + '  /  ' + card.subName + '　↗';
    el.querySelector('.preview span').textContent = card.lead;
    el.querySelector('.nm').textContent = card.name;
    el.querySelector('.sub').textContent = `${card.branchName} · ${card.kind} · ${card.pointCount} 条知识点`;
    el.addEventListener('click', e => {
      e.stopPropagation();
      if (el.classList.contains('active')) handlers.read(card);
      else handlers.pick(card);
    });
    layer.append(el);
    pins.set(card.id, {el, card, stem:el.querySelector('.lead'), ring:el.querySelector('.ring'),
      base:world.heightAt(card.x,card.z), on:false, lead:32 + (pins.size % 4)*12});
  }

  const v = new THREE.Vector3();
  const measure = document.createElement('canvas').getContext('2d');
  function measureNames() {
    measure.font = '400 19px Smiley, sans-serif';
    for (const p of pins.values()) p.width = measure.measureText(p.card.name).width + 30;
  }
  measureNames();
  document.fonts.ready.then(measureNames);

  function blocked(x,y,z,eye) {
    for (let i=1; i<=18; i++) {
      const k = i/19;
      if (world.heightAt(eye.x+(x-eye.x)*k, eye.z+(z-eye.z)*k) > eye.y+(y-eye.y)*k + .4) return true;
    }
    return false;
  }
  const overlaps = (a,b) => a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1;
  function update(view) {
    const {camera, W, H, active, state, dyn, next, hoverId, trailSet, maxPins} = view;
    const lens = view.lens || null;   // 镜头选中的卡（Set）；没有镜头时是 null，和原来一样
    const compact = W <= 850;
    const short = W <= 530 && H <= 500;
    const candidates = [], placed = [...(view.avoid || [])];
    for (const p of pins.values()) {
      const {card:c} = p;
      const main = c.id === active;
      if (state === 'drift') continue;
      const inLens = lens ? lens.has(c.id) : null;
      // 用静态地形判断遮挡和留白，避免山脊呼吸时边缘的标签反复消失。
      v.set(c.x,p.base,c.z).project(camera);
      const x = (1 + v.x)*W/2, y = (1 - v.y)*H/2;
      if (Math.abs(v.z)>1 || x<0 || x>W || y<0 || y>H) continue;
      // 用未受风影响的投影预留起伏空间，近景的引线需要更多余量。
      const depth = Math.hypot(c.x-camera.position.x,p.base-camera.position.y,c.z-camera.position.z);
      const scale = H*camera.projectionMatrix.elements[5]/(2*Math.max(1,depth));
      const reserve = Math.min(H*.108, 15+3.05*scale*dyn.state.breath**.82);
      const lead = main ? Math.max(Math.min(48,H*.067),reserve) : short ? 18 :
        compact ? p.lead*.72 : Math.max(p.lead, reserve);
      const w = main ? Math.min(W*(compact ? .45 : .27),350) : p.width/2;
      const rect = {x1:x-w,x2:x+w,y1:y-lead-(main ? 150 : short ? 26 : 32),y2:y+15};
      if (!main && (rect.x1 < 10 || rect.x2 > W-10 || rect.y1 < 18 || y > H-(short ? 76 : 90) ||
        placed.some(r => overlaps(rect,r)) || blocked(c.x,p.base,c.z,camera.position))) continue;
      const priority = main ? 1000 : c.id===hoverId ? 500 : next.includes(c.id) ? 110 : 0;
      // 有镜头时：选中的卡先出名字，再按镜头自己的排法（案例多、过时多）排；没选中的退后
      const score = priority + c.support01*7 + (p.on?2.6:0) + (c.new?2:0) + (trailSet.has(c.id)?3:0)
        + (inLens ? 16 + (view.lensRank ? view.lensRank(c)*0.5 : 0) : inLens === false ? -4 : 0);
      candidates.push({p,x,y,main,lead,score,rect,inLens});
    }

    // 每一步都优先选离其余标签较远的山头，兼顾数据权重与留白。
    const visible = new Set(), rects = [];
    const limit = state==='explore' ? (compact ? 1 : 3) : lens ? Math.min(Math.max(maxPins, 7), 9) : maxPins;
    while (candidates.length && rects.length < limit) {
      let best = null, high = -Infinity;
      for (const k of candidates) {
        if (visible.has(k.p) || (!k.main && placed.some(r=>overlaps(r,k.rect)))) continue;
        let spacing = 2;
        for (const p of rects) spacing = Math.min(spacing, Math.hypot((p.x-k.x)/Math.min(200,W*.16),(p.y-k.y)/Math.min(148,H*.16)));
        if (spacing < .96) continue;
        const s = k.score + 5*spacing;
        if (s > high) { best = k; high = s; }
      }
      if (!best) break;
      const {p,x,y,main,lead,rect,inLens} = best, {el,card} = p;
      visible.add(p);
      placed.push(rect);
      el.classList.toggle('active',main);
      el.classList.toggle('next',next.includes(card.id));
      el.classList.toggle('seen',trailSet.has(card.id));
      el.classList.toggle('hover',card.id===hoverId);
      el.classList.toggle('lens',inLens===true);
      el.classList.toggle('dim',inLens===false);
      // 暂停渲染时也要保证悬浮提示在屏内，故在放置标签时确定其朝向。
      if (W > 760) {
        const offset = Math.round(Math.max(138,Math.min(W-138,x))-x);
        if (p.tip !== offset) {
          el.style.setProperty('--tip-x', offset+'px');
          p.tip = offset;
        }
        el.classList.toggle('below',y-lead<226);
      }
      // 名字和按钮保持在原位，只拉伸引线并让圆点贴着实时山面。
      // 镜头极近或悬停抬升时才给圆点让出最少的间隔。
      v.set(...dyn.place(card.x,card.z,p.base)).project(camera);
      const dx = (1+v.x)*W/2-x, dy = (1-v.y)*H/2-y;
      const lift = Math.max(0, 15-lead-dy);
      const line = Math.max(1,lead-11);
      el.style.setProperty('--lead', lead+'px');
      el.style.transform = `translate3d(${x.toFixed(1)}px,${(y-lift).toFixed(1)}px,0) translate(-50%,-100%)`;
      p.stem.style.transform = `matrix(1,0,${dx/line},${1+(dy+lift)/line},0,0)`;
      p.ring.style.transform = `translate3d(${dx}px,${dy+lift}px,0) translate(-50%,-50%)`;
      rects.push({id:card.id,x,y,dotX:x+dx,dotY:y+dy,card});
    }
    for (const p of pins.values()) {
      if (p.on === visible.has(p)) continue;
      p.on = visible.has(p);
      p.el.classList.toggle('on',p.on);
      p.el.inert = !p.on;
    }
    api.rects = rects;
  }
  const api = {pins,update,rects:[]};
  return api;
}
