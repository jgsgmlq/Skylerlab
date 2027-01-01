// glsl.js — 所有着色器。地表（深度用的面）、等高线和网格、字云、来路和下一站、风织物
// 共用同一段位移代码 displace()，所以它们永远贴在同一个地面上。

// ── 共用：噪声、弹簧、呼吸、涟漪、引力、生长 ──────────────────────────────
export const COMMON = /* glsl */`
uniform float uTime;
uniform float uBreath;
uniform float uGrow;
uniform float uWorld;
uniform sampler3D uNoise;
uniform sampler2D uSpring;
uniform sampler2D uWindMap;
uniform vec2 uSpringN;
uniform vec4 uGrav;
uniform vec4 uRipple[6];
uniform vec4 uRipple2[6];
uniform vec2 uFade;

float vnoise(vec3 p) {
  p = p.zyx;
  vec3 f = fract(p);
  vec3 q = floor(p) + f * f * (3. - 2. * f);
  return texture(uNoise, (q + .5) / 32.).r * 2. - 1.;
}

uniform bool uSpringOn;
float springAt(vec2 p) {
  if (!uSpringOn) return 0.0;
  vec2 uv = clamp(p / (2.0 * uWorld) + 0.5, vec2(0.0), vec2(1.0));
  vec2 g = uv * (uSpringN - 1.0);
  vec2 i = floor(g);
  vec2 f = g - i;
  ivec2 ii = ivec2(i);
  ivec2 lim = ivec2(uSpringN) - ivec2(1);
  float v00 = texelFetch(uSpring, ii, 0).r;
  float v10 = texelFetch(uSpring, min(ii + ivec2(1, 0), lim), 0).r;
  float v01 = texelFetch(uSpring, min(ii + ivec2(0, 1), lim), 0).r;
  float v11 = texelFetch(uSpring, min(ii + ivec2(1, 1), lim), 0).r;
  return mix(mix(v00, v10, f.x), mix(v01, v11, f.x), f.y);
}

float breathAt(vec2 p, float base) {
  float land = smoothstep(.1, 3.5, base);
  float t = uTime;
  float n1 = vnoise(vec3(p*.029 + t*vec2(-.041,.013), t*.051));
  float n2 = vnoise(vec3(p*.088 + 31.7 - vec2(t*.16,0.), t*.12+13.1));
  float swell = sin(t*.68 - p.x*.074 - p.y*.043 + .58*n1);
  float counter = sin(t*.427 + p.x*.067 - p.y*.093 + 1.6 + .5*n2);
  float wind = sin(p.x*.24 + p.y*.08 - t*1.24 + 1.1*n1);
  float rise = swell*(.73+.29*smoothstep(3.,14.,base)) + .33*counter + .15*wind;
  return (land*rise + (.36*n1+.20*n2)*(.24+.76*land)) * uBreath;
}

float rippleAt(vec2 p) {
  float s = 0.0;
  for (int i = 0; i < 6; i++) {
    vec4 r = uRipple[i];
    if (r.w <= 0.0) continue;
    float age = uTime - r.z;
    if (age < 0.0 || age > 3.2) continue;
    vec2 d = p - r.xy;
    vec4 q = uRipple2[i];
    float along = dot(d, q.xy);
    float across = dot(d, vec2(-q.xy.y, q.xy.x));
    float dd = length(vec2(along * q.z, across));
    float w = (dd - age * q.w) / 1.3;
    s += r.w * exp(-w * w) * cos(w * 3.14159) * exp(-age * 1.3) / (1.0 + dd * 0.10);
  }
  return s;
}

float growAt(vec2 p) {
  float r = length(p) / (uWorld * 1.45);
  float g = clamp(uGrow * 1.7 - r * 0.7, 0.0, 1.0);
  return g * g * (3.0 - 2.0 * g);
}

// 每个顶点只采样一次风场，读出的风向还用于驱动墨线和字形。
vec4 wind;
vec3 displace(vec2 p, float base) {
  float n = float(textureSize(uWindMap,0).x);
  wind = texture(uWindMap, (.5 + p * ((n-1.)/(2.*uWorld*n))));
  float g = growAt(p);
  float h = base * g;
  float sp = springAt(p) + breathAt(p, base) + rippleAt(p) + wind.r;
  h += sp * (0.3 + 0.7 * g);
  vec2 xz = p;
  if (uGrav.z > 0.001) {
    float gd = length(p - uGrav.xy);
    float k = exp(-(gd * gd) / (uGrav.w * uGrav.w)) * uGrav.z;
    xz += (uGrav.xy - p) * k * 0.10;
    h += k * 0.8 * smoothstep(0.2, 3.0, base);
  }
  return vec3(xz.x, h, xz.y);
}
`;

