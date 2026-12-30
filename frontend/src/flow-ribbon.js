const clamp = (value) => Math.min(1, Math.max(0, value));

export function smooth(points) {
  let path = `M${points[0][0]} ${points[0][1]}`;
  for (let index = 0; index < points.length - 1; index += 1) {
    const a = points[index - 1] || points[index];
    const b = points[index];
    const c = points[index + 1];
    const e = points[index + 2] || c;
    path += `C${b[0] + (c[0] - a[0]) / 6} ${b[1] + (c[1] - a[1]) / 6} ` +
      `${c[0] - (e[0] - b[0]) / 6} ${c[1] - (e[1] - b[1]) / 6} ${c[0]} ${c[1]}`;
  }
  return path;
}

export const CARDS = [
  [.04, -.38], [.08, .55], [.20, .84], [.32, .55], [.26, .22], [.20, .50],
  [.40, .86], [.58, .18], [.74, .10], [.85, .55], [.96, 1.38]
];

export const END = [
  [.94, -.03], [.80, .22], [.45, .16], [.20, .38], [.36, .58], [.56, .42],
  [.40, .34], [.28, .60], [.50, .84], [.50, 1.05]
];

const MOBILE_CARDS = [
  [.50, -.38], [.30, .12], [.70, .28], [.34, .45], [.66, .62], [.28, .80], [.50, 1.38]
];

function mobilePoints(host, wraps) {
  const height = host.offsetHeight;
  const hostTop = host.getBoundingClientRect().top;
  const points = [[.15, -.03]];
  wraps.forEach((wrap, index) => {
    const top = (wrap.getBoundingClientRect().top - hostTop) / height;
    const cardHeight = wrap.offsetHeight / height;
    points.push([index % 2 ? .06 : .94, top + cardHeight / 2]);
    points.push([.5, top + cardHeight + 36 / height]);
  });
  points.push([.85, 1.03]);
  return points;
}

export function ribbon(host, points, [from, to], progress) {
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  const defs = document.createElementNS(namespace, "defs");
  const gradient = document.createElementNS(namespace, "linearGradient");
  const path = document.createElementNS(namespace, "path");
  const gradientId = `flow-ribbon-${Math.random().toString(36).slice(2)}`;

  svg.classList.add("flow-ribbon");
  svg.setAttribute("aria-hidden", "true");
  gradient.id = gradientId;
  const start = document.createElementNS(namespace, "stop");
  start.setAttribute("stop-color", from);
  const end = document.createElementNS(namespace, "stop");
  end.setAttribute("offset", "1");
  end.setAttribute("stop-color", to);
  gradient.append(start, end);
  defs.append(gradient);
  path.setAttribute("pathLength", "1");
  path.setAttribute("stroke", `url(#${gradientId})`);
  path.setAttribute("stroke-dasharray", "1 2");
  svg.append(defs, path);
  host.append(svg);

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let shown = 0;
  let previousScrollY = window.scrollY;
  let speed = 0;
  let visible = false;
  let frame = 0;
  const wraps = Array.from((host.parentElement || host).querySelectorAll(".card-tilt"));
  const mobile = window.matchMedia("(max-width: 700px)");
  let mobilePath = [];

  const rebuildPoints = () => {
    mobilePath = mobilePoints(host, wraps);
  };
  rebuildPoints();
  const draw = (time = 0) => {
    frame = 0;
    if (!visible) return;
    const scrollDelta = Math.min(Math.abs(window.scrollY - previousScrollY), 60);
    speed += (scrollDelta - speed) * .06;
    previousScrollY = window.scrollY;

    const width = Math.max(host.clientWidth, 1);
    const height = Math.max(host.clientHeight, 1);
    const sway = reducedMotion ? 0 : 8 + speed * .8;
    const elapsed = time / 1000;
    const currentPoints = mobile.matches && wraps.length
      ? mobilePath
      : reducedMotion && wraps.length
        ? MOBILE_CARDS
        : points;
    const d = smooth(currentPoints.map(([x, y], index) => {
      const pointSway = index === 0 || index === currentPoints.length - 1 ? 0 : sway;
      return [
        x * width + Math.sin(elapsed * 1.1 + index * 1.7) * pointSway,
        y * height + Math.cos(elapsed * 1.3 + index * 1.3) * pointSway
      ];
    }));
    path.setAttribute("d", d);
    path.setAttribute("stroke-width", String(Math.max(22, Math.min(64, window.innerWidth * .04))));

    const bounds = host.getBoundingClientRect();
    const mobileProgress = (window.innerHeight - bounds.top) / (window.innerHeight + host.offsetHeight);
    const progressValue = clamp(mobile.matches ? mobileProgress : progress());
    shown += (progressValue - shown) * .08;
    path.setAttribute("stroke-dashoffset", String(1 - shown));

    if (!reducedMotion) {
      frame = requestAnimationFrame(draw);
    }
  };
  const schedule = () => {
    if (visible && reducedMotion && !frame) frame = requestAnimationFrame(draw);
  };
  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible && !frame) frame = requestAnimationFrame(draw);
    if (!visible && frame) {
      cancelAnimationFrame(frame);
      frame = 0;
    }
  });
  const resize = () => {
    rebuildPoints();
    schedule();
  };
  const resizeObserver = new ResizeObserver(resize);
  observer.observe(host);
  resizeObserver.observe(host);
  window.addEventListener("resize", resize);
  window.addEventListener("scroll", schedule, { passive: true });

  return () => {
    observer.disconnect();
    resizeObserver.disconnect();
    window.removeEventListener("resize", resize);
    window.removeEventListener("scroll", schedule);
    if (frame) cancelAnimationFrame(frame);
    svg.remove();
  };
}

