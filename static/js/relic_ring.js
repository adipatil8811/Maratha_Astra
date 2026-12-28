/** Homepage display: real weapon photographs circling in 3D space. */
const mountedRings = new Map();

function initRelicRings(root = document) {
  mountedRings.forEach((cleanup, ring) => {
    if (!ring.isConnected) {
      cleanup();
      mountedRings.delete(ring);
    }
  });

  root.querySelectorAll('[data-relic-ring]').forEach((ring) => {
    if (mountedRings.has(ring)) return;
    const items = Array.from(ring.querySelectorAll('.relic'));
    if (!items.length) return;

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let angle = 0;
    let drag = null;
    let moved = 0;
    let paused = false;
    let visible = true;
    let last = 0;
    let frameId = 0;

    const draw = () => {
      const rx = ring.clientWidth * 0.41;
      items.forEach((el, i) => {
        const a = angle + (i / items.length) * Math.PI * 2;
        const depth = (Math.cos(a) + 1) / 2;
        el.style.transform = `translate(-50%, -50%) translate3d(${Math.sin(a) * rx}px, ${depth * 36}px, ${(depth - 1) * 260}px)`;
        el.style.opacity = 0.3 + depth * 0.7;
        el.style.zIndex = Math.round(depth * 100);
        const label = el.lastElementChild;
        if (label) label.style.opacity = depth ** 6;
      });
    };

    const onPointerDown = (e) => { drag = e.clientX; moved = 0; };
    const onPointerUp = () => { drag = null; };
    const onPointerMove = (e) => {
      if (drag === null) return;
      angle += (e.clientX - drag) * 0.008;
      moved += Math.abs(e.clientX - drag);
      drag = e.clientX;
      draw();
    };
    const onPointerCancel = () => { drag = null; };

    ring.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('pointerup', onPointerUp);
    window.addEventListener('pointercancel', onPointerCancel);
    window.addEventListener('pointermove', onPointerMove);

    items.forEach((el, i) => {
      el.addEventListener('click', (e) => { if (e.detail > 0 && moved > 6) e.preventDefault(); });
      el.addEventListener('dragstart', (e) => e.preventDefault());
      el.addEventListener('pointerenter', () => { paused = true; });
      el.addEventListener('pointerleave', () => { paused = false; });
      el.addEventListener('focus', () => {
        paused = true;
        angle = -(i / items.length) * Math.PI * 2;
        draw();
      });
      el.addEventListener('blur', () => { paused = false; });
    });

    const tick = (now) => {
      const dt = Math.min(0.05, (now - last) / 1000 || 0);
      last = now;
      if (visible && !paused && drag === null) {
        angle += dt * 0.28;
        draw();
      }
      frameId = requestAnimationFrame(tick);
    };

    const intersectionObserver = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
    });
    intersectionObserver.observe(ring);

    const resizeObserver = new ResizeObserver(draw);
    resizeObserver.observe(ring);
    draw();
    if (!reduced) frameId = requestAnimationFrame(tick);

    mountedRings.set(ring, () => {
      cancelAnimationFrame(frameId);
      intersectionObserver.disconnect();
      resizeObserver.disconnect();
      ring.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('pointerup', onPointerUp);
      window.removeEventListener('pointercancel', onPointerCancel);
      window.removeEventListener('pointermove', onPointerMove);
    });
  });
}

initRelicRings();
document.addEventListener('ma:content-swapped', () => initRelicRings());
