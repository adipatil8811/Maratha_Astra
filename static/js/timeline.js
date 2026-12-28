/**
 * MARATHA ASTRA — Royal Scroll Timeline ("CHRONICLES OF SWARAJYA")
 * - Flowing mathematically generated curved SVG gold timeline passing directly
 *   through every event marker (alternating above/below royal oval portraits).
 * - Smooth centering focus bringing the selected Maharaja/event portrait to the center.
 * - Drag-to-explore, mouse-wheel/trackpad horizontal scroll, Prev/Next, ArrowLeft/ArrowRight.
 * - Safe DOM updates (zero innerHTML sinks, strict CSP compliant).
 * - Seamless EN/MR language toggle preserving the currently selected event.
 * - Automatically converts cleanly to vertical royal scroll on mobile (<= 767px).
 */

let _rsResizeHandler = null;
let _rsKeyHandler = null;
let _rsSelectedEventId = null;

function isSafeHref(url) {
  if (!url || typeof url !== 'string') return false;
  if (url.startsWith('/') && !url.startsWith('//')) return true;
  try {
    const parsed = new URL(url, window.location.origin);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:';
  } catch (_) {
    return false;
  }
}

function buildSmoothCurvePath(points) {
  if (!points || points.length === 0) return '';
  if (points.length === 1) return `M ${points[0].x} ${points[0].y}`;
  let d = `M ${points[0].x.toFixed(1)} ${points[0].y.toFixed(1)}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const mx = (p0.x + p1.x) / 2;
    d += ` C ${mx.toFixed(1)} ${p0.y.toFixed(1)}, ${mx.toFixed(1)} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return d;
}