export function weaveRibbon(section, track, wraps, heading, pinProgress) {
  const clamp = (value) => Math.min(1, Math.max(0, value));
  track.insertAdjacentHTML("beforeend", '<svg class="weave back" aria-hidden="true"><path pathLength="1" stroke-dasharray="1 2"/></svg>');
  const ribbon = track.lastElementChild;
  const path = ribbon.querySelector("path");
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let points = [];
  let reachAt = [];
  let shown = 0;
  let raf;

  function build() {
    const viewportWidth = window.innerWidth;
    const width = track.offsetWidth;
    const height = track.offsetHeight;
    const cardPoints = wraps.flatMap((wrap, index) => {
      const centerX = wrap.offsetLeft + wrap.offsetWidth / 2;
      const upper = index % 2 === 0;
      const cardY = wrap.offsetTop + wrap.offsetHeight * (upper ? .18 : .82);
      if (index === wraps.length - 1) return [[centerX, cardY]];
      const next = wraps[index + 1];
      const nextX = next.offsetLeft + next.offsetWidth / 2;
      const gapX = (centerX + nextX) / 2;
      const gapY = wrap.offsetTop + wrap.offsetHeight * (upper ? .82 : .18);
      return [[centerX, cardY], [gapX, gapY]];
    });
    points = [[viewportWidth * .12, -60],
      [heading.offsetLeft + heading.offsetWidth * .2, height * .5],
      [heading.offsetLeft + heading.offsetWidth * .65, height * .82],
      ...cardPoints,
      [width - viewportWidth * .07, height * .5], [width - viewportWidth * .06, height + 80]];
    path.setAttribute("d", smooth(points));
    const length = path.getTotalLength();
    let max = 0;
    reachAt = Array.from({ length: 201 }, (_, index) => {
      max = Math.max(max, path.getPointAtLength(length * index / 200).x);
      return max;
    });
  }

  function frame(time = 0) {
    raf = requestAnimationFrame(frame);
    const bounds = section.getBoundingClientRect();
    if (bounds.bottom < 0 || bounds.top > window.innerHeight) return;
    const d = smooth(points.map(([x, y], index) => {
      const sway = still || !index || index === points.length - 1 ? 0 : 9;
      return [x + Math.sin(time / 900 + index * 1.7) * sway,
        y + Math.cos(time / 1100 + index * 1.3) * sway];
    }));
    const reach = clamp(1 - bounds.top / window.innerHeight) * window.innerWidth * .75 +
      pinProgress() * (track.offsetWidth - window.innerWidth * .7);
    const index = reachAt.findIndex((value) => value >= reach);
    shown += ((still || index < 0 ? 1 : index / 200) - shown) * .08;
    path.setAttribute("d", d);
    path.setAttribute("stroke-dashoffset", 1 - shown);
    path.setAttribute("stroke-width", Math.max(22, Math.min(64, window.innerWidth * .04)));
    path.style.opacity = shown < .005 ? 0 : 1;
  }

  const observer = new ResizeObserver(build);
  observer.observe(track);
  document.fonts.ready.then(build);
  build();
  frame();
  return () => {
    cancelAnimationFrame(raf);
    observer.disconnect();
    ribbon.remove();
  };
}
