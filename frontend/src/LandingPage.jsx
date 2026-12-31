import { useEffect, useRef, useState } from "react";

function StudioLink({ children, className = "", onNavigate, tabIndex }) {
  return (
    <a
      className={className}
      href="/login"
      tabIndex={tabIndex}
      onClick={() => onNavigate?.()}
    >
      {children}
    </a>
  );
}

function WaveIcon({ active }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M3 10v4m4-8v12m4-15v18m4-14v10m4-8v6m4-4v2" stroke="currentColor" strokeWidth={active ? 1.8 : 1.35} strokeLinecap="round" />
    </svg>
  );
}

function DotWave() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const context = canvas.getContext("2d");
    if (!context) return undefined;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mobile = window.matchMedia("(max-width: 700px)").matches;
    const count = mobile ? 1200 : 4000;
    const pointer = { x: -1000, y: -1000 };
    let width = 0;
    let height = 0;
    let visible = false;
    let frame = 0;
    let dots = [];
    let start = performance.now();

    const resize = () => {
      const bounds = canvas.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(1, bounds.width);
      height = Math.max(1, bounds.height);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);

      const columns = mobile ? 40 : 100;
      const rows = Math.ceil(count / columns);
      dots = Array.from({ length: count }, (_, index) => ({
        column: index % columns,
        row: Math.floor(index / columns),
        columns,
        rows,
        seed: index * .83
      }));
    };

    const draw = (time) => {
      frame = 0;
      if (!visible) return;
      context.clearRect(0, 0, width, height);
      const elapsed = (time - start) * .001;
      for (const dot of dots) {
        const x = ((dot.column + .5) / dot.columns) * width;
        const centerY = height * .5 + Math.sin(x * .012 + elapsed * 1.1) * height * .18;
        const y = centerY + ((dot.row + .5) / dot.rows - .5) * height * .2;
        const dx = x - pointer.x;
        const dy = y - pointer.y;
        const distance = Math.hypot(dx, dy);
        let pushX = 0;
        let pushY = 0;
        if (distance < 130) {
          const force = (130 - distance) / 130;
          pushX = distance ? dx / distance * force * 34 : 0;
          pushY = distance ? dy / distance * force * 34 : 0;
        }
        context.beginPath();
        context.fillStyle = dot.seed % 11 < 2 ? "#1A2FFB" : "#FFFFFF";
        context.globalAlpha = dot.seed % 11 < 2 ? .95 : .72;
        context.arc(x + pushX, y + pushY, mobile ? .8 : 1.05, 0, Math.PI * 2);
        context.fill();
      }
      context.globalAlpha = 1;
      if (!reducedMotion) frame = requestAnimationFrame(draw);
    };

    const onMove = (event) => {
      const bounds = canvas.getBoundingClientRect();
      pointer.x = event.clientX - bounds.left;
      pointer.y = event.clientY - bounds.top;
    };
    const intersection = new IntersectionObserver((entries) => {
      visible = entries.some((entry) => entry.isIntersecting);
      if (visible && !reducedMotion && !frame) frame = requestAnimationFrame(draw);
      if (!visible && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    });
    const resizeObserver = new ResizeObserver(() => {
      resize();
      if (visible && reducedMotion) draw(performance.now());
    });

    resize();
    intersection.observe(canvas);
    resizeObserver.observe(canvas);
    canvas.addEventListener("pointermove", onMove);

    return () => {
      intersection.disconnect();
      resizeObserver.disconnect();
      canvas.removeEventListener("pointermove", onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return <canvas ref={canvasRef} className="dot-wave" aria-hidden="true" />;
}

function TransitionArtwork({ imageRef }) {
  const shellRef = useRef(null);

  useEffect(() => {
    const shell = shellRef.current;
    const windowElement = shell?.parentElement;
    const sceneElement = windowElement?.closest(".voice-transition");
    if (!shell || !windowElement || !sceneElement) return undefined;
    let scrollFrame = 0;

    const onMove = (event) => {
      const bounds = windowElement.getBoundingClientRect();
      const x = (event.clientX - bounds.left) / bounds.width - .5;
      const y = (event.clientY - bounds.top) / bounds.height - .5;
      shell.style.setProperty("--pointer-x", `${x * 24}px`);
      shell.style.setProperty("--pointer-y", `${y * 24}px`);
    };
    const onLeave = () => {
      shell.style.setProperty("--pointer-x", "0px");
      shell.style.setProperty("--pointer-y", "0px");
    };
    const updateMobileScene = () => {
      scrollFrame = 0;
      if (window.innerWidth > 700) return;

      const bounds = sceneElement.getBoundingClientRect();
      const progress = Math.min(
        1,
        Math.max(0, -bounds.top / Math.max(sceneElement.offsetHeight - window.innerHeight, 1))
      );
      const entry = Math.min(1, Math.max(0, (window.innerHeight - bounds.top) / window.innerHeight));
      windowElement.style.setProperty("--clip-top", `${96 * (1 - progress)}px`);
      windowElement.style.setProperty("--clip-side", `${16 * (1 - progress)}px`);
      windowElement.style.setProperty("--clip-radius", `${24 * (1 - progress)}px`);
      windowElement.style.setProperty("--image-scale", `${1.15 - .15 * progress}`);
      windowElement.style.setProperty(
        "--text-rise",
        `${window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 110 * (1 - entry)}%`
      );
    };
    const scheduleMobileScene = () => {
      if (!scrollFrame) scrollFrame = requestAnimationFrame(updateMobileScene);
    };

    windowElement.addEventListener("pointermove", onMove);
    windowElement.addEventListener("pointerleave", onLeave);
    window.addEventListener("scroll", scheduleMobileScene, { passive: true });
    window.addEventListener("resize", scheduleMobileScene);
    scheduleMobileScene();
    return () => {
      windowElement.removeEventListener("pointermove", onMove);
      windowElement.removeEventListener("pointerleave", onLeave);
      window.removeEventListener("scroll", scheduleMobileScene);
      window.removeEventListener("resize", scheduleMobileScene);
      if (scrollFrame) cancelAnimationFrame(scrollFrame);
    };
  }, []);

  return (
    <div className="transition-art-shell" ref={shellRef}>
      <div className="transition-art-container">
        <img ref={imageRef} className="transition-art" src="/media/mixam-voice.jpg" alt="" aria-hidden="true" />
      </div>
    </div>
  );
}

function VoiceTransitionHeadline() {
  const headlineRef = useRef(null);

  useEffect(() => {
    const headline = headlineRef.current;
    if (!headline) return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      headline.classList.toggle("is-in", entry.isIntersecting);
    }, { threshold: .6 });
    observer.observe(headline);
    return () => observer.disconnect();
  }, []);

  return (
    <h2 className="transition-headline" ref={headlineRef}>
      <span className="voice-line"><span>Your voice.</span></span>
      <span className="voice-line"><span>Any script.</span></span>
    </h2>
  );
}

