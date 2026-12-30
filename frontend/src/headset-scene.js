import {
  AmbientLight,
  Box3,
  DirectionalLight,
  Group,
  MathUtils,
  PerspectiveCamera,
  Scene,
  SRGBColorSpace,
  Sphere,
  Vector2,
  WebGLRenderer
} from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

let headsetAssetPromise;

export function loadHeadsetAsset() {
  if (!headsetAssetPromise) {
    headsetAssetPromise = new Promise((resolve, reject) => {
      new GLTFLoader().load("/models/headset.glb", resolve, undefined, reject);
    });
  }
  return headsetAssetPromise;
}

export function mountHeadsetScene(container) {
  const renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = SRGBColorSpace;
  container.append(renderer.domElement);

  const scene = new Scene();
  const camera = new PerspectiveCamera();
  scene.add(new AmbientLight(0xffffff, 2));
  const keyLight = new DirectionalLight(0xffffff, 2);
  keyLight.position.set(-3, 5, 8);
  scene.add(keyLight);
  const fillLight = new DirectionalLight(0xffffff, 1);
  fillLight.position.set(4, 1, -4);
  scene.add(fillLight);

  const pointer = new Vector2();
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let visible = false;
  let disposed = false;
  let frame = 0;
  let pivot;
  let sphere;

  const fit = () => {
    const width = container.clientWidth;
    const height = container.clientHeight;
    if (!width || !height) return;
    renderer.setSize(width, height);
    camera.aspect = width / height;
    if (!sphere) return;
    const v = MathUtils.degToRad(camera.fov) / 2;
    const side = Math.atan(Math.tan(v) * camera.aspect);
    const distance = sphere.radius / Math.sin(Math.min(v, side)) * 1.1;
    camera.position.set(0, 0, distance);
    camera.lookAt(0, 0, 0);
    camera.near = distance / 100;
    camera.far = distance * 10;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
    schedule();
  };

  const render = () => {
    frame = 0;
    if (!visible || !pivot) return;
    if (!reducedMotion) {
      pivot.rotation.x += (pointer.y * .07 - pivot.rotation.x) * .035;
      const scrollTilt = Math.sin(window.scrollY * .003) * .32;
      pivot.rotation.y += (pointer.x * .18 + scrollTilt - pivot.rotation.y) * .035;
    }
    renderer.render(scene, camera);
    if (!reducedMotion) frame = requestAnimationFrame(render);
  };

  function schedule() {
    if (visible && !reducedMotion && !frame) frame = requestAnimationFrame(render);
  }

  const onPointerMove = (event) => {
    const bounds = container.getBoundingClientRect();
    pointer.x = ((event.clientX - bounds.left) / bounds.width) * 2 - 1;
    pointer.y = 1 - ((event.clientY - bounds.top) / bounds.height) * 2;
  };
  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible) {
      renderer.render(scene, camera);
      schedule();
    } else if (frame) {
      cancelAnimationFrame(frame);
      frame = 0;
    }
  });
  const resizeObserver = new ResizeObserver(fit);
  observer.observe(container);
  resizeObserver.observe(container);
  container.addEventListener("pointermove", onPointerMove);
  window.addEventListener("scroll", schedule, { passive: true });
  fit();

  loadHeadsetAsset().then((gltf) => {
    if (disposed) return;
    const model = gltf.scene.clone(true);
    model.updateMatrixWorld(true);
    const box = new Box3().setFromObject(model, true);
    sphere = box.getBoundingSphere(new Sphere());
    model.position.sub(sphere.center);
    pivot = new Group();
    pivot.add(model);
    scene.add(pivot);
    container.classList.add("is-ready");
    fit();
  }).catch((error) => {
    container.classList.add("is-failed");
    console.error("Could not load /models/headset.glb in the statement scene.", error);
  });

  return () => {
    disposed = true;
    observer.disconnect();
    resizeObserver.disconnect();
    container.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("scroll", schedule);
    if (frame) cancelAnimationFrame(frame);
    renderer.dispose();
    renderer.domElement.remove();
    container.classList.remove("is-ready", "is-failed");
  };
}
