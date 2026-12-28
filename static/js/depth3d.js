/** Pointer tilt, scroll reveal and hero parallax. Skipped for reduced motion. */
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)').matches;

const CARDS = '.artifact-tile, .pillar-card, .council-tile, .stat-box, .exhibit-card, .dossier-card, '
  + '.essay-panel, .spec-panel, .timeline-node, .historiography-box, .photo-figure, .warrior-portrait-panel, '
  + '.detail-viewer-box';
// Cards holding a 3D viewer or map must stay still so dragging inside them works.
const NO_TILT = '.viewer-stage, iframe, canvas, .leaflet-container';

function bindTilt(card) {
  card.addEventListener('pointerenter', () => card.classList.add('tilt-on'));
  card.addEventListener('pointermove', (e) => {
    const r = card.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width - 0.5;
    const y = (e.clientY - r.top) / r.height - 0.5;
    // Wide or tall panels tilt less, so their text stays easy to read.
    const maxX = Math.min(14, 4200 / r.height);
    const maxY = Math.min(16, 4600 / r.width);
    card.style.setProperty('--rx', `${(-y * maxX).toFixed(2)}deg`);
    card.style.setProperty('--ry', `${(x * maxY).toFixed(2)}deg`);
    card.style.setProperty('--gx', `${((x + 0.5) * 100).toFixed(1)}%`);
    card.style.setProperty('--gy', `${((y + 0.5) * 100).toFixed(1)}%`);
    card.style.setProperty('--ix', `${(-x * 10).toFixed(1)}px`);
    card.style.setProperty('--iy', `${(-y * 10).toFixed(1)}px`);
  });
  card.addEventListener('pointerleave', () => {
    ['--rx', '--ry', '--ix', '--iy'].forEach((p) => card.style.removeProperty(p));
  });
}

function bindReveal(cards) {
  if (!('IntersectionObserver' in window)) return;
  const io = new IntersectionObserver((entries) => {
    let order = 0;
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      const el = entry.target;
      io.unobserve(el);
      el.style.setProperty('--delay', `${(order++ % 4) * 90}ms`);
      el.classList.replace('reveal-wait', 'reveal-in');
      // Drop the class afterwards so the tilt transform can take over.
      el.addEventListener('animationend', () => el.classList.remove('reveal-in'), { once: true });
    });
  }, { threshold: 0.08 });

  cards.forEach((el) => {
    // Only hide what is still below the fold, so nothing visible flickers.
    if (el.getBoundingClientRect().top < window.innerHeight) return;
    el.classList.add('reveal-wait');
    io.observe(el);
  });
}

if (!reduced) {
  const cards = Array.from(document.querySelectorAll(CARDS));
  if (finePointer) cards.filter((c) => !c.querySelector(NO_TILT)).forEach(bindTilt);
  bindReveal([...cards, ...document.querySelectorAll('.section-heading')]);

  const hero = document.querySelector('.hero-section, .detail-hero');
  if (hero && finePointer) {
    hero.addEventListener('pointermove', (e) => {
      const r = hero.getBoundingClientRect();
      hero.style.setProperty('--px', ((e.clientX - r.left) / r.width - 0.5).toFixed(3));
      hero.style.setProperty('--py', ((e.clientY - r.top) / r.height - 0.5).toFixed(3));
    });
  }
}

// Scroll progress bar and back-to-top button (useful with or without motion).
const bar = document.querySelector('.read-progress');
const toTop = document.querySelector('.to-top');
if (bar && toTop) {
  const update = () => {
    const max = document.documentElement.scrollHeight - window.innerHeight;
    bar.style.transform = `scaleX(${max > 0 ? Math.min(1, window.scrollY / max) : 0})`;
    toTop.classList.toggle('is-shown', window.scrollY > 500);
  };
  window.addEventListener('scroll', update, { passive: true });
  toTop.addEventListener('click', () => window.scrollTo({ top: 0, behavior: reduced ? 'auto' : 'smooth' }));
  update();
}
