import * as THREE from 'three';

const vertex = `varying vec2 vUv;
void main(){ vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }`;

// Water field in viewport space: xy = flow, z = amount of water
const paint = `
varying vec2 vUv;
uniform sampler2D uPrev;
uniform vec2 uA, uB, uFlow, uSize;
uniform float uRadius, uTime;
vec4 at(vec2 p){ return texture2D(uPrev, p / uSize); }
vec4 soft(vec2 p, float r){
  return .25 * (at(p + vec2(r, r)) + at(p + vec2(-r, r)) + at(p + vec2(r, -r)) + at(p - vec2(r, r)));
}
void main(){
  vec2 px = vUv * uSize;
  vec2 ripple = vec2(sin(px.y * .024 + uTime * 2.), cos(px.x * .019 - uTime * 1.6));
  vec2 q = px - soft(px, 28.).xy * 20. + ripple * at(px).z * 2.5;
  vec4 f = mix(at(q), soft(q, 9.), .6);
  f.xy *= .972;
  f.z = max(f.z * .98 - .002, 0.);
  vec2 p = px - uA, d = uB - uA;
  float h = clamp(dot(p, d) / max(dot(d, d), 1e-4), 0., 1.);
  float speed = min(length(uFlow), 1.);
  float brush = (1. - smoothstep(uRadius * .25, uRadius, length(p - d * h))) * step(.01, speed);
  f.xy = mix(f.xy, uFlow, brush);
  f.z = max(f.z, brush * smoothstep(0., .5, speed));
  gl_FragColor = vec4(f.xyz, 1.);
}`;

const shared = `
varying vec2 vUv;
uniform sampler2D uField;
uniform vec4 uScreen;
uniform vec2 uSize;
vec4 water(vec2 s){ return texture2D(uField, s); }
vec2 slope(vec2 s){
  vec2 e = vec2(10.) / uSize;
  return vec2(water(s + vec2(e.x, 0.)).z - water(s - vec2(e.x, 0.)).z,
              water(s + vec2(0., e.y)).z - water(s - vec2(0., e.y)).z);
}`;

// Whole page: a clear water surface with soft edges, cut out around the cards
const surface = shared + `
uniform vec4 uHoles[4];
void over(inout vec4 c, vec3 rgb, float a){ c = vec4(rgb * a, a) + c * (1. - a); }
float hole(vec2 px, vec4 r){
  vec2 d = abs(px - r.xy) - r.zw + 22.;
  return length(max(d, 0.)) + min(max(d.x, d.y), 0.) - 22.;
}
void main(){
  vec2 s = uScreen.xy + vUv * uScreen.zw;
  float w = water(s).z;
  float hue = .5 + .5 * sin(w * 14. + dot(water(s).xy, vec2(3., 2.)));
  float edge = smoothstep(.02, .16, w) * (1. - smoothstep(.16, .45, w));
  vec4 c = vec4(0.);
  over(c, vec3(.42, .52, 1.), smoothstep(0., .6, w) * .07);
  over(c, mix(vec3(.3, .45, 1.), vec3(.66, .55, 1.), hue), edge * .16);
  for (int i = 0; i < 4; i++) c *= smoothstep(-1., 1., hole(s * uSize, uHoles[i]));
  gl_FragColor = c;
}`;

// Video and images: the same water really bends the picture
const refraction = shared + `
uniform sampler2D uMedia;
uniform vec4 uMap;
uniform vec2 uDrawn;
void main(){
  vec2 s = uScreen.xy + vUv * uScreen.zw;
  vec4 f = water(s);
  vec2 off = -(f.xy * 70. + slope(s) * 90.) / uDrawn;
  vec2 base = vUv * uMap.xy + uMap.zw;
  vec3 c = vec3(0.);
  for (int i = 0; i < 9; i++) {
    vec2 o = off * (.4 + .6 * float(i) / 8.);
    c.r += texture2D(uMedia, base + o * 1.07).r;
    c.g += texture2D(uMedia, base + o).g;
    c.b += texture2D(uMedia, base + o * .93).b;
  }
  float a = smoothstep(.002, .05, f.z);
  gl_FragColor = vec4(c / 9. * a, a);
}`;

const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