const FADE = /* glsl */`
  float dist = max(1.0, -mv.z);
  float fade = 1.0 - smoothstep(uFade.x, uFade.y, dist);
  float nearFade = smoothstep(3.0, 13.0, dist);   // 贴着镜头的线挤在一起会闪，淡掉
`;

// ── 线：等高线、网格、来路、下一站 ───────────────────────────────────────
// aBase：这一点的基础高度。aAux.x：线的浓度（0 到 1），aAux.y：沿线参数（虚线用）。
export const LINE_VERT = /* glsl */`
attribute float aBase;
attribute vec2 aAux;
uniform float uOpacity;
uniform float uPeel;
uniform vec2 uPeelC;
uniform float uPeelR;
uniform float uLift;
uniform float uDash;
uniform float uCamUpY;
uniform vec2 uShift;
uniform vec2 uRes;
uniform float uNear;
attribute float aLit;
uniform float uGain;
varying float vAlpha;
void main() {
  vec3 p = displace(position.xz, aBase);
  p.y += uLift;
  if (uPeel > 0.001) {
    // 起风：只在风经过的那一带把线从山体上剥离，其余地方只轻轻动一下
    float n = vnoise(vec3(position.xz * 0.07, 2.0 + uTime * 0.2)) * 0.5 + 0.5;
    vec2 pd = position.xz - uPeelC;
    float local = exp(-dot(pd, pd) / (uPeelR * uPeelR));
    p.y += uPeel * (0.1 + 0.9 * local) * (1.2 + 2.8 * n);
    p.xz += normalize(pd + vec2(0.001, 0.0)) * uPeel * local * 0.5;
  }
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_Position.xy += uShift * 2.0 / uRes * gl_Position.w;
  ${FADE}
  vAlpha = aAux.x * uOpacity * uGain * nearFade * (0.12 + 0.88 * fade) * (0.26 + 0.74 * aLit);
  if (uNear > 0.5) vAlpha *= 1.0 - smoothstep(16.0, 64.0, dist);   // 这是第二遍画的，只为让近处的线粗一点
  if (uDash > 0.0) vAlpha *= step(fract(aAux.y * uDash), 0.58);
}
`;

export const LINE_FRAG = /* glsl */`
uniform vec3 uInk;
uniform float uGlobalAlpha;
varying float vAlpha;
void main() {
  float a = vAlpha * uGlobalAlpha;
  if (a < 0.004) discard;
  gl_FragColor = vec4(uInk, a);
}
`;