function initRoyalScrollTimeline() {
  const page = document.getElementById('royal-scroll-page');
  const viewport = document.getElementById('rs-viewport');
  const track = document.getElementById('rs-track');
  if (!page || !viewport || !track) return;

  const _t = (k, vars = null) => (typeof window.tJs === 'function' ? window.tJs(k, vars) : k);
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const mobileMq = window.matchMedia('(max-width: 767px)');

  if (_rsResizeHandler) {
    window.removeEventListener('resize', _rsResizeHandler);
    _rsResizeHandler = null;
  }
  if (_rsKeyHandler) {
    document.removeEventListener('keydown', _rsKeyHandler);
    _rsKeyHandler = null;
  }

  let events = [];
  let eras = [];
  let meta = {};
  try {
    events = JSON.parse((document.getElementById('rs-events-data') || {}).textContent || '[]');
  } catch (_) {
    events = [];
  }
  try {
    eras = JSON.parse((document.getElementById('rs-eras-data') || {}).textContent || '[]');
  } catch (_) {
    eras = [];
  }
  try {
    meta = JSON.parse((document.getElementById('rs-meta-data') || {}).textContent || '{}');
  } catch (_) {
    meta = {};
  }

  if (events.length === 0) return;

  const eventsById = new Map(events.map((e) => [String(e.id), e]));
  const eventEls = Array.from(track.querySelectorAll('.rs-event'));
  const eraBtns = Array.from(page.querySelectorAll('.rs-era-btn'));
  const curveSvg = document.getElementById('rs-curve-svg');
  const curveBase = document.getElementById('rs-curve-base');
  const curveEcho = document.getElementById('rs-curve-echo');
  const curveProgress = document.getElementById('rs-curve-progress');
  const prevBtns = [document.getElementById('rs-prev-btn'), document.getElementById('rs-panel-prev')].filter(Boolean);
  const nextBtns = [document.getElementById('rs-next-btn'), document.getElementById('rs-panel-next')].filter(Boolean);
  const activeEraLabel = document.getElementById('rs-active-era-label');
  const progressCount = document.getElementById('rs-progress-count');
  const progressFill = document.getElementById('rs-progress-fill');

  // Detail Panel References
  const detailOverview = document.getElementById('rs-detail-overview');
  const detailOval = document.getElementById('rs-detail-oval');
  const detailAuth = document.getElementById('rs-detail-auth');
  const detailDate = document.getElementById('rs-detail-date');
  const detailCert = document.getElementById('rs-detail-certainty');
  const detailEra = document.getElementById('rs-detail-era');
  const detailTitle = document.getElementById('rs-detail-title');
  const detailSubject = document.getElementById('rs-detail-subject');
  const detailSummary = document.getElementById('rs-detail-summary');
  const learnMoreBtn = document.getElementById('rs-learn-more-btn');
  const detailsDrawer = document.getElementById('rs-event-details');
  const dossierLink = document.getElementById('rs-dossier-link');
  const drawerExp = document.getElementById('rs-drawer-explanation');
  const drawerSigWrap = document.getElementById('rs-drawer-sig-wrap');
  const drawerSig = document.getElementById('rs-drawer-significance');
  const drawerSrcWrap = document.getElementById('rs-drawer-sources-wrap');
  const drawerSrc = document.getElementById('rs-drawer-sources');
  const drawerPeopleWrap = document.getElementById('rs-drawer-people-wrap');
  const drawerPeople = document.getElementById('rs-drawer-people');
  const drawerPlacesWrap = document.getElementById('rs-drawer-places-wrap');
  const drawerPlaces = document.getElementById('rs-drawer-places');
  const drawerGalleryWrap = document.getElementById('rs-drawer-gallery-wrap');
  const drawerGallery = document.getElementById('rs-drawer-gallery');

  let markerPoints = [];
  let activeIndex = 0;

  // Determine initial selected event (preserving across EN/MR language switch)
  const initialId =
    _rsSelectedEventId && eventsById.has(String(_rsSelectedEventId))
      ? String(_rsSelectedEventId)
      : (meta.default_event_id && eventsById.has(String(meta.default_event_id))
          ? String(meta.default_event_id)
          : String(events[0].id));

  const initialIdx = events.findIndex((e) => String(e.id) === initialId);
  activeIndex = initialIdx >= 0 ? initialIdx : 0;

  function layoutCurve() {
    if (mobileMq.matches) {
      track.style.width = '';
      eventEls.forEach((el) => {
        el.style.left = '';
        el.style.top = '';
      });
      markerPoints = [];
      return;
    }

    const vw = viewport.clientWidth || 1000;
    const isTablet = vw < 980;
    const step = isTablet ? 228 : 284;
    const sidePad = Math.max(vw / 2, isTablet ? 200 : 320);
    const totalW = sidePad * 2 + Math.max(0, events.length - 1) * step;
    const trackH = isTablet ? 490 : 540;
    const midY = trackH / 2;
    const amplitude = isTablet ? 34 : 42;

    track.style.width = `${totalW}px`;
    if (curveSvg) {
      curveSvg.setAttribute('viewBox', `0 0 ${totalW} ${trackH}`);
      curveSvg.style.width = `${totalW}px`;
      curveSvg.style.height = `${trackH}px`;
    }

    markerPoints = [];
    const echoPoints = [];

    // Lead-in anchor for a graceful continuous entrance off the left edge
    const firstX = sidePad;
    const firstY = midY + Math.sin(0) * amplitude;
    const leadIn = { x: Math.max(0, firstX - 240), y: midY - amplitude * 0.35 };

    events.forEach((ev, idx) => {
      const x = firstX + idx * step;
      const waveY = midY + Math.sin(idx * 0.85) * amplitude;
      const pt = { x, y: waveY };
      markerPoints.push(pt);
      echoPoints.push({ x, y: waveY + 12 });

      const el = eventEls[idx];
      if (el) {
        el.style.left = `${x.toFixed(1)}px`;
        el.style.top = `${waveY.toFixed(1)}px`;
      }
    });

    const lastPt = markerPoints[markerPoints.length - 1];
    const leadOut = { x: lastPt.x + 240, y: midY + amplitude * 0.35 };

    if (curveBase) {
      curveBase.setAttribute('d', buildSmoothCurvePath([leadIn, ...markerPoints, leadOut]));
    }
    if (curveEcho) {
      curveEcho.setAttribute('d', buildSmoothCurvePath([{ x: leadIn.x, y: leadIn.y + 12 }, ...echoPoints, { x: leadOut.x, y: leadOut.y + 12 }]));
    }
    updateProgressCurve();
  }

  function updateProgressCurve() {
    if (!curveProgress || mobileMq.matches || markerPoints.length === 0) return;
    const slice = markerPoints.slice(0, activeIndex + 1);
    const leadIn = { x: Math.max(0, markerPoints[0].x - 240), y: (markerPoints[0].y + markerPoints[Math.min(1, markerPoints.length - 1)].y) / 2 - 14 };
    curveProgress.setAttribute('d', buildSmoothCurvePath([leadIn, ...slice]));
  }

  function centerEvent(idx, smooth = true) {
    if (mobileMq.matches || !markerPoints[idx]) return;
    const targetX = markerPoints[idx].x - viewport.clientWidth / 2;
    viewport.scrollTo({
      left: Math.max(0, targetX),
      behavior: smooth && !reducedMotion ? 'smooth' : 'auto',
    });
  }

  function makePlaceholderMat(monogram) {
    const mat = document.createElement('span');
    mat.className = 'rs-placeholder-mat';
    const orn = document.createElement('span');
    orn.className = 'rs-placeholder-ornament';
    orn.textContent = '✦';
    const init = document.createElement('span');
    init.className = 'rs-placeholder-initial';
    init.textContent = monogram || 'M';
    mat.appendChild(orn);
    mat.appendChild(init);
    return mat;
  }

  function updateDetailPanel(ev) {
    if (!ev) return;

    if (detailOverview) {
      detailOverview.classList.add('is-swapping');
    }

    // Collapse progressive disclosure drawer cleanly on event switch
    if (detailsDrawer) {
      detailsDrawer.classList.remove('is-open');
      detailsDrawer.setAttribute('aria-hidden', 'true');
    }
    if (learnMoreBtn) {
      learnMoreBtn.setAttribute('aria-expanded', 'false');
      learnMoreBtn.textContent = learnMoreBtn.dataset.labelOpen || _t('common.learn_more');
    }

    if (detailOval) {
      detailOval.replaceChildren();
      detailOval.classList.toggle('is-placeholder', ev.portrait_kind === 'placeholder');
      if (isSafeHref(ev.portrait_url)) {
        const img = document.createElement('img');
        img.src = ev.portrait_url;
        img.alt = ev.portrait_subject || ev.title || '';
        img.width = 320;
        img.height = 180;
        img.decoding = 'async';
        img.style.objectPosition = ev.portrait_position || '50% 25%';
        detailOval.appendChild(img);
      } else {
        detailOval.appendChild(makePlaceholderMat(ev.monogram));
      }
    }

    if (detailAuth) detailAuth.textContent = ev.portrait_auth || '';
    if (detailDate) detailDate.textContent = ev.date_display || String(ev.year);
    if (detailCert) {
      detailCert.textContent = ev.is_approx
        ? `${_t('chronicles.approx_badge')} · ${ev.certainty_level || ''}`.trim()
        : (ev.certainty_level || _t('chronicles.confirmed_badge'));
    }
    if (detailEra) detailEra.textContent = ev.period_name || '';
    if (detailTitle) detailTitle.textContent = ev.title || '';

    if (detailSubject) {
      const parts = [];
      if (ev.portrait_kind === 'portrait' && ev.portrait_subject) {
        parts.push(ev.portrait_subject);
      }
      if (ev.location_name) parts.push(ev.location_name);
      detailSubject.textContent = parts.join(' · ');
    }
    if (detailSummary) detailSummary.textContent = ev.summary || '';

    if (dossierLink) {
      if (isSafeHref(ev.learn_more_url)) {
        dossierLink.href = ev.learn_more_url;
        dossierLink.hidden = false;
      } else {
        dossierLink.hidden = true;
      }
    }

    // Drawer deep content
    if (drawerExp) drawerExp.textContent = ev.detailed_description || ev.summary || '';

    if (drawerSigWrap && drawerSig) {
      if (ev.significance) {
        drawerSig.textContent = ev.significance;
        drawerSigWrap.hidden = false;
      } else {
        drawerSigWrap.hidden = true;
      }
    }

    if (drawerSrcWrap && drawerSrc) {
      drawerSrc.replaceChildren();
      const refs = Array.isArray(ev.references) ? ev.references : [];
      refs.forEach((r) => {
        if (!r || (!r.title && !r.citation)) return;
        const li = document.createElement('li');
        li.textContent = [r.title, r.citation].filter(Boolean).join(' — ');
        drawerSrc.appendChild(li);
      });
      drawerSrcWrap.hidden = drawerSrc.children.length === 0;
    }

    if (drawerPeopleWrap && drawerPeople) {
      drawerPeople.replaceChildren();
      if (ev.warrior && isSafeHref(ev.warrior.url)) {
        const a = document.createElement('a');
        a.href = ev.warrior.url;
        a.className = 'related-chip';
        a.textContent = `${ev.warrior.name} →`;
        drawerPeople.appendChild(a);
      }
      drawerPeopleWrap.hidden = drawerPeople.children.length === 0;
    }

    if (drawerPlacesWrap && drawerPlaces) {
      drawerPlaces.replaceChildren();
      if (ev.fort && isSafeHref(ev.fort.url)) {
        const a = document.createElement('a');
        a.href = ev.fort.url;
        a.className = 'related-chip';
        a.textContent = `${_t('timeline.fort')} ${ev.fort.name} →`;
        drawerPlaces.appendChild(a);
      }
      if (ev.battle && isSafeHref(ev.battle.url)) {
        const a = document.createElement('a');
        a.href = ev.battle.url;
        a.className = 'related-chip';
        a.textContent = `${_t('timeline.campaign')} ${ev.battle.name} →`;
        drawerPlaces.appendChild(a);
      }
      drawerPlacesWrap.hidden = drawerPlaces.children.length === 0;
    }

    if (drawerGalleryWrap && drawerGallery) {
      drawerGallery.replaceChildren();
      const gallery = Array.isArray(ev.gallery) ? ev.gallery : [];
      gallery.forEach((g) => {
        if (!g || !isSafeHref(g.url)) return;
        const fig = document.createElement('figure');
        fig.className = 'rs-gallery-item';
        const frame = document.createElement('span');
        frame.className = 'rs-media-frame rs-gallery-media-frame';
        const img = document.createElement('img');
        img.src = g.url;
        img.alt = g.caption || '';
        img.width = 320;
        img.height = 180;
        img.loading = 'lazy';
        img.decoding = 'async';
        img.style.objectPosition = g.object_position || '50% 25%';
        frame.appendChild(img);
        fig.appendChild(frame);

        const cap = document.createElement('figcaption');
        const span = document.createElement('span');
        span.textContent = g.caption || '';
        cap.appendChild(span);
        if (g.attribution) {
          const small = document.createElement('small');
          small.textContent = g.attribution;
          cap.appendChild(small);
        }
        fig.appendChild(cap);
        drawerGallery.appendChild(fig);
      });
      drawerGalleryWrap.hidden = drawerGallery.children.length === 0;
    }

    if (detailOverview) {
      requestAnimationFrame(() => {
        detailOverview.classList.remove('is-swapping');
      });
    }
  }

  function selectIndex(idx, shouldCenter = true, smooth = true) {
    if (idx < 0 || idx >= events.length) return;
    activeIndex = idx;
    const ev = events[idx];
    _rsSelectedEventId = ev.id;

    eventEls.forEach((el, i) => {
      const active = i === idx;
      el.classList.toggle('is-selected', active);
      const markerBtn = el.querySelector('.rs-marker');
      if (markerBtn) markerBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });

    eraBtns.forEach((btn) => {
      const act = btn.dataset.rsEra === ev.period_slug;
      btn.classList.toggle('is-active', act);
      btn.setAttribute('aria-selected', act ? 'true' : 'false');
    });

    if (activeEraLabel) {
      activeEraLabel.textContent = ev.period_full || ev.period_name || '';
    }
    if (progressCount) {
      progressCount.textContent = _t('scroll.progress_label', { current: idx + 1, total: events.length });
    }
    if (progressFill) {
      const pct = events.length > 1 ? (idx / (events.length - 1)) * 100 : 100;
      progressFill.style.width = `${pct.toFixed(1)}%`;
    }

    prevBtns.forEach((b) => { b.disabled = idx <= 0; });
    nextBtns.forEach((b) => { b.disabled = idx >= events.length - 1; });

    updateProgressCurve();
    updateDetailPanel(ev);

    if (shouldCenter) {
      if (mobileMq.matches && eventEls[idx]) {
        eventEls[idx].scrollIntoView({ behavior: smooth && !reducedMotion ? 'smooth' : 'auto', block: 'center' });
      } else {
        centerEvent(idx, smooth);
      }
    }
  }

  // Click listeners on markers and portraits
  let dragMoved = false;
  track.querySelectorAll('[data-select-event]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      if (dragMoved) {
        e.preventDefault();
        return;
      }
      const evId = btn.dataset.selectEvent;
      const idx = events.findIndex((item) => String(item.id) === String(evId));
      if (idx >= 0) selectIndex(idx, !mobileMq.matches, true);
    });
  });

  // Era indicator jumps straight to that era's opening event
  eraBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const firstId = btn.dataset.firstEvent;
      const eraSlug = btn.dataset.rsEra;
      let idx = -1;
      if (firstId) {
        idx = events.findIndex((item) => String(item.id) === String(firstId));
      }
      if (idx < 0 && eraSlug) {
        idx = events.findIndex((item) => item.period_slug === eraSlug);
      }
      if (idx >= 0) selectIndex(idx, true, true);
    });
  });

  // Prev / Next buttons
  prevBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      if (activeIndex > 0) selectIndex(activeIndex - 1, true, true);
    });
  });
  nextBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      if (activeIndex < events.length - 1) selectIndex(activeIndex + 1, true, true);
    });
  });

  // Keyboard arrow navigation
  _rsKeyHandler = (e) => {
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || (e.target && e.target.isContentEditable)) {
      return;
    }
    if (e.key === 'ArrowLeft' && activeIndex > 0) {
      e.preventDefault();
      selectIndex(activeIndex - 1, true, true);
    } else if (e.key === 'ArrowRight' && activeIndex < events.length - 1) {
      e.preventDefault();
      selectIndex(activeIndex + 1, true, true);
    }
  };
  document.addEventListener('keydown', _rsKeyHandler);

  // Drag-to-explore (mouse pointer drag)
  let isPointerDown = false;
  let startX = 0;
  let startScrollLeft = 0;

  viewport.addEventListener('pointerdown', (e) => {
    if (mobileMq.matches || e.pointerType !== 'mouse' || e.button !== 0) return;
    isPointerDown = true;
    dragMoved = false;
    startX = e.clientX;
    startScrollLeft = viewport.scrollLeft;
    viewport.classList.add('is-dragging');
  });

  window.addEventListener('pointermove', (e) => {
    if (!isPointerDown) return;
    const dx = e.clientX - startX;
    if (Math.abs(dx) > 6) dragMoved = true;
    if (dragMoved) {
      viewport.scrollLeft = startScrollLeft - dx;
    }
  });

  window.addEventListener('pointerup', () => {
    if (!isPointerDown) return;
    isPointerDown = false;
    viewport.classList.remove('is-dragging');
    setTimeout(() => { dragMoved = false; }, 60);
  });

  // Mouse wheel vertical -> smooth horizontal scrolling inside the scroll canvas
  viewport.addEventListener('wheel', (e) => {
    if (mobileMq.matches) return;
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX) && Math.abs(e.deltaY) > 4) {
      const canScrollLeft = viewport.scrollLeft > 0;
      const canScrollRight = viewport.scrollLeft < viewport.scrollWidth - viewport.clientWidth - 1;
      if ((e.deltaY < 0 && canScrollLeft) || (e.deltaY > 0 && canScrollRight)) {
        e.preventDefault();
        viewport.scrollLeft += e.deltaY * 1.15;
      }
    }
  }, { passive: false });

  // Resize listener to keep SVG curve locked through all markers
  let resizeTimer = null;
  _rsResizeHandler = () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      layoutCurve();
      if (!mobileMq.matches) centerEvent(activeIndex, false);
    }, 100);
  };
  window.addEventListener('resize', _rsResizeHandler);

  // Initial mount: layout curve, select default Maharaja centerpiece & center immediately
  layoutCurve();
  selectIndex(activeIndex, !mobileMq.matches, false);
}

document.addEventListener('DOMContentLoaded', initRoyalScrollTimeline);
document.addEventListener('ma:content-swapped', initRoyalScrollTimeline);
