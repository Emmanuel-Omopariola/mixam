import {
  ACESFilmicToneMapping,
  CanvasTexture,
  Color,
  LinearFilter,
  Mesh,
  PlaneGeometry,
  Scene,
  ShaderMaterial,
  SRGBColorSpace,
  Vector2,
  WebGLRenderer,
  PerspectiveCamera
} from "three";

const vertexShader = `
uniform float uBend;
uniform float uPress;
uniform float uTime;
uniform vec2 uPointer;
varying vec2 vUv;
void main() {
  vUv = uv;
  vec3 p = position;
  float arc = sin(uv.x * 3.14159) * uBend;
  p.z += arc * 0.35;
  p.y += arc * 0.12;
  float d = distance(uv, uPointer);
  p.z += sin(d*24.0 - uTime*9.0) * exp(-d*5.0) * uPress * 0.12;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
}
`;

const fragmentShader = `
uniform sampler2D uTexture;
uniform float uTime;
varying vec2 vUv;
void main() {
  vec4 tex = texture2D(uTexture, vec2(vUv.x, 1.0-vUv.y));
  float rounded = smoothstep(0.0, 0.06, vUv.x) * smoothstep(0.0, 0.06, vUv.y)
    * smoothstep(0.0, 0.06, 1.0-vUv.x) * smoothstep(0.0, 0.06, 1.0-vUv.y);
  gl_FragColor = vec4(tex.rgb, tex.a * rounded);
}
`;

function drawCanvas(title, lines, flipped) {
  const canvas = document.createElement("canvas");
  canvas.width = 900;
  canvas.height = 1260;
  const ctx = canvas.getContext("2d");
  if (!ctx) return canvas;

  ctx.fillStyle = flipped ? "#1A2FFB" : "#FFFFFF";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  ctx.fillStyle = flipped ? "#FFFFFF" : "#111113";
  ctx.font = "500 72px Arial";
  ctx.fillText(title, 82, 170);

  if (!flipped) {
    ctx.strokeStyle = "#AEB1BD";
    ctx.lineWidth = 2;
    ctx.setLineDash([4, 8]);
    ctx.beginPath();
    ctx.moveTo(82, 220);
    ctx.lineTo(818, 220);
    ctx.stroke();
    ctx.font = "500 34px Arial";
    lines.forEach((line, index) => {
      const y = 330 + index * 150;
      ctx.fillStyle = "#777A85";
      ctx.font = "500 22px Arial";
      ctx.fillText(String(index + 1).padStart(2, "0"), 82, y);
      ctx.fillStyle = "#111113";
      ctx.font = "500 38px Arial";
      ctx.fillText(line, 150, y);
      ctx.beginPath();
      ctx.moveTo(82, y + 52);
      ctx.lineTo(818, y + 52);
      ctx.stroke();
    });
  } else {
    ctx.strokeStyle = "#FFFFFF";
    ctx.lineWidth = 18;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.beginPath();
    if (title === "VOICE") {
      ctx.moveTo(120, 700);
      ctx.bezierCurveTo(220, 300, 680, 300, 780, 700);
      ctx.moveTo(230, 670);
      ctx.bezierCurveTo(300, 520, 600, 520, 670, 670);
    } else if (title === "SCRIPT") {
      ctx.moveTo(120, 430); ctx.lineTo(780, 430);
      ctx.moveTo(120, 600); ctx.lineTo(680, 600);
      ctx.moveTo(120, 770); ctx.lineTo(760, 770);
    } else if (title === "KAGGLE") {
      ctx.moveTo(120, 780); ctx.lineTo(300, 430); ctx.lineTo(480, 780); ctx.lineTo(660, 430); ctx.lineTo(780, 780);
    } else {
      ctx.moveTo(120, 650); ctx.lineTo(260, 650); ctx.lineTo(260, 430);
      ctx.lineTo(420, 430); ctx.lineTo(420, 840); ctx.lineTo(580, 840); ctx.lineTo(580, 540); ctx.lineTo(780, 540);
    }
    ctx.stroke();
  }
  return canvas;
}