// 用屏幕导数算线宽，远景亚像素的线过渡为柔和的面，近景保持细线。
// 等高线沿高度分布，网格线采用受海拔、地貌起伏影响的经纬坐标。
export const SURFACE_VERT = /* glsl */`
attribute float aBase;
attribute vec3 aNormal;
attribute float aNew;
uniform float uPeel;
uniform vec2 uPeelC;
varying vec3 vWorld, vNormal;
varying float vBase, vSpark, vNew;
varying vec4 vWind;
void main() {
  vec3 p = displace(position.xz, aBase);
  vWind = wind;
  vBase = aBase; vNew = aNew;
  vSpark = min(1., abs(p.y - aBase) * .28);
  vec2 offset = p.xz - uPeelC;
  p.y += uPeel * exp(-dot(offset, offset) / 310.) * (.85 + .45 * sin(p.x*.58+p.z*.35));
  vWorld = p;
  vNormal = aNormal;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.);
}
`;
export const SURFACE_FRAG = /* glsl */`
uniform float uTime, uDay, uDpr, uFooter;
uniform vec3 uAccent;
uniform vec3 uModes;
uniform vec3 uFocus;
uniform float uWorld;
varying vec3 vWorld, vNormal;
varying float vBase, vSpark, vNew;
varying vec4 vWind;

// 一像素以下的排线按覆盖率混合。缩远时山脊仍是线，坡谷逐渐留白。
float wire(float t, float width) {
  float gap = abs(fract(t+.5)-.5);
  float slope = max(.00001, length(vec2(dFdx(t), dFdy(t))));
  float radius = .5 * width * uDpr;
  float coverage = clamp(radius+.54-gap/slope,0.,1.) * min(1.,2.*radius);
  return mix(coverage, min(.32, slope*radius*1.25), smoothstep(.22,.72,slope*uDpr));
}
void main() {
  vec3 eye = cameraPosition - vWorld;
  float d = length(eye);
  vec3 n = normalize(vNormal);
  float shade = smoothstep(-.72,.78,dot(n,normalize(vec3(.78,-.24,.52))));
  float rim = pow(1.-clamp(dot(n,eye/d),0.,1.), 5.);
  float h = smoothstep(.15,12.,vBase);
  vec2 p = vWorld.xz - vWind.ba * .86;
  // 连续的风沿山势经过。风口的墨线先疏后密，蓝色仍只落在新卡附近。
  float flow = p.x*.24 + p.y*.08 - uTime*1.24 + .43*sin(p.y*.23 + vBase*.25 - uTime*.31);
  float breeze = sin(flow + .19*vBase);
  float pulse = smoothstep(.12,.98,breeze);
  float altitude = (vBase + .19*vWind.r)*4.15;
  float meridian = (p.x+.35*p.y + .53*sin(p.y*.17) - .12*vBase) * 1.88;
  float lat = (p.y-.16*p.x - .38*vBase + .56*sin(p.x*.17-.27*p.y) + .20*vWind.r) * 2.75;
  float section = wire(lat, .96);
  float major = wire(lat/6.,1.18);
  float crossLine = wire(meridian,.7);
  float contour = wire(altitude,.95);
  float contourMajor = wire(altitude/5.,1.46);
  float swell = smoothstep(.06, 4.5, vBase);
  float depth = 1.-.74*smoothstep(49.,111.,d);
  float strength = (.52+.52*shade+.23*h)*(.20+.8*swell)*(.91+.26*pulse);
  float grid = (.88*section + .16*major) + crossLine*(.05+.26*shade);
  float levels = .70*contour + .42*contourMajor;
  float comb = .5+.5*sin(lat*.88+flow);
  float mark = (uModes.x*levels + uModes.y*grid)*strength*(1.+vWind.g*(.04+.53*comb));
  mark += (.012+.057*shade+.05*shade*shade)*swell;
  mark += .26*rim*h+.062*vSpark;
  mark *= depth*(1.-.72*uModes.z);
  float edge = 1.-smoothstep(uWorld-15.,uWorld,max(abs(p.x),abs(p.y)));
  vec3 ink = mix(vec3(236.),vec3(17.,18.,20.),uDay)/255.;
  vec3 paper = mix(vec3(17.,17.,20.),vec3(243.,241.,236.),uDay)/255.;
  float band = .5+.5*sin(1.16*lat+flow+p.x*.33);
  float blue = smoothstep(.06,.63,vNew)*smoothstep(.32,.85,band)*min(1.,(section+contour)*.96);
  ink = mix(ink,uAccent,blue*.98);
  float above = gl_FragCoord.y/uDpr-uFooter;
  float margin = smoothstep(.0,85.,above);
  gl_FragColor = vec4(mix(paper,ink,clamp(mark,0.,.97)),edge*margin);
}
`;