function StatementHeadset() {
  const sceneRef = useRef(null);

  useEffect(() => {
    const element = sceneRef.current;
    if (!element) return undefined;
    let disposed = false;
    let disposeScene;
    import("./headset-scene.js")
      .then(({ mountHeadsetScene }) => {
        if (!disposed) disposeScene = mountHeadsetScene(element);
      })
      .catch((error) => {
        console.error("Could not load the statement headset model.", error);
      });
    return () => {
      disposed = true;
      disposeScene?.();
    };
  }, []);

  return (
    <div className="statement-headset" role="img" aria-label="3D audio-device model">
      <div ref={sceneRef} className="statement-headset-scene" aria-hidden="true" />
    </div>
  );
}

function FlowRibbon() {
  const hostRef = useRef(null);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return undefined;
    let dispose;
    let active = true;
    const media = window.matchMedia("(max-width: 700px)");
    const mount = async () => {
      dispose?.();
      dispose = undefined;
      try {
        const { CARDS, ribbon, weaveRibbon } = await import("./flow-ribbon.js");
        if (!active) return;
        if (media.matches) {
          dispose = ribbon(host, CARDS, ["#ffffff", "#ffffff"], () => 0);
          return;
        }
        const section = host.closest(".how-scene");
        const track = host.closest(".how-track");
        const wraps = Array.from(track.querySelectorAll(".card-tilt"));
        const heading = track.querySelector(".how-heading");
        const pinProgress = () => Math.max(0, Math.min(1,
          -section.getBoundingClientRect().top / Math.max(section.offsetHeight - window.innerHeight, 1)
        ));
        dispose = weaveRibbon(section, track, wraps, heading, pinProgress);
      } catch (error) {
        console.error("Could not load the card-flow ribbon.", error);
      }
    };
    media.addEventListener("change", mount);
    mount();
    return () => {
      active = false;
      media.removeEventListener("change", mount);
      dispose?.();
    };
  }, []);

  return <div className="flow-ribbon-host" ref={hostRef} aria-hidden="true" />;
}

function SampleRibbon() {
  useEffect(() => {
    const section = document.querySelector(".sample-scene");
    if (!section) return undefined;
    let dispose;
    let active = true;
    import("./flow-ribbon.js").then(({ ribbon }) => {
      if (!active) return;
      const points = [[-.06, .25], [.22, .38], [.4, .68], [.18, .84], [.12, 1.04]];
      dispose = ribbon(section, points, ["#7FA0FF", "#7FA0FF"], () => {
        const top = section.getBoundingClientRect().top;
        return Math.max(0, Math.min(1, (window.innerHeight * .9 - top) / section.offsetHeight));
      });
    }).catch((error) => console.error("Could not load the sample ribbon.", error));
    return () => {
      active = false;
      dispose?.();
    };
  }, []);
  return null;
}

function FaqRibbon() {
  const hostRef = useRef(null);

  useEffect(() => {
    const host = hostRef.current;
    const section = host?.closest(".faq-scene");
    if (!host || !section) return undefined;
    let dispose;
    let active = true;
    import("./flow-ribbon.js").then(({ ribbon }) => {
      if (!active) return;
      const points = [
        [.24, -.04], [.78, .13], [.28, .29], [.84, .46],
        [.2, .63], [.72, .81], [.42, 1.04]
      ];
      dispose = ribbon(host, points, ["#7FA0FF", "#7FA0FF"], () => {
        const top = section.getBoundingClientRect().top;
        return Math.max(0, Math.min(1,
          (window.innerHeight - top) / (window.innerHeight + section.offsetHeight)
        ));
      });
    }).catch((error) => console.error("Could not load the FAQ ribbon animation.", error));
    return () => {
      active = false;
      dispose?.();
    };
  }, []);

  return <div className="faq-ribbon-host" ref={hostRef} aria-hidden="true" />;
}