export function mountCardSheet(canvas, container, title, lines) {
  if (!canvas) return () => {};
  let renderer;
  try {
    renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: "low-power" });
  } catch (error) {
    console.error("Could not create card sheet.", error);
    return () => {};
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = SRGBColorSpace;

  const scene = new Scene();
  const camera = new PerspectiveCamera(38, 1, 0.1, 20);
  camera.position.z = 4;

  const frontTexture = new CanvasTexture(drawCanvas(title, lines, false));
  const backTexture = new CanvasTexture(drawCanvas(title, lines, true));
  frontTexture.minFilter = frontTexture.magFilter = LinearFilter;
  backTexture.minFilter = backTexture.magFilter = LinearFilter;
  frontTexture.colorSpace = backTexture.colorSpace = SRGBColorSpace;

  const material = new ShaderMaterial({
    transparent: true,
    vertexShader,
    fragmentShader,
    uniforms: {
      uTexture: { value: frontTexture },
      uPress: { value: 0.08 },
      uBend: { value: 0.04 },
      uTime: { value: 0 },
      uPointer: { value: new Vector2(0.5, 0.5) }
    }
  });
  const geometry = new PlaneGeometry(2, 2, 64, 64);
  const mesh = new Mesh(geometry, material);
  scene.add(mesh);

  let visible = true;
  let frame = 0;
  let flipped = false;
  let angle = 0;
  let targetAngle = 0;
  let velocity = 0;
  let targetPress = 0.08;
  let pointer = new Vector2(0.5, 0.5);
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const resize = () => {
    const bounds = canvas.getBoundingClientRect();
    const width = Math.max(1, bounds.width);
    const height = Math.max(1, bounds.height);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };

  const draw = (time) => {
    frame = 0;
    if (!visible) return;
    const delta = targetAngle - angle;
    velocity += delta * 0.09;
    velocity *= 0.78;
    angle += velocity;
    mesh.rotation.y = angle;

    if (Math.cos(angle) < 0 && material.uniforms.uTexture.value !== backTexture) {
      material.uniforms.uTexture.value = backTexture;
    } else if (Math.cos(angle) >= 0 && material.uniforms.uTexture.value !== frontTexture) {
      material.uniforms.uTexture.value = frontTexture;
    }

    material.uniforms.uBend.value += ((flipped ? 0.18 : 0.04) - material.uniforms.uBend.value) * 0.08;
    material.uniforms.uPress.value += (targetPress - material.uniforms.uPress.value) * 0.12;
    material.uniforms.uTime.value = time * 0.001;
    material.uniforms.uPointer.value.lerp(pointer, 0.14);
    renderer.render(scene, camera);
    if (!reduceMotion) frame = requestAnimationFrame(draw);
  };

  const toggle = () => {
    flipped = !flipped;
    targetAngle = flipped ? Math.PI : 0;
    container.setAttribute("aria-pressed", flipped ? "true" : "false");
  };
  const onClick = (event) => { event.preventEvent?.(); toggle(); };
  const onKey = (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    toggle();
  };
  const onMove = (event) => {
    const bounds = canvas.getBoundingClientRect();
    pointer.set(
      Math.min(1, Math.max(0, (event.clientX - bounds.left) / bounds.width)),
      Math.min(1, Math.max(0, (event.clientY - bounds.top) / bounds.height))
    );
    targetPress = 0.65;
  };
  const onLeave = () => { targetPress = 0.08; };
  const onNeighbor = (event) => {
    const bounds = container.getBoundingClientRect();
    const distance = Math.abs((event.detail?.x ?? event.clientX ?? 0) - (bounds.left + bounds.width / 2));
    if (distance < 420) targetPress = Math.max(targetPress, (420 - distance) / 420 * 0.24);
  };
  const onPointerDown = (event) => {
    const bounds = canvas.getBoundingClientRect();
    window.dispatchEvent(new CustomEvent("mixam-card-ripple", {
      detail: { x: event.clientX - bounds.left + bounds.left }
    }));
  };

  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible && !reduceMotion && !frame) frame = requestAnimationFrame(draw);
  });
  observer.observe(container);
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(canvas);
  canvas.addEventListener("pointermove", onMove);
  canvas.addEventListener("pointerleave", onLeave);
  canvas.addEventListener("pointerdown", onPointerDown);
  container.addEventListener("click", onClick);
  container.addEventListener("keydown", onKey);
  window.addEventListener("mixam-card-ripple", onNeighbor);

  resize();
  if (!reduceMotion) frame = requestAnimationFrame(draw);
  else draw(performance.now());

  return () => {
    observer.disconnect();
    resizeObserver.disconnect();
    canvas.removeEventListener("pointermove", onMove);
    canvas.removeEventListener("pointerleave", onLeave);
    canvas.removeEventListener("pointerdown", onPointerDown);
    container.removeEventListener("click", onClick);
    container.removeEventListener("keydown", onKey);
    window.removeEventListener("mixam-card-ripple", onNeighbor);
    if (frame) cancelAnimationFrame(frame);
    geometry.dispose();
    material.dispose();
    frontTexture.dispose();
    backTexture.dispose();
    renderer.dispose();
  };
}
