// A short, crisp tap for anything clickable
(() => {
  const clickable = 'a,button,summary,select,label,[role=button],[role=option],[role=tab],input[type=submit],input[type=button],input[type=checkbox],input[type=radio]';
  let ctx, last = 0, on = true;
  try { on = localStorage.mixamSound !== 'off'; } catch {}
  function tap() {
    if (!on || performance.now() - last < 60) return;
    last = performance.now();
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    ctx.resume();
    const t = ctx.currentTime, n = Math.floor(ctx.sampleRate * .018);
    const buffer = ctx.createBuffer(1, n, ctx.sampleRate), data = buffer.getChannelData(0);
    for (let i = 0; i < n; i++) data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (n * .12));
    const noise = ctx.createBufferSource(), band = ctx.createBiquadFilter(), vol = ctx.createGain();
    noise.buffer = buffer; band.type = 'bandpass'; band.frequency.value = 3200; vol.gain.value = .4;
    noise.connect(band).connect(vol).connect(ctx.destination);
    noise.start(t);
    const tone = ctx.createOscillator(), soft = ctx.createGain();
    tone.frequency.setValueAtTime(1850, t);
    tone.frequency.exponentialRampToValueAtTime(1100, t + .025);
    soft.gain.setValueAtTime(.12, t);
    soft.gain.exponentialRampToValueAtTime(.001, t + .025);
    tone.connect(soft).connect(ctx.destination);
    tone.start(t); tone.stop(t + .03);
  }
  document.addEventListener('click', e => {
    const el = e.target.closest(clickable);
    if (el && !el.disabled) tap();
  }, true);
  window.mixamSound = {
    get on() { return on; },
    toggle() { on = !on; try { localStorage.mixamSound = on ? 'on' : 'off'; } catch {} return on; }
  };
})();
