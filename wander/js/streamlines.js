// 由风带起的几束细墨线。每条线取样真实的山面，弯过峰顶时渐渐散开。
// 所有线条共用一次绘制，静风时完全隐藏。
import * as THREE from 'three';
import { COMMON } from './glsl.js';
import { smoothstep } from './noise.js';

const steps = 48, maxLines = 72;
const vertexShader = COMMON + /* glsl */`
  attribute vec3 aThread;
  attribute vec3 aDirection;
  uniform vec2 uRes;
  uniform float uDpr;
  varying float vSide, vAlpha;
  void main(){
    vec3 p = displace(position.xz,position.y);
    p.y += aThread.x;
    p.xz += wind.ba * .48;
    vec4 mv = modelViewMatrix * vec4(p,1.);
    vec4 clip = projectionMatrix * mv;
    vec3 forward = mat3(modelViewMatrix) * aDirection;
    vec2 normal = normalize(vec2(-forward.y,forward.x)+vec2(0.,.0001));
    vSide = aThread.z;
    float w = max(.9,1.15/uDpr);
    clip.xy += normal*vSide*w*2./uRes*clip.w;
    gl_Position = clip;
    vAlpha = aThread.y * smoothstep(6.,18.,-mv.z) * (1.-smoothstep(56.,126.,-mv.z));
  }
`;
const fragmentShader = /* glsl */`
  uniform vec3 uInk;
  uniform float uDpr, uFooter;
  varying float vSide, vAlpha;
  void main() {
    float a = vAlpha * (1.-smoothstep(.0,1.,abs(vSide)));
    float fade = smoothstep(5.,80.,gl_FragCoord.y/uDpr-uFooter);
    gl_FragColor = vec4(uInk,a*fade);
  }
`;

export function createStreamlines(scene,world,dyn,uniforms) {
  const n = maxLines*(steps+1)*2;
  const geometry = new THREE.BufferGeometry();
  const attr = (name,size) => {
    const buffer = new THREE.BufferAttribute(new Float32Array(n*size),size);
    buffer.setUsage(THREE.DynamicDrawUsage);
    geometry.setAttribute(name,buffer);
    return buffer;
  };
  const positions = attr('position',3), threads = attr('aThread',3), dirs = attr('aDirection',3);
  const indices = [];
  for (let i=0; i<n; i+=2) {
    if (i%(2*(steps+1)) !== 2*steps) indices.push(i,i+1,i+2,i+2,i+1,i+3);
  }
  geometry.setIndex(indices);
  const material = new THREE.ShaderMaterial({uniforms,vertexShader,fragmentShader,
    transparent:true,depthWrite:false,side:THREE.DoubleSide});
  material.forceSinglePass = true;
  const mesh = new THREE.Mesh(geometry,material);
  mesh.frustumCulled = false;
  mesh.renderOrder = -4;
  scene.add(mesh);

  let count = 0;
  function tuft(cx,cz,dx,dz,strength,seed,local) {
    if (strength<.015) return;
    const now = dyn.state.time;
    const extent = local ? 13 : 25;
    const lines = local ? 4 : 6;
    for (let m=0; m<lines && count<maxLines; m++,count++) {
      const off = m/(lines-1)-.5;
      const phase = seed + m*1.372;
      const len = extent*(.98+.16*Math.sin(phase));
      const shift = Math.sin(phase*4.11)*extent*.145;
      let lastHeight;
      for (let j=0; j<=steps; j++) {
        const t = j/steps, along = (t-.53)*len+shift;
        const arc = Math.sin(t*Math.PI), curl = Math.sin(along*.29+seed+now*.83);
        const side = off*(2.1+curl) + .82*curl;
        const x = cx+dx*along-dz*side, z = cz+dz*along+dx*side;
        const h = world.heightAt(x,z);
        const h0 = world.heightAt(x-1.7*dx,z-1.7*dz);
        const h1 = world.heightAt(x+1.7*dx,z+1.7*dz);
        const base = (h0+2*h+h1)*.25;
        const lift = (.16 + arc*(2.25+off*2.36+.62*curl)) * (local ? .78 : 1.15);
        const alpha = (.51+.14*Math.sin(phase))*arc*arc*strength
          * (.3+.7*smoothstep(0,5,base)) * (1-smoothstep(44,57,Math.max(Math.abs(x),Math.abs(z))));
        const i = 2*(count*(steps+1)+j);
        positions.setXYZ(i,x,base,z); positions.setXYZ(i+1,x,base,z);
        threads.setXYZ(i,lift,alpha,-1); threads.setXYZ(i+1,lift,alpha,1);
        // 笔触宽度取屏幕切线的法向，陡坡上不会断成点。
        const height = base+lift+dyn.wind.height(x,z);
        const slope = j ? (height-lastHeight)*steps/len : 0;
        dirs.setXYZ(i,dx,slope,dz); dirs.setXYZ(i+1,dx,slope,dz);
        lastHeight = height;
      }
    }
  }
  const paths = [-29,-13,-3,7,20];
  return function update() {
    count = 0;
    const {front,strokes} = dyn.wind;
    if (front) {
      for (const z of paths) {
        const dz = .14*Math.cos(z) + front.tilt*.28;
        const x = front.center-front.tilt*z + 2.8*Math.sin(z*.128+dyn.state.time*.6);
        tuft(x+2,z+1.8*Math.sin(x*.12),1,dz,front.strength,z,false);
      }
    }
    // 手势末端几条线更清楚，其余的融进山面，避免连续划动时墨色变脏。
    for (let i=0; i<Math.min(strokes.length,5); i++) {
      const stroke = strokes[strokes.length-1-i];
      if (!stroke.strength) continue;
      tuft(stroke.cx,stroke.cz,stroke.dx,stroke.dz,stroke.strength/(1+i*.56),stroke.start,true);
    }
    mesh.visible = count>0;
    if (!mesh.visible) return;
    geometry.setDrawRange(0,count*steps*6);
    for (const attr of [positions,threads,dirs]) {
      attr.clearUpdateRanges();
      attr.addUpdateRange(0,count*(steps+1)*2*attr.itemSize);
      attr.needsUpdate = true;
    }
  };
}