// 稀疏的墨点随山面起伏，在近处补足网格之间的质感。
export const MOTES_VERT = /* glsl */`
attribute float aSeed;
attribute float aBase;
uniform float uDpr;
uniform vec3 uModes;
varying float vAlpha;
void main() {
  vec3 p = displace(position.xz, aBase);
  float t = uTime * .46 + aSeed * 103.2;
  // 高处的墨点随风散开，贴地的点保留纸纹。每个点独立淡入和落下。
  float air = step(.075,position.y);
  float age = fract(aSeed*37.3 + uTime*(.16+.08*aSeed));
  float lift = sin(age*3.14159);
  p.xz += air*(age-.5)*vec2(4.4,1.1)*uBreath + wind.ba*(.22+air*2.9)*lift;
  p.y += .055 + position.y + .08*sin(t) + air*lift*(.85*uBreath+wind.g*1.65);
  vec4 mv = modelViewMatrix * vec4(p, 1.);
  float d = max(1.,-mv.z);
  vAlpha = (.18+.26*aSeed)*(.76+.24*sin(t))*smoothstep(.1,6.,aBase)
    *(1.-smoothstep(42.,90.,d))*(1.-uModes.z);
  vAlpha *= mix(1.,lift*lift,air)*(1.+1.3*wind.g);
  gl_PointSize = (.75+.86*aSeed) * clamp(62./d,.65,1.8)*uDpr;
  gl_Position = projectionMatrix * mv;
}
`;
export const MOTES_FRAG = /* glsl */`
varying float vAlpha;
uniform vec3 uInk;
void main() {
  float d = length(gl_PointCoord*2.-1.);
  gl_FragColor = vec4(uInk,(1.-smoothstep(.3,1.,d))*vAlpha);
}
`;

// ── 字云 ─────────────────────────────────────────────────────────────────
// aAux.x：色调 0 到 1，决定取哪个字。aAux.y：0 地形，1 卡的标记，2 今天新长的标记。aAux.z：随机。
export const GLYPH_VERT = /* glsl */`
attribute float aBase;
attribute vec3 aAux;
uniform float uOpacity;
uniform float uMorph;
uniform float uPixel;
uniform float uGlyphWorld;
uniform float uDepthBias;
uniform float uCamUpY;
uniform float uRise;
uniform vec2 uPeelC;
uniform float uPeelR;
uniform vec3 uAccent;
uniform vec3 uInk;
uniform vec3 uFocus;
varying float vGlyph;
varying float vSmall;
varying float vAlpha;
varying vec3 vColor;
void main() {
  vec3 p = displace(position.xz, aBase);
  float sizeW = uGlyphWorld * (0.60 + 0.31 * aAux.z);
  if (aAux.y < .5) {
    p.xz += wind.ba*(.27+.53*aAux.z);
    p.y += wind.g*.65*aAux.z;
  }
  float dist = max(0.5, length(p - cameraPosition));
  float px = sizeW * uPixel / dist;
  float small = smoothstep(3.5, 12.0, px);            // 远到字只有几个像素时，淡成一个点，不闪
  float near = 1.0 - smoothstep(64.0, 96.0, px);      // 贴到镜头前的大字淡掉，不挡正文
  gl_PointSize = clamp(px, 2.0, 72.0);
  vec2 pd = position.xz - uPeelC;
  float lift = aAux.y > 0.5 ? 0.0 : sizeW * 0.5 * uCamUpY;   // 地形上的字落在地上；卡的标记就贴在坐标上，不和 DOM 的圆环错开
  p.y += lift + (1.0 - uMorph) * 2.5 + uRise * (0.6 + 1.4 * aAux.z) * (0.15 + 0.85 * exp(-dot(pd, pd) / (uPeelR * uPeelR)));   // 变形时从上方落下来；起风时被吹起
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_Position.z -= uDepthBias * gl_Position.w;
  float fade = 1.0 - smoothstep(uFade.x * 1.1, uFade.y * 1.15, dist);
  float t = clamp(aAux.x, 0.0, 1.0);
  vGlyph = 2.0 + floor(t * 10.999);
  vSmall = small;
  vColor = uInk;
  vAlpha = (.38+.5*aAux.z) * uOpacity * uMorph * mix(0.35, 1.0, small) * (0.25 + 0.75 * fade) * near;
  if (uFocus.z > 0.001) vAlpha *= smoothstep(uFocus.z * 0.45, uFocus.z, length(position.xz - uFocus.xy));   // 正在看的那张卡周围，字让开
  if (aAux.y > 0.5) {
    vGlyph = aAux.y > 1.5 ? 14.0 : 13.0;
    vSmall = 1.0;
    vColor = uAccent;
    gl_PointSize = clamp(px * 1.1, 9.0, 30.0);
    float fd = length(position.xz - uFocus.xy);
    // 让开的那一圈里，别的卡的标记也淡掉，只留正中这一张的
    vAlpha = uOpacity * fade * (uFocus.z > 0.001 && fd > 0.5 && fd < uFocus.z ? 0.0 : 1.0);
  }
  gl_PointSize *= mix(0.2, 1.0, uMorph);
}
`;