function CardDrawing({ kind }) {
  return (
    <svg className="how-card-icon" viewBox="0 0 200 200" fill="none" aria-hidden="true">
      {kind === "voice" && (
        <>
          <rect x="78" y="32" width="44" height="88" rx="22" />
          <path d="M54 92a46 46 0 0 0 92 0M100 138v28m-30 0h60" />
        </>
      )}
      {kind === "script" && (
        <>
          <rect x="45" y="28" width="110" height="144" rx="4" />
          <path d="M66 61h68M66 88h68M66 115h68M66 142h40" />
        </>
      )}
      {kind === "kaggle" && (
        <>
          <circle cx="100" cy="47" r="17" />
          <circle cx="55" cy="142" r="17" />
          <circle cx="145" cy="142" r="17" />
          <path d="m92 63-29 62m45-62 29 62M72 142h56" />
        </>
      )}
      {kind === "audio" && (
        <path d="M36 100v-20m20 48V72m20 68V60m20 80V34m20 106V60m20 68V72m20 28V80" />
      )}
    </svg>
  );
}

const howSteps = [
  { number: "01", title: "VOICE", kind: "voice", lines: ["record or upload", "PCM WAV", "2-30 seconds", "exact transcript"] },
  { number: "02", title: "SCRIPT", kind: "script", lines: ["your words", "up to 12,000 characters", "your saved voice"] },
  { number: "03", title: "KAGGLE", kind: "kaggle", lines: ["private job", "run it yourself", "upload audio when ready"] },
  { number: "04", title: "AUDIO", kind: "audio", lines: ["preview", "download WAV", "download MP3"] }
];

function HowCards() {
  const containerRef = useRef(null);
  const [flippedCards, setFlippedCards] = useState(() => new Set());

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;
    const wrappers = Array.from(container.querySelectorAll(".card-tilt"));
    const disposers = [];
    wrappers.forEach((wrap) => {
      const card = wrap.firstElementChild;
      if (!card) return;
      const move = (event) => {
        const bounds = wrap.getBoundingClientRect();
        const x = (event.clientX - bounds.left) / bounds.width - .5;
        const y = (event.clientY - bounds.top) / bounds.height - .5;
        card.style.transform = `perspective(900px) rotateX(${-y * 16}deg) rotateY(${x * 16}deg) translateZ(20px)`;
      };
      const reset = () => { card.style.transform = ""; };
      wrap.addEventListener("pointermove", move);
      wrap.addEventListener("pointerdown", move);
      ["pointerleave", "pointerup", "pointercancel"].forEach((type) => wrap.addEventListener(type, reset));
      disposers.push(() => {
        wrap.removeEventListener("pointermove", move);
        wrap.removeEventListener("pointerdown", move);
        ["pointerleave", "pointerup", "pointercancel"].forEach((type) => wrap.removeEventListener(type, reset));
      });
    });
    return () => {
      disposers.forEach((dispose) => dispose());
    };
  }, []);

  const flipCard = (index) => {
    setFlippedCards((previous) => {
      const next = new Set(previous);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  };

  return (
    <div className="how-cards" ref={containerRef}>
      <FlowRibbon />
      {howSteps.map((step, index) => (
        <div className={`card-tilt${index % 2 ? " alt" : ""}`} key={step.title}>
          <article
            className="how-card"
            role="button"
            tabIndex={0}
            aria-label={`${step.title}: ${step.lines.join(", ")}`}
            aria-pressed={flippedCards.has(index)}
            data-flipped={flippedCards.has(index)}
            onClick={() => flipCard(index)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                flipCard(index);
              }
            }}
          >
            <div className="how-card-inner">
              <div className="how-card-face how-card-front">
                <div className="how-card-top"><span>{step.number}</span><span>MIXAM</span></div>
                <h3>{step.title}</h3>
                <ul className="how-card-lines">
                  {step.lines.map((line, lineIndex) => (
                    <li key={line}><span>{String(lineIndex + 1).padStart(2, "0")}</span>{line}</li>
                  ))}
                </ul>
                <div className="how-card-bottom">{step.title}</div>
              </div>
              <div className="how-card-face how-card-back">
                <CardDrawing kind={step.kind} />
              </div>
            </div>
            <span className="how-card-accessible">{step.title}. {step.lines.join(". ")}.</span>
          </article>
        </div>
      ))}
    </div>
  );
}

function SampleWave() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const context = canvas.getContext("2d");
    if (!context) return undefined;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mobile = window.matchMedia("(max-width: 700px)").matches;
    const targetCount = mobile ? 1200 : 4000;
    const pointer = { x: -1000, y: -1000 };
    let width = 0;
    let height = 0;
    let visible = false;
    let frame = 0;
    let dots = [];
    let start = performance.now();

    const resize = () => {
      const bounds = canvas.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(1, bounds.width);
      height = Math.max(1, bounds.height);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);

      dots = [];
      const cols = mobile ? 32 : 70;
      const rows = Math.ceil(targetCount / cols);
      for (let row = 0; row < rows; row += 1) {
        for (let col = 0; col < cols; col += 1) {
          if (dots.length >= targetCount) break;
          dots.push({
            x: ((col + 0.5) / cols) * width,
            y: ((row + 0.5) / rows) * height,
            seed: dots.length * 0.83
          });
        }
      }
    };

    const draw = (time) => {
      frame = 0;
      if (!visible) return;
      context.clearRect(0, 0, width, height);
      const elapsed = (time - start) * 0.001;
      for (const dot of dots) {
        const wave = Math.sin(dot.x * 0.018 + elapsed * 1.25 + dot.seed * 0.08);
        const y = dot.y + wave * 12;
        const dx = dot.x - pointer.x;
        const dy = y - pointer.y;
        const distance = Math.sqrt(dx * dx + dy * dy);
        let pushX = 0;
        let pushY = 0;
        if (distance < 130) {
          const force = (130 - distance) / 130;
          pushX = distance ? dx / distance * force * 34 : 0;
          pushY = distance ? dy / distance * force * 34 : 0;
        }
        const blue = dot.seed % 11 < 2;
        context.beginPath();
        context.fillStyle = blue ? "#1A2FFB" : "#FFFFFF";
        context.globalAlpha = blue ? 0.95 : 0.72;
        context.arc(dot.x + pushX, y + pushY, mobile ? 0.75 : 1.05, 0, Math.PI * 2);
        context.fill();
      }
      context.globalAlpha = 1;
      if (!reducedMotion) frame = requestAnimationFrame(draw);
    };

    const onMove = (event) => {
      const bounds = canvas.getBoundingClientRect();
      pointer.x = event.clientX - bounds.left;
      pointer.y = event.clientY - bounds.top;
    };
    const intersection = new IntersectionObserver((entries) => {
      visible = entries.some((entry) => entry.isIntersecting);
      if (visible && !reducedMotion && !frame) frame = requestAnimationFrame(draw);
      if (!visible && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    });
    const resizeObserver = new ResizeObserver(() => {
      resize();
      if (visible && reducedMotion) draw(performance.now());
    });

    resize();
    intersection.observe(canvas);
    resizeObserver.observe(canvas);
    canvas.addEventListener("pointermove", onMove);

    return () => {
      intersection.disconnect();
      resizeObserver.disconnect();
      canvas.removeEventListener("pointermove", onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return <canvas ref={canvasRef} className="sample-wave-canvas" aria-hidden="true" />;
}

function FaqScene() {
  const [openIndex, setOpenIndex] = useState(-1);
  const items = [
    ["What sample do I need?", "A 2-30 second PCM WAV."],
    ["Why a transcript?", "Mixam needs the exact words spoken in the sample."],
    ["How long can a script be?", "Up to 12,000 characters."],
    ["Do I start Kaggle myself?", "Yes. Mixam prepares the private notebook; you tap Run All in Kaggle."],
    ["What can I download?", "WAV or MP3."]
  ];

  return (
    <section className="faq-scene" aria-labelledby="faq-title">
      <FaqRibbon />
      <header className="faq-heading">
        <h2 id="faq-title">FAQ</h2>
      </header>
      <div className="faq-rows">
        {items.map(([question, answer], index) => {
          const open = openIndex === index;
          const panelId = `faq-answer-${index}`;
          return (
            <article className={`faq-row${open ? " is-open" : ""}`} key={question}>
              <h3>
                <button
                  type="button"
                  aria-expanded={open}
                  aria-controls={panelId}
                  onClick={() => setOpenIndex(open ? -1 : index)}
                >
                  <span>{question}</span>
                  <i aria-hidden="true"><b /><b /></i>
                </button>
              </h3>
              <div className="faq-answer" id={panelId} aria-hidden={!open}>
                <div><p>{answer}</p></div>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}

function FinaleTide() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const context = canvas.getContext("2d");
    if (!context) return undefined;

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mobile = window.matchMedia("(max-width: 700px)").matches;
    const pointer = { x: -1000, y: -1000 };
    let width = 0;
    let height = 0;
    let visible = false;
    let frame = 0;
    let particles = [];
    let start = performance.now();

    const resize = () => {
      const bounds = canvas.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(1, bounds.width);
      height = Math.max(1, bounds.height);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);

      const count = mobile ? 650 : 1900;
      particles = Array.from({ length: count }, (_, index) => ({
        x: ((index * 47.31) % 100) / 100 * width,
        y: height * (0.42 + ((index * 31.17) % 100) / 100 * 0.58),
        size: mobile ? 2 + (index % 4) : 2 + (index % 5),
        shape: index % 4,
        seed: index * 0.73
      }));
    };

    const drawShape = (particle, x, y, size) => {
      context.fillStyle = "#FFFFFF";
      if (particle.shape === 0) {
        context.beginPath();
        context.arc(x, y, size, 0, Math.PI * 2);
        context.fill();
      } else if (particle.shape === 1) {
        context.fillRect(x - size, y - size, size * 2, size * 2);
      } else if (particle.shape === 2) {
        context.beginPath();
        context.moveTo(x, y - size * 1.25);
        context.lineTo(x + size * 1.15, y + size);
        context.lineTo(x - size * 1.15, y + size);
        context.closePath();
        context.fill();
      } else {
        context.fillRect(x - size * 1.25, y - size * 0.28, size * 2.5, size * 0.56);
        context.fillRect(x - size * 0.28, y - size * 1.25, size * 0.56, size * 2.5);
      }
    };

    const draw = (time) => {
      frame = 0;
      if (!visible) return;
      context.clearRect(0, 0, width, height);
      const elapsed = (time - start) * 0.001;
      const scrollProgress = Math.max(0, Math.min(1, (window.scrollY - (canvas.offsetTop || 0)) / Math.max(height, 1)));
      for (const particle of particles) {
        const wave = Math.sin(particle.x * 0.018 + elapsed * 1.1 + particle.seed) * 8;
        let y = particle.y - scrollProgress * height * 0.8 + wave;
        y = ((y % (height + 80)) + (height + 80)) % (height + 80) - 40;
        let x = particle.x + Math.sin(particle.seed + elapsed * 0.45) * 5;

        const dx = x - pointer.x;
        const dy = y - pointer.y;
        const distance = Math.sqrt(dx * dx + dy * dy);
        if (distance < 110) {
          const force = (110 - distance) / 110;
          x += distance ? dx / distance * force * 28 : 0;
          y += distance ? dy / distance * force * 28 : 0;
        }
        drawShape(particle, x, y, particle.size);
      }
      if (!reducedMotion) frame = requestAnimationFrame(draw);
    };

    const onMove = (event) => {
      const bounds = canvas.getBoundingClientRect();
      pointer.x = event.clientX - bounds.left;
      pointer.y = event.clientY - bounds.top;
    };
    const intersection = new IntersectionObserver((entries) => {
      visible = entries.some((entry) => entry.isIntersecting);
      if (visible && !reducedMotion && !frame) frame = requestAnimationFrame(draw);
      if (!visible && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
      }
    });
    const resizeObserver = new ResizeObserver(() => {
      resize();
      if (visible && reducedMotion) draw(performance.now());
    });

    resize();
    intersection.observe(canvas);
    resizeObserver.observe(canvas);
    canvas.addEventListener("pointermove", onMove);

    return () => {
      intersection.disconnect();
      resizeObserver.disconnect();
      canvas.removeEventListener("pointermove", onMove);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);

  return <canvas ref={canvasRef} className="finale-tide-canvas" aria-hidden="true" />;
}

export default function LandingPage() {
  const heroVideoRef = useRef(null);
  const voiceImageRef = useRef(null);
  const scrollThumbRef = useRef(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [soundOn, setSoundOn] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadValue, setLoadValue] = useState(0);
  const [reducedMotion, setReducedMotion] = useState(() =>
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );

  useEffect(() => {
    window.dispatchEvent(new Event("mixam:landing-ready"));
  }, []);

  useEffect(() => {
    const query = window.matchMedia("(prefers-reduced-motion: reduce)");
    const updatePreference = () => setReducedMotion(query.matches);
    query.addEventListener("change", updatePreference);
    return () => query.removeEventListener("change", updatePreference);
  }, []);

  useEffect(() => {
    const video = heroVideoRef.current;
    if (!video) return;
    if (reducedMotion) {
      video.pause();
    } else if (video.paused) {
      video.play().catch((error) => {
        if (error.name !== "AbortError") console.error("Could not autoplay the Mixam hero video.", error);
      });
    }
  }, [reducedMotion]);

  useEffect(() => {
    const video = heroVideoRef.current;
    const image = voiceImageRef.current;
    if (!video || !image) return undefined;
    const app = document.getElementById("app");
    let active = true;
    let liquidEffects;
    let initialized = false;
    let cleanups = [];

    const cleanup = () => {
      initialized = false;
      cleanups.forEach((dispose) => dispose());
      cleanups = [];
    };
    const syncEffects = () => {
      if (!active || !liquidEffects) return;
      if (app?.classList.contains("studio-open")) {
        cleanup();
        return;
      }
      if (initialized) return;
      initialized = true;
      try {
        cleanups.push(liquidEffects.liquid(video));
        cleanups.push(liquidEffects.liquid(image));
        cleanups.push(liquidEffects.liquidPage(".how-card"));
      } catch (error) {
        cleanup();
        console.error("Could not initialize the landing liquid effects.", error);
      }
    };
    const observer = new MutationObserver(syncEffects);
    if (app) observer.observe(app, { attributes: true, attributeFilter: ["class"] });
    import("./liquid.js").then((effects) => {
      if (!active) return;
      liquidEffects = effects;
      syncEffects();
    }).catch((error) => {
      console.error("Could not load the landing liquid effects.", error);
    });

    return () => {
      active = false;
      observer.disconnect();
      cleanup();
    };
  }, []);

  useEffect(() => {
    const start = performance.now();
    let frame = 0;
    let active = true;
    let timeout;

    const count = (time) => {
      if (!active) return;
      const progress = Math.min(.95, (time - start) / 4000);
      setLoadValue(Math.round(progress * 100));
      frame = requestAnimationFrame(count);
    };
    frame = requestAnimationFrame(count);

    const video = heroVideoRef.current;
    const videoReady = new Promise((resolve) => {
      if (!video || video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
        resolve();
        return;
      }
      video.addEventListener("loadeddata", resolve, { once: true });
      video.addEventListener("error", resolve, { once: true });
      video.preload = "auto";
      video.load();
    });
    const headsetAssetReady = import("./headset-scene.js")
      .then(({ loadHeadsetAsset }) => loadHeadsetAsset())
      .catch((error) => {
        console.error("Could not preload the headset asset.", error);
      });

    let settled = false;
    const finish = () => {
      if (settled || !active) return;
      settled = true;
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      if (timeout) window.clearTimeout(timeout);
      setLoadValue(100);
      setLoading(false);
    };
    Promise.allSettled([videoReady, headsetAssetReady]).then(finish);
    timeout = window.setTimeout(finish, 4000);

    return () => {
      active = false;
      if (frame) cancelAnimationFrame(frame);
      if (timeout) window.clearTimeout(timeout);
    };
  }, []);

  useEffect(() => {
    const app = document.getElementById("app");
    let lenis;
    let gsap;
    let scrollTrigger;
    let LenisConstructor;
    let context;
    let ticker;
    let tickerRunning = false;
    let active = true;

    const syncLandingBody = () => {
      const visible = !app?.classList.contains("studio-open");
      document.body.classList.toggle("landing-mode", visible);
      document.documentElement.classList.toggle("landing-scroll-hidden", visible);
      if (visible) {
        if (!lenis && LenisConstructor) {
          lenis = new LenisConstructor({
            autoRaf: false,
            lerp: 0.07,
            wheelMultiplier: 0.85,
            smoothWheel: true
          });
          lenis.on("scroll", scrollTrigger.update);
          lenis.on("scroll", updateScrollThumb);
          ticker = (time) => lenis?.raf(time * 1000);
        }
        if (gsap && ticker && !tickerRunning) {
          gsap.ticker.add(ticker);
          tickerRunning = true;
        }
        scrollTrigger?.getAll().forEach((trigger) => trigger.enable(false, false));
        if (scrollTrigger) scrollTrigger.refresh();
      } else {
        if (gsap && ticker && tickerRunning) {
          gsap.ticker.remove(ticker);
          tickerRunning = false;
        }
        lenis?.destroy();
        lenis = undefined;
        ticker = undefined;
        scrollTrigger?.getAll().forEach((trigger) => trigger.disable(false));
      }
    };
    syncLandingBody();

    const updateScrollThumb = (state) => {
      const scroll = typeof state?.scroll === "number" ? state.scroll : window.scrollY;
      const limit = typeof state?.limit === "number"
        ? state.limit
        : Math.max(document.documentElement.scrollHeight - window.innerHeight, 1);
      const progress = Math.min(1, Math.max(0, scroll / Math.max(limit, 1)));
      scrollThumbRef.current?.style.setProperty("--scroll-thumb-offset", `${progress * 112}px`);
    };
    window.addEventListener("scroll", updateScrollThumb, { passive: true });
    window.addEventListener("resize", updateScrollThumb);
    updateScrollThumb();

    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reducedMotion) {
      Promise.all([
        import("gsap"),
        import("gsap/ScrollTrigger"),
        import("lenis")
      ]).then(([gsapModule, scrollTriggerModule, lenisModule]) => {
        if (!active) return;
        gsap = gsapModule.gsap;
        scrollTrigger = scrollTriggerModule.ScrollTrigger;
        LenisConstructor = lenisModule.default;
        gsap.registerPlugin(scrollTrigger);
        gsap.ticker.lagSmoothing(0);

        context = gsap.context(() => {
          const mobile = window.matchMedia("(max-width: 700px)").matches;

          gsap.fromTo(".hero-line-inner",
            { yPercent: 110 },
            { yPercent: 0, duration: 0.75, stagger: 0.09, ease: "power3.out", delay: 0.35 }
          );
          gsap.fromTo(".hero-media, .hero-scroll",
            { y: 24, opacity: 0 },
            { y: 0, opacity: 1, duration: 0.65, stagger: 0.12, ease: "power3.out", delay: 0.55 }
          );

          if (!mobile) {
            gsap.timeline({
              scrollTrigger: {
                trigger: ".voice-transition",
                start: "top top",
                end: "+=180%",
                scrub: 0.7,
                pin: true,
                anticipatePin: 1,
                invalidateOnRefresh: true
              }
            })
              .fromTo(".transition-window", {
                width: "82vw",
                height: "66vh",
                marginTop: "14vh",
                borderRadius: "24px"
              }, {
                width: "100vw",
                height: "100vh",
                marginTop: "0",
                borderRadius: "0px",
                ease: "none"
              })
              .fromTo(".transition-art", { scale: 1.15 }, { scale: 1, ease: "none" }, 0)
              .fromTo(".transition-caption", { opacity: 0, y: 18 }, {
                opacity: 1,
                y: 0,
                ease: "none"
              }, 0.66);
          }

          gsap.to(".statement-word", {
            opacity: 1,
            ease: "none",
            stagger: 0.035,
            scrollTrigger: {
              trigger: ".statement-scene",
              start: "top 65%",
              end: "bottom 62%",
              scrub: 0.45
            }
          });

          scrollTrigger.create({
            trigger: ".sample-scene",
            start: "top 50%",
            end: "bottom 50%",
            onEnter: () => document.querySelector(".site-nav")?.classList.add("nav-on-dark"),
            onLeaveBack: () => document.querySelector(".site-nav")?.classList.remove("nav-on-dark"),
            onLeave: () => document.querySelector(".site-nav")?.classList.remove("nav-on-dark")
          });

          scrollTrigger.create({
            trigger: ".how-scene",
            start: "top 50%",
            end: "bottom 50%",
            onEnter: () => document.querySelector(".site-nav")?.classList.add("nav-on-blue"),
            onLeaveBack: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue"),
            onLeave: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue")
          });

          gsap.fromTo(".finale-letter",
            { yPercent: 125, opacity: 0 },
            {
              yPercent: 0,
              opacity: 1,
              duration: 0.55,
              stagger: 0.018,
              ease: "power3.out",
              scrollTrigger: {
                trigger: ".finale-scene",
                start: "top 72%",
                once: true
              }
            }
          );

          gsap.fromTo(".footer-wordmark span",
            { yPercent: 110 },
            {
              yPercent: 0,
              duration: 0.7,
              stagger: 0.04,
              ease: "power3.out",
              scrollTrigger: {
                trigger: ".landing-footer",
                start: "top 78%",
                once: true
              }
            }
          );

          gsap.fromTo(".landing-footer", { yPercent: 12 }, {
            yPercent: 0,
            ease: "none",
            scrollTrigger: {
              trigger: ".landing-footer",
              start: "top bottom",
              end: "top 35%",
              scrub: true
            }
          });

          scrollTrigger.create({
            trigger: ".finale-scene",
            start: "top 50%",
            end: "bottom 50%",
            onEnter: () => document.querySelector(".site-nav")?.classList.add("nav-on-blue"),
            onLeaveBack: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue"),
            onLeave: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue")
          });

          scrollTrigger.create({
            trigger: ".faq-scene",
            start: "top 50%",
            end: "bottom 50%",
            onEnter: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue"),
            onLeaveBack: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue")
          });

          scrollTrigger.create({
            trigger: ".landing-footer",
            start: "top 70%",
            end: "bottom 70%",
            onEnter: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue"),
            onLeaveBack: () => document.querySelector(".site-nav")?.classList.remove("nav-on-blue")
          });

          gsap.fromTo(".sample-scene",
            { y: mobile ? "0%" : "12%", borderRadius: "24px 24px 0 0" },
            {
              y: "0%",
              borderRadius: "24px 24px 0 0",
              ease: "none",
              scrollTrigger: {
                trigger: ".sample-scene",
                start: "top 100%",
                end: "top 25%",
                scrub: 0.65
              }
            }
          );

          if (!mobile) {
            const scene = document.querySelector(".how-scene");
            const track = document.querySelector(".how-track");
            const pinDistance = () => {
              const distance = Math.max(track.scrollWidth - window.innerWidth, 0);
              scene.style.height = `${window.innerHeight + distance}px`;
              return distance;
            };
            pinDistance();
            gsap.timeline({
              scrollTrigger: {
                trigger: ".how-scene",
                start: "top top",
                end: () => `+=${pinDistance()}`,
                scrub: 0.8,
                pin: ".how-pin",
                anticipatePin: 1,
                invalidateOnRefresh: true,
                onRefreshInit: pinDistance
              }
            })
              .to(".how-track", {
                x: () => -pinDistance(),
                ease: "none"
              });
          }

          gsap.fromTo(".card-tilt",
            { rotationY: -18, rotationZ: -5, y: 48, opacity: 0 },
            {
              rotationY: 0,
              rotationZ: 0,
              y: 0,
              opacity: 1,
              duration: 0.65,
              stagger: 0.12,
              ease: "power3.out",
              scrollTrigger: {
                trigger: ".how-scene",
                start: "top 65%",
                once: true
              }
            }
          );

          scrollTrigger.create({
            trigger: ".voice-transition",
            start: "top 40%",
            end: "bottom 40%",
            onEnter: () => document.querySelector(".site-nav")?.classList.add("nav-on-dark"),
            onLeaveBack: () => document.querySelector(".site-nav")?.classList.remove("nav-on-dark"),
            onLeave: () => document.querySelector(".site-nav")?.classList.remove("nav-on-dark")
          });

          gsap.utils.toArray(".hero-line-inner").forEach((line) => {
            gsap.fromTo(line,
              { scaleX: 1, skewX: 0 },
              {
                scaleX: 1.018,
                skewX: -1,
                ease: "none",
                scrollTrigger: {
                  trigger: ".hero-scene",
                  start: "top top",
                  end: "bottom top",
                  scrub: 0.5
                }
              }
            );
          });
        }, document.querySelector(".public-landing"));
        syncLandingBody();
      }).catch((error) => {
        console.error("Landing page motion could not be initialized.", error);
      });
    }

    const magneticElements = document.querySelectorAll("[data-magnetic]");
    const cleanups = [];
    magneticElements.forEach((element) => {
      const onMove = (event) => {
        const bounds = element.getBoundingClientRect();
        const x = event.clientX - (bounds.left + bounds.width / 2);
        const y = event.clientY - (bounds.top + bounds.height / 2);
        element.style.transform = `translate(${x * 0.12}px, ${y * 0.12}px)`;
      };
      const onLeave = () => { element.style.transform = "translate(0, 0)"; };
      element.addEventListener("pointermove", onMove);
      element.addEventListener("pointerleave", onLeave);
      cleanups.push(() => {
        element.removeEventListener("pointermove", onMove);
        element.removeEventListener("pointerleave", onLeave);
      });
    });

    return () => {
      active = false;
      window.removeEventListener("scroll", updateScrollThumb);
      window.removeEventListener("resize", updateScrollThumb);
      cleanups.forEach((cleanup) => cleanup());
      context?.revert();
      if (gsap && ticker) gsap.ticker.remove(ticker);
      lenis?.destroy();
      document.body.classList.remove("landing-mode");
      document.documentElement.classList.remove("landing-scroll-hidden");
      document.querySelector(".site-nav")?.classList.remove("nav-on-dark");
      document.querySelector(".site-nav")?.classList.remove("nav-on-blue");
    };
  }, []);

  const closeMenu = () => setMenuOpen(false);

  const playSoftTone = () => {
    if (!soundOn) return;
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!AudioContext) return;
      const audio = new AudioContext();
      const oscillator = audio.createOscillator();
      const gain = audio.createGain();
      oscillator.type = "sine";
      oscillator.frequency.setValueAtTime(520, audio.currentTime);
      oscillator.frequency.exponentialRampToValueAtTime(680, audio.currentTime + 0.08);
      gain.gain.setValueAtTime(0.025, audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.0001, audio.currentTime + 0.12);
      oscillator.connect(gain);
      gain.connect(audio.destination);
      oscillator.start();
      oscillator.stop(audio.currentTime + 0.12);
      oscillator.addEventListener("ended", () => audio.close());
    } catch {
      // Interface audio is optional and is never required for navigation.
    }
  };

  const toggleSound = () => {
    setSoundOn((activeNow) => {
      if (!activeNow) window.setTimeout(playSoftTone, 0);
      return !activeNow;
    });
  };

  return (
    <div className="public-landing">
      {loading && (
        <div className="preloader" role="status" aria-label={`Loading ${loadValue}%`}>
          <span>MIXAM</span>
          <strong>{String(loadValue).padStart(3, "0")}</strong>
        </div>
      )}
      <div className="landing-scroll-progress" aria-hidden="true">
        <span ref={scrollThumbRef} />
      </div>
      <div className="plus-grid" aria-hidden="true" />
      <header
        className="site-nav"
        onKeyDown={(event) => {
          if (event.key === "Escape") setMenuOpen(false);
        }}
      >
        <a className="wordmark" href="#top" aria-label="Mixam home" data-magnetic>MIXAM</a>
        <div className="nav-actions">
          <button
            className="wave-button"
            type="button"
            aria-label={soundOn ? "Turn interface sound off" : "Turn interface sound on"}
            aria-pressed={soundOn}
            onClick={toggleSound}
            data-magnetic
          >
            <WaveIcon active={soundOn} />
          </button>
          <StudioLink
            className="nav-pill nav-pill-dark"
            onNavigate={() => { closeMenu(); playSoftTone(); }}
          >OPEN STUDIO <span aria-hidden="true">•</span></StudioLink>
          <button
            className="nav-pill nav-pill-soft menu-toggle"
            type="button"
            aria-expanded={menuOpen}
            aria-controls="landing-menu"
            onClick={() => { setMenuOpen((open) => !open); playSoftTone(); }}
            data-magnetic
          >
            MENU <span aria-hidden="true">••</span>
          </button>
        </div>
        <nav
          id="landing-menu"
          className={`menu-panel${menuOpen ? " is-open" : ""}`}
          aria-label="Main navigation"
          aria-hidden={!menuOpen}
        >
          <a href="#voice-transition" tabIndex={menuOpen ? 0 : -1} onClick={closeMenu} data-magnetic>THE VOICE <span aria-hidden="true">↘</span></a>
          <a href="/guide" tabIndex={menuOpen ? 0 : -1} onClick={closeMenu} data-magnetic>SETUP GUIDE <span aria-hidden="true">↗</span></a>
          <StudioLink
            className="menu-studio-link"
            tabIndex={menuOpen ? 0 : -1}
            onNavigate={() => { closeMenu(); playSoftTone(); }}
          >OPEN STUDIO <span aria-hidden="true">↗</span></StudioLink>
        </nav>
      </header>

      <main id="top">
        <section className={`hero-scene${reducedMotion ? " prefers-reduced-motion" : ""}`} aria-labelledby="landing-title">
          <div className="hero-copy">
            <h1 id="landing-title">
              <span className="text-mask"><span className="hero-line-inner">Your voice, narrating</span></span>
              <span className="text-mask"><span className="hero-line-inner">every video you make.</span></span>
              <span className="text-mask"><span className="hero-line-inner">Record once, then</span></span>
              <span className="text-mask"><span className="hero-line-inner">write anything.</span></span>
            </h1>
          </div>
          <div className="hero-media media-window">
            <div className="hero-poster" aria-hidden="true" />
            <video
              ref={heroVideoRef}
              src="/media/mixam-hero.mp4"
              poster="/media/mixam-hero-poster.jpg"
              autoPlay={!reducedMotion}
              muted
              loop
              playsInline
              preload="auto"
              aria-label="Muted, looping Mixam hero footage"
            />
          </div>
          <div className="hero-scroll" aria-label="Explore">
            <span>EXPLORE</span>
          </div>
        </section>

        <section id="voice-transition" className="voice-transition" aria-label="Your voice, any script">
          <div className="transition-sticky">
            <div className="transition-window">
              <TransitionArtwork imageRef={voiceImageRef} />
              <div className="transition-content">
                <VoiceTransitionHeadline />
                <p className="transition-caption">Save a short sample once, then narrate your videos.</p>
              </div>
            </div>
          </div>
        </section>

        <section className="statement-scene" aria-labelledby="statement-title">
          <div className="statement-copy">
            <h2 id="statement-title">
              {Array.from("A short sample. Your script. Narration you can download.".split(/(\s+)/)).map((segment, index) => (
                segment.trim()
                  ? <span className="statement-word" key={`${segment}-${index}`}>{segment} </span>
                  : null
              ))}
            </h2>
          </div>
          <StatementHeadset />
        </section>

        <section className="sample-scene" aria-labelledby="sample-title">
          <SampleWave />
          <SampleRibbon />
          <div className="sample-meta">
            <h2 id="sample-title">THE SAMPLE</h2>
            <p>2-30 seconds of PCM WAV, with its exact transcript.</p>
          </div>
        </section>

        <section className="how-scene" aria-labelledby="how-title">
          <div className="how-pin">
            <div className="how-track">
              <header className="how-heading">
                <h2 id="how-title"><span>HOW IT</span><span>WORKS</span></h2>
              </header>

              <HowCards />
            </div>
          </div>
        </section>

        <FaqScene />

        <section className="finale-scene" aria-labelledby="finale-title">
          <FinaleTide />
          <h2 id="finale-title" className="finale-title" aria-label="Let your voice do the work.">
            {Array.from("Let your voice do the work.").map((letter, index) => (
              <span className="finale-letter" aria-hidden="true" key={`${letter}-${index}`}>
                {letter === " " ? "\u00A0" : letter}
              </span>
            ))}
          </h2>
          <StudioLink
            className="finale-studio-button"
            onNavigate={closeMenu}
          >OPEN STUDIO</StudioLink>
        </section>
      </main>

      <footer className="landing-footer">
        <nav className="footer-links" aria-label="Footer">
          <a href="#how-title">How it works</a>
          <a href="#faq-title">FAQ</a>
          <a href="/guide">Setup guide</a>
          <StudioLink onNavigate={closeMenu}>Open studio</StudioLink>
        </nav>
        <p className="footer-permission">Only clone a voice you have permission to use.</p>
        <button
          className="back-to-top"
          type="button"
          onClick={() => window.scrollTo({
            top: 0,
            behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"
          })}
        >
          Back to top <span aria-hidden="true">↑</span>
        </button>
        <div className="footer-wordmark" aria-label="MIXAM">
          {"MIXAM".split("").map((letter, index) => (
            <span key={`${letter}-${index}`} aria-hidden="true">{letter}</span>
          ))}
        </div>
      </footer>
    </div>
  );
}
