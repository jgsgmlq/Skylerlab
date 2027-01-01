// 风和地形共用世界坐标。每帧只算一次这张小图，山面、字云、墨点和地标一起取样。
// RGBA 分别表示抬升、风力、水平流向 X 和 Z。半浮点保留慢速运动的亚像素精度。
import { DataUtils } from 'three';
import { clamp, smoothstep } from './noise.js';

const half = DataUtils.toHalfFloat;
const bell = t => Math.abs(t) >= 1 ? 0 : (1-t*t)**2;
const lifetime = 2.4;
const fronts = [
  // 起始时间、穿越速度、倾斜、强度
  [0,    19.5,  .21, 1],
  [7.3,  22.0, -.27, .89],
  [13.8, 17.8,  .12, 1.1],
];
const period = 22.4;

export class WindField {
  constructor(world, size = 161) {
    this.size = size;
    this.extent = world.WORLD;
    this.step = 2*this.extent/(size-1);
    this.strokes = [];
    this.data = new Uint16Array(size*size*4);
    this.values = new Float32Array(size*size*4);
    this.warp = new Float32Array(size*size);
    this.land = new Float32Array(size*size);
    this.front = null;
    this.resting = true;
    this.version = 0;
    for (let j=0; j<size; j++) for (let i=0; i<size; i++) {
      const x = i*this.step-this.extent, z = j*this.step-this.extent;
      const h = world.heightAt(x,z), k = j*size+i;
      // 风在上坡时聚拢，经过不同高度的峰顶时错开。
      this.warp[k] = .31*h + 1.7*Math.sin(.18*z + .046*x) + .9*world.noise.noise2(.09*x,.1*z);
      this.land[k] = .16 + .55*smoothstep(0,3.8,h) + .29*smoothstep(3,12,h);
    }
  }

  // 轨迹按时间和距离分段。一段内合并输入，触控板的高采样率不会叠加风力。
  sweep(t,x,z,dx,dz,strength) {
    const list = this.strokes, last = list.at(-1);
    if (last && t-last.start < .18 && last.dx*dx + last.dz*dz > .6 &&
        Math.hypot(x-last.x,z-last.z) < 8) {
      last.x += (x-last.x)*.45;
      last.z += (z-last.z)*.45;
      last.power = Math.max(strength,last.power*.96);
      last.dx = dx; last.dz = dz;
    } else {
      if (list.length >= 12) list.shift();
      list.push({start:t,x,z,dx,dz,power:strength});
    }
  }

  update(t,breath) {
    const {size:n,step,extent:r,values:v,land,warp,data,strokes} = this;
    const gain = breath ** .72;
    const phase = (t+1.42)%period;
    const [start,speed,tilt,power] = fronts[phase<fronts[1][0]?0:phase<fronts[2][0]?1:2];
    const center = (phase-start)*speed-74;
    const strength = gain * power * smoothstep(-73,-45,center) * (1-smoothstep(47,66,center));
    this.front = strength > .001 ? {center,tilt,strength} : null;
    while (strokes.length && t-strokes[0].start>=lifetime) strokes.shift();
    if (this.resting && !this.front && !strokes.length) return;
    this.resting = !this.front && !strokes.length;
    v.fill(0);
    if (this.front) {
      for (let j=0; j<n; j++) {
        const z = j*step-r;
        const mid = center - tilt*z + 2.8*Math.sin(z*.128+t*.6);
        const falloff = strength*(.85+.15*Math.cos(z*.22-t*.77));
        const end = Math.min(n, Math.ceil((mid+r+17)/step));
        for (let i=Math.max(0,Math.floor((mid+r-29)/step)); i<end; i++) {
          const k = j*n+i, o = 4*k, q = i*step-r - mid - warp[k];
          // 一次通过依次产生迎风面抬升、谷底回落和较弱的一次回弹。
          const crest = bell(q/8.8), wake = bell((q+8.1)/7.6), echo = bell((q+15)/6.8);
          const f = land[k]*falloff;
          const flow = f*(crest+.55*wake+.22*echo);
          v[o] = f*(2.10*crest - 1.15*wake + .54*echo);
          v[o+1] = v[o+2] = flow;
          v[o+3] = flow*tilt;
        }
      }
    }

    // 手势推进一团具有方向的风，停手后它继续前行、展开，逐渐并入背景风。
    for (const s of strokes) {
      const age = t-s.start;
      s.strength = gain*s.power*smoothstep(0,.085,age+.022)*(1-smoothstep(.12,lifetime,age));
      if (s.strength < .001) continue;
      const travel = (10+9*s.power)*age/(1+.23*age);
      s.cx = s.x + s.dx*travel; s.cz = s.z + s.dz*travel;
      const radius = 18 + age*4;
      const i0 = Math.max(0,Math.floor((s.cx+r-radius)/step)), i1 = Math.min(n,Math.ceil((s.cx+r+radius)/step));
      const j0 = Math.max(0,Math.floor((s.cz+r-radius)/step)), j1 = Math.min(n,Math.ceil((s.cz+r+radius)/step));
      for (let j=j0; j<j1; j++) for (let i=i0; i<i1; i++) {
        const x = i*step-r-s.cx, z = j*step-r-s.cz;
        const across = z*s.dx - x*s.dz;
        const lateral = bell(across/(7.5+age*4));
        if (!lateral) continue;
        const q = x*s.dx + z*s.dz + across*across*.036;
        const k = j*n+i, o = 4*k;
        const f = s.strength*lateral*(.64+.36*land[k]);
        const head = bell(q/(5.8+age)), tail = bell((q+5.4)/(5.2+age));
        const flow = f*(head+.45*tail);
        v[o] += f*(1.58*head - .91*tail);
        v[o+1] += flow;
        v[o+2] += s.dx*flow;
        v[o+3] += s.dz*flow;
      }
    }
    // 限制快速来回划动的峰值，避免山尖贴到镜头或盖住文字。
    data.fill(0);
    for (let i=0; i<v.length; i+=4) {
      if (!v[i+1]) continue;
      const h = v[i], force = v[i+1];
      v[i] = h / Math.sqrt(1 + (h/2.65)**2);
      const k = 1/Math.sqrt(1+force*force*.64);
      data[i] = half(v[i]); data[i+1] = half(force*k);
      data[i+2] = half(v[i+2]*k); data[i+3] = half(v[i+3]*k);
    }
    this.version++;
  }

  height(x,z) {
    const n = this.size, v = this.values;
    const u = clamp((x+this.extent)/this.step,0,n-1);
    const w = clamp((z+this.extent)/this.step,0,n-1);
    const i = Math.min(n-2,Math.floor(u)), j = Math.min(n-2,Math.floor(w));
    const a = 4*(j*n+i), b = a+4*n, fx = u-i, fz = w-j;
    return (v[a]*(1-fx)+v[a+4]*fx)*(1-fz)+(v[b]*(1-fx)+v[b+4]*fx)*fz;
  }
}