function run(canvas, ratio, fragmentShader, extra, prepare) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true });
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(devicePixelRatio, ratio));
  const target = () => new THREE.WebGLRenderTarget(320, 200,
    { type: THREE.HalfFloatType, depthBuffer: false });
  let read = target(), write = target();
  const v2 = () => ({ value: new THREE.Vector2() });
  const brush = { uPrev: { value: null }, uA: v2(), uB: v2(), uFlow: v2(),
    uSize: v2(), uRadius: { value: 0 }, uTime: { value: 0 } };
  const view = { uField: { value: null }, uSize: brush.uSize,
    uScreen: { value: new THREE.Vector4() }, ...extra };
  const material = (shader, uniforms) => new THREE.ShaderMaterial({ uniforms,
    vertexShader: vertex, fragmentShader: shader, blending: THREE.NoBlending });
  const painter = material(paint, brush), viewer = material(fragmentShader, view);
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), painter);
  const scene = new THREE.Scene().add(mesh), camera = new THREE.Camera();

  let point = null, last = null, moved = -1e4, clean = false, size = '', raf;
  const move = (x, y) => { point = [x, innerHeight - y]; moved = performance.now(); };
  const mouse = e => { if (e.pointerType !== 'touch') move(e.clientX, e.clientY); };
  const touch = e => move(e.touches[0].clientX, e.touches[0].clientY);
  const start = e => { last = null; touch(e); };
  const end = () => { point = last = null; };
  const events = [['pointermove', mouse], ['touchstart', start],
    ['touchmove', touch], ['touchend', end], ['touchcancel', end]];
  events.forEach(([name, fn]) => addEventListener(name, fn, { passive: true }));

  function frame(now) {
    raf = requestAnimationFrame(frame);
    if (now - moved > 3500) {          // nothing moving: clear once and rest
      if (!clean) {
        [read, write, null].forEach(t => { renderer.setRenderTarget(t); renderer.clear(); });
        canvas.style.opacity = '0';
      }
      clean = true;
      return;
    }
    const box = canvas.getBoundingClientRect();
    if (!box.width || box.bottom < 0 || box.top > innerHeight || !prepare(box)) return;
    clean = false;
    const next = canvas.clientWidth + 'x' + canvas.clientHeight;
    if (next !== size) { size = next; renderer.setSize(canvas.clientWidth, canvas.clientHeight, false); }

    const to = point, from = last || point;
    brush.uFlow.value.set(0, 0);
    if (to) {
      brush.uA.value.set(...from);
      brush.uB.value.set(...to);
      brush.uFlow.value.set(to[0] - from[0], to[1] - from[1]).divideScalar(28).clampLength(0, 1);
    }
    last = to;
    brush.uSize.value.set(innerWidth, innerHeight);
    brush.uRadius.value = Math.min(130, Math.max(70, innerWidth * .09));
    brush.uTime.value = now / 1000;
    view.uScreen.value.set(box.left / innerWidth, 1 - box.bottom / innerHeight,
      box.width / innerWidth, box.height / innerHeight);

    brush.uPrev.value = read.texture;
    mesh.material = painter;
    renderer.setRenderTarget(write);
    renderer.render(scene, camera);
    [read, write] = [write, read];
    view.uField.value = read.texture;
    mesh.material = viewer;
    renderer.setRenderTarget(null);
    renderer.render(scene, camera);
    canvas.style.opacity = '1';
  }
  raf = requestAnimationFrame(frame);

  return () => {
    cancelAnimationFrame(raf);
    events.forEach(([name, fn]) => removeEventListener(name, fn));
    [read, write, painter, viewer, mesh.geometry, renderer].forEach(item => item.dispose());
    renderer.forceContextLoss();
    canvas.remove();
  };
}

// Water over the whole page, except elements matching the selector
export function liquidPage(selector = '.how-card') {
  if (still()) return () => {};
  const canvas = document.createElement('canvas');
  canvas.style.cssText =
    'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:9999;opacity:0';
  document.body.append(canvas);
  const holes = [0, 1, 2, 3].map(() => new THREE.Vector4());
  return run(canvas, 1, surface, { uHoles: { value: holes } }, () => {
    const cards = document.querySelectorAll(selector);
    holes.forEach((hole, i) => {
      const r = cards[i]?.getBoundingClientRect();
      if (r) hole.set(r.left + r.width / 2, innerHeight - r.top - r.height / 2, r.width / 2, r.height / 2);
      else hole.set(-9999, -9999, 0, 0);
    });
    return true;
  });
}

// media: an <img> or <video> using object-fit: cover, inside a positioned parent
export function liquid(media) {
  if (still()) return () => {};
  const canvas = document.createElement('canvas');
  canvas.style.cssText =
    'position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none;opacity:0';
  media.after(canvas);
  const isVideo = media.tagName === 'VIDEO';
  const texture = isVideo ? new THREE.VideoTexture(media) : new THREE.Texture(media);
  texture.generateMipmaps = false;
  texture.minFilter = THREE.LinearFilter;
  if (!isVideo) media.decode().then(() => { texture.needsUpdate = true; }).catch(() => {});
  const map = new THREE.Vector4(), drawn = new THREE.Vector2();
  const uniforms = { uMedia: { value: texture }, uMap: { value: map }, uDrawn: { value: drawn } };
  const stop = run(canvas, 1.5, refraction, uniforms, c => {
    const nw = media.videoWidth || media.naturalWidth;
    const nh = media.videoHeight || media.naturalHeight;
    if (!nw) return false;
    const r = media.getBoundingClientRect();
    const s = Math.max(r.width / nw, r.height / nh), dw = nw * s, dh = nh * s;
    drawn.set(dw, dh);
    map.set(c.width / dw, c.height / dh, (c.left - r.left - (r.width - dw) / 2) / dw,
      1 - (c.bottom - r.top - (r.height - dh) / 2) / dh);
    return true;
  });
  return () => { stop(); texture.dispose(); };
}