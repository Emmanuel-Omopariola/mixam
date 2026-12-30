import {
  DoubleSide,
  LinearFilter,
  Mesh,
  OrthographicCamera,
  PlaneGeometry,
  Scene,
  ShaderMaterial,
  SRGBColorSpace,
  WebGLRenderer,
  CanvasTexture,
  Vector2
} from "three";

const vertexShader = `
uniform float uBend, uPress, uTime;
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

const clamp = (value, min = 0, max = 1) => Math.min(max, Math.max(min, value));

function makeCardTexture(card, back) {
  const scale = 2;
  const width = 300;
  const height = 420;
  const canvas = document.createElement("canvas");
  canvas.width = width * scale;
  canvas.height = height * scale;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Could not create a card texture.");
  context.scale(scale, scale);

  if (back) {
    context.fillStyle = "#1A2FFB";
    context.beginPath();
    context.roundRect(0, 0, width, height, 24);
    context.fill();
    context.strokeStyle = "#fff";
    context.lineWidth = 3;
    context.lineCap = "round";
    context.lineJoin = "round";
    context.translate(width / 2, height / 2 - 12);
    if (card.kind === "voice") {
      context.beginPath();
      context.roundRect(-22, -66, 44, 96, 22);
      context.moveTo(-44, -8);
      context.quadraticCurveTo(-44, 44, 0, 44);
      context.quadraticCurveTo(44, 44, 44, -8);
      context.moveTo(0, 44);
      context.lineTo(0, 70);
      context.moveTo(-28, 70);
      context.lineTo(28, 70);
      context.stroke();
    } else if (card.kind === "script") {
      context.strokeRect(-48, -68, 96, 136);
      [-35, -8, 19, 46].forEach((y, index) => {
        context.beginPath();
        context.moveTo(-30, y);
        context.lineTo(index === 3 ? 18 : 30, y);
        context.stroke();
      });
    } else if (card.kind === "kaggle") {
      [[0, -50], [-52, 36], [52, 36]].forEach(([x, y]) => {
        context.beginPath();
        context.arc(x, y, 15, 0, Math.PI * 2);
        context.stroke();
      });
      context.beginPath();
      context.moveTo(-8, -38);
      context.lineTo(-43, 23);
      context.moveTo(8, -38);
      context.lineTo(43, 23);
      context.moveTo(-35, 36);
      context.lineTo(35, 36);
      context.stroke();
    } else {
      const bars = [20, 42, 64, 34, 76, 48, 30, 60, 38, 22];
      bars.forEach((bar, index) => {
        const x = -90 + index * 20;
        context.beginPath();
        context.moveTo(x, -bar / 2);
        context.lineTo(x, bar / 2);
        context.stroke();
      });
    }
    return canvas;
  }

  context.fillStyle = "#fff";
  context.beginPath();
  context.roundRect(0, 0, width, height, 24);
  context.fill();
  context.fillStyle = "#15151a";
  context.font = "500 9px 'General Sans', Arial, sans-serif";
  context.letterSpacing = "1px";
  context.fillText(card.number, 22, 38);
  context.textAlign = "right";
  context.fillText("MIXAM", width - 22, 38);
  context.textAlign = "left";
  context.letterSpacing = "0px";
  context.font = "500 54px 'General Sans', Arial, sans-serif";
  context.letterSpacing = "-3px";
  context.fillText(card.title, 22, 126);
  context.strokeStyle = "#aeb1bd";
  context.lineWidth = 1;
  context.setLineDash([2, 4]);
  context.beginPath();
  context.moveTo(22, 145);
  context.lineTo(width - 22, 145);
  context.stroke();
  context.setLineDash([]);
  context.font = "400 13px 'General Sans', Arial, sans-serif";
  context.letterSpacing = "0px";
  card.lines.forEach((line, index) => {
    const y = 182 + index * 48;
    context.fillStyle = "#777a85";
    context.font = "500 8px 'General Sans', Arial, sans-serif";
    context.fillText(String(index + 1).padStart(2, "0"), 22, y);
    context.fillStyle = "#15151a";
    context.font = "400 13px 'General Sans', Arial, sans-serif";
    context.fillText(line, 57, y);
    context.strokeStyle = "#aeb1bd";
    context.setLineDash([2, 4]);
    context.beginPath();
    context.moveTo(22, y + 20);
    context.lineTo(width - 22, y + 20);
    context.stroke();
    context.setLineDash([]);
  });
  context.save();
  context.translate(width / 2, height - 31);
  context.rotate(Math.PI);
  context.fillStyle = "#dfe1ea";
  context.font = "500 48px 'General Sans', Arial, sans-serif";
  context.textAlign = "center";
  context.fillText(card.title, 0, 0);
  context.restore();
  return canvas;
}

function toTexture(canvas) {
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  texture.minFilter = LinearFilter;
  texture.magFilter = LinearFilter;
  return texture;
}

export function mountStepCards(container, cards) {
  let renderer;
  let geometry;
  let visible = false;
  let frame = 0;
  let elapsed = 0;
  let lastFrameTime = 0;
  let activeIndex = -1;
  let pointer = new Vector2(.5, .5);
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const scene = new Scene();
  const camera = new OrthographicCamera(-1, 1, 1, -1, .1, 10);
  camera.position.z = 5;
  const meshes = [];
  const textures = [];
  const cardNodes = Array.from(container.querySelectorAll(".how-card"));

  try {
    renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
  } catch (error) {
    container.classList.add("is-fallback");
    console.error("Card sheets require WebGL; showing their accessible HTML fallback.", error);
    return () => container.classList.remove("is-fallback");
  }

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.domElement.className = "card-sheets-canvas";
  renderer.domElement.setAttribute("aria-hidden", "true");
  container.append(renderer.domElement);
  geometry = new PlaneGeometry(2, 2, 64, 64);

  cards.forEach((card, index) => {
    const front = toTexture(makeCardTexture(card, false));
    const back = toTexture(makeCardTexture(card, true));
    textures.push(front, back);
    const uniforms = {
      uFront: { value: front },
      uBack: { value: back },
      uTurn: { value: 0 },
      uBend: { value: .08 },
      uPress: { value: 0 },
      uTime: { value: 0 },
      uPointer: { value: new Vector2(-1, -1) }
    };
    const fragmentShader = `
uniform sampler2D uFront;
uniform sampler2D uBack;
uniform float uTurn;
varying vec2 vUv;
void main() {
  vec4 front = texture2D(uFront, vUv);
  vec4 back = texture2D(uBack, vUv);
  gl_FragColor = mix(front, back, step(0.5, uTurn));
}
`;
    const material = new ShaderMaterial({ uniforms, vertexShader, fragmentShader, side: DoubleSide, transparent: true });
    const mesh = new Mesh(geometry, material);
    mesh.userData = { index, flip: 0, flipTarget: 0, enter: 0, x: 0, y: 0, targetX: 0, targetY: 0, baseX: 0, baseY: 0 };
    mesh.scale.set(150, 210, 1);
    meshes.push(mesh);
    scene.add(mesh);
  });

  const getProgress = () => {
    const section = container.closest(".how-scene");
    return section
      ? clamp(-section.getBoundingClientRect().top / Math.max(section.offsetHeight - window.innerHeight, 1))
      : 0;
  };
  const resize = () => {
    const bounds = container.getBoundingClientRect();
    const width = Math.max(bounds.width, 1);
    const height = Math.max(bounds.height, 1);
    renderer.setSize(width, height, false);
    camera.left = -width / 2;
    camera.right = width / 2;
    camera.top = height / 2;
    camera.bottom = -height / 2;
    camera.updateProjectionMatrix();
    updateCardPositions();
    renderer.render(scene, camera);
    schedule();
  };
  const updateCardPositions = () => {
    const bounds = container.getBoundingClientRect();
    cardNodes.forEach((node, index) => {
      const rect = node.getBoundingClientRect();
      const mesh = meshes[index];
      mesh.userData.baseX = rect.left - bounds.left + rect.width / 2 - bounds.width / 2;
      mesh.userData.baseY = bounds.height / 2 - (rect.top - bounds.top + rect.height / 2);
      mesh.scale.set(rect.width / 2, rect.height / 2, 1);
    });
  };
  const render = (time) => {
    frame = 0;
    if (!visible) return;
    const delta = Math.min((time - lastFrameTime) / 1000, .05);
    lastFrameTime = time;
    elapsed += delta;
    const progress = getProgress();
    updateCardPositions();
    meshes.forEach((mesh, index) => {
      const userData = mesh.userData;
      const uniform = mesh.material.uniforms;
      const enter = clamp((progress * 2.25) - index * .2);
      userData.enter = reducedMotion ? 1 : userData.enter + (enter - userData.enter) * .08;
      const flipped = cardNodes[index].dataset.flipped === "true";
      userData.flipTarget = flipped ? Math.PI : 0;
      userData.flip = reducedMotion ? userData.flipTarget : userData.flip + (userData.flipTarget - userData.flip) * .14;
      const neighbor = activeIndex < 0 ? 0 : Math.max(0, 1 - Math.abs(index - activeIndex) / 2);
      userData.targetX = neighbor * (index < activeIndex ? -11 : index > activeIndex ? 11 : 0);
      userData.targetY = neighbor * (index === activeIndex ? -8 : 8);
      userData.x += (userData.targetX - userData.x) * .09;
      userData.y += (userData.targetY - userData.y) * .09;
      mesh.position.x = userData.baseX + userData.x;
      mesh.position.y = userData.baseY + userData.y + (1 - userData.enter) * 55;
      mesh.rotation.y = -.36 * (1 - userData.enter) + userData.flip + (reducedMotion || index !== activeIndex ? 0 : (pointer.x - .5) * .1);
      mesh.rotation.z = (index % 2 ? .045 : -.045) * (1 - userData.enter) + (reducedMotion || index !== activeIndex ? 0 : (pointer.x - .5) * .05);
      mesh.rotation.x = reducedMotion ? 0 : (.5 - pointer.y) * .1;
      uniform.uTurn.value = userData.flip > Math.PI / 2 ? 1 : 0;
      uniform.uBend.value = .08 + (!reducedMotion && index === activeIndex ? .06 : 0);
      uniform.uPress.value += ((!reducedMotion && index === activeIndex ? 1 : 0) - uniform.uPress.value) * .15;
      uniform.uTime.value = reducedMotion ? 0 : elapsed;
      if (index === activeIndex) uniform.uPointer.value.copy(pointer);
      else uniform.uPointer.value.set(-1, -1);
    });
    renderer.render(scene, camera);
    if (!reducedMotion) frame = requestAnimationFrame(render);
  };
  const schedule = () => {
    if (visible && !frame) frame = requestAnimationFrame(render);
  };
  const getCardIndex = (target) => {
    const card = target.closest(".how-card");
    return card ? cardNodes.indexOf(card) : -1;
  };
  const onPointerMove = (event) => {
    const index = getCardIndex(event.target);
    activeIndex = index;
    if (index >= 0) {
      const bounds = cardNodes[index].getBoundingClientRect();
      pointer.set(clamp((event.clientX - bounds.left) / bounds.width), 1 - clamp((event.clientY - bounds.top) / bounds.height));
    } else {
      pointer.set(.5, .5);
    }
    schedule();
  };
  const onPointerDown = (event) => {
    activeIndex = getCardIndex(event.target);
    if (activeIndex >= 0) {
      const bounds = cardNodes[activeIndex].getBoundingClientRect();
      pointer.set(clamp((event.clientX - bounds.left) / bounds.width), 1 - clamp((event.clientY - bounds.top) / bounds.height));
    }
    schedule();
  };
  const onPointerLeave = () => {
    activeIndex = -1;
    pointer.set(.5, .5);
  };
  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible) schedule();
    else if (frame) {
      cancelAnimationFrame(frame);
      frame = 0;
    }
  });
  const resizeObserver = new ResizeObserver(resize);
  observer.observe(container);
  resizeObserver.observe(container);
  container.addEventListener("pointermove", onPointerMove);
  container.addEventListener("pointerdown", onPointerDown);
  container.addEventListener("pointerleave", onPointerLeave);
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", resize);
  resize();
  schedule();

  return () => {
    observer.disconnect();
    resizeObserver.disconnect();
    container.removeEventListener("pointermove", onPointerMove);
    container.removeEventListener("pointerdown", onPointerDown);
    container.removeEventListener("pointerleave", onPointerLeave);
    window.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", resize);
    if (frame) cancelAnimationFrame(frame);
    meshes.forEach((mesh) => mesh.material.dispose());
    textures.forEach((texture) => texture.dispose());
    geometry.dispose();
    renderer.dispose();
    renderer.domElement.remove();
    container.classList.remove("is-fallback");
  };
}