// 远处的字在「.」和它自己的字形之间淡变。不在图集的两个格子之间取中间值，那会画出半个字。
export const GLYPH_FRAG = /* glsl */`
uniform sampler2D uAtlas;
varying float vGlyph;
varying float vSmall;
varying float vAlpha;
varying vec3 vColor;
void main() {
  vec2 cell = vec2(mod(vGlyph, 4.0), floor(vGlyph / 4.0));
  vec2 inside = 0.06 + gl_PointCoord * 0.88;          // 缩进一点，不采到隔壁格子的边
  float g = texture2D(uAtlas, (cell + inside) / 4.0).a;
  float d = texture2D(uAtlas, inside / 4.0).a;
  float a = mix(d, g, vSmall);
  if (a < 0.02) discard;
  gl_FragColor = vec4(vColor, a * vAlpha);
}
`;

// ── 风织物 ───────────────────────────────────────────────────────────────
// aAux.x：-0.5 到 0.5，离中线的距离。aAux.y：沿织物的参数 0 到 1。
export const RIBBON_VERT = /* glsl */`
attribute vec2 aAux;
uniform float uOpacity;
uniform float uWind;
uniform vec3 uRibbonPos;
uniform float uRibbonScale;
varying float vAlpha;
vec3 spine(float t) {
  float x = uRibbonPos.x + (t - 0.5) * 96.0 * uRibbonScale;
  float z = uRibbonPos.z + (20.0 * sin(t * 4.2 + uTime * 0.05) + 7.0 * sin(t * 9.0 - uTime * 0.09)) * uRibbonScale;
  float y = uRibbonPos.y + (5.0 * sin(t * 3.3 + 1.2 + uTime * 0.07) + 2.2 * sin(t * 7.1 - uTime * 0.05)) * uRibbonScale;
  return vec3(x, y, z);
}
void main() {
  float k = aAux.x, t = aAux.y;
  vec3 c0 = spine(t), c1 = spine(t + 0.004);
  vec3 T = normalize(c1 - c0);
  vec3 S = normalize(cross(T, vec3(0.0, 1.0, 0.0)));
  vec3 U = cross(S, T);
  float env = sin(t * 3.14159);
  float width = (7.5 + 2.5 * sin(t * 5.0 + uTime * 0.13)) * (0.3 + 0.7 * env) * uRibbonScale;
  float twist = t * 7.0 - uTime * 0.22 + 1.4 * sin(t * 3.0 + uTime * 0.1);
  vec2 cs = vec2(cos(twist), sin(twist));
  float flut = vnoise(vec3(k * 3.0 + t * 6.0, t * 5.0, uTime * (0.35 + uWind * 1.6))) * (0.4 + 2.4 * abs(k)) * (0.25 + 0.75 * env) * uRibbonScale;
  vec3 p = c0 + (S * cs.x + U * cs.y) * (k * width) + U * flut;
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  float dist = max(1.0, -mv.z);
  float far = 1.0 - smoothstep(uFade.x * 1.4, uFade.y * 1.6, dist);
  float edge = 1.0 - smoothstep(0.25, 0.5, abs(k));
  float ends = smoothstep(0.0, 0.18, env);
  float dots = mix(step(0.45, fract(t * 90.0)), 1.0, smoothstep(0.05, 0.45, env));
  vAlpha = uOpacity * far * ends * dots * (0.45 + 0.55 * edge) * (0.5 + 0.5 * env);
}
`;
export const RIBBON_FRAG = LINE_FRAG;
