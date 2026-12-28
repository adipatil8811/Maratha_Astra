let glbModPromise = null;
function loadGlbModule() {
  if (!glbModPromise) {
    glbModPromise = import('./glb_viewer.js');
  }
  return glbModPromise;
}

function getLoadedGLBViewer(el) {
  if (!el) return null;
  return loadGlbModule().then((m) => m.getGLBViewer(el));
}

const _t = (key, vars = null) => (typeof window.tJs === 'function' ? window.tJs(key, vars) : key);

let _globalListenersBound = false;
let _lastFocusedTrigger = null;

function setNavOpen(isOpen) {
  const navToggle = document.querySelector('[data-nav-toggle]');
  const navLinks = document.querySelector('[data-nav-links]');
  if (!navToggle || !navLinks) return;
  navLinks.classList.toggle('open', isOpen);
  navToggle.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
  if (!isOpen) {
    navLinks.querySelectorAll('.nav-item-dropdown.is-open').forEach((dd) => {
      dd.classList.remove('is-open');
      const btn = dd.querySelector('[data-submenu-toggle]');
      if (btn) btn.setAttribute('aria-expanded', 'false');
    });
  }
}

function getFocusableIn(root) {
  return Array.from(
    root.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  ).filter((el) => el.offsetParent !== null || el === document.activeElement);
}

function openAccessibleModal(modalEl, focusTarget, triggerEl) {
  if (!modalEl) return;
  _lastFocusedTrigger = triggerEl || document.activeElement;
  modalEl.classList.add('is-open');
  modalEl.setAttribute('aria-hidden', 'false');
  setTimeout(() => {
    if (focusTarget) focusTarget.focus();
  }, 30);
}

function disposeWeapon3DContainer(root) {
  if (!root) return;
  if (root.querySelector('[data-glb-viewer]')) {
    loadGlbModule()
      .then((mod) => mod.disposeAllGLBViewers(root))
      .catch(() => {});
  }
  root.querySelectorAll('iframe.sketchfab-iframe').forEach((iframe) => {
    try {
      iframe.src = 'about:blank';
    } catch (_) {}
    iframe.remove();
  });
}

function closeAccessibleModal(modalEl) {
  if (!modalEl || !modalEl.classList.contains('is-open')) return;
  modalEl.classList.remove('is-open');
  modalEl.setAttribute('aria-hidden', 'true');
  const modalImg = modalEl.querySelector('#modal-photo-img');
  if (modalImg) modalImg.removeAttribute('src');
  if (modalEl.id === 'weapon-3d-modal') {
    const host = modalEl.querySelector('#weapon-3d-stage-host');
    disposeWeapon3DContainer(host);
    if (host) host.replaceChildren();
  }
  if (_lastFocusedTrigger && typeof _lastFocusedTrigger.focus === 'function') {
    _lastFocusedTrigger.focus();
    _lastFocusedTrigger = null;
  }
}

function openPhotoModal(src, title, attribution, triggerEl) {
  const activeModal = document.getElementById('photo-modal');
  if (!activeModal || !src) return;
  const isSafe =
    (src.startsWith('/') && !src.startsWith('//')) ||
    src.startsWith('https://') ||
    src.startsWith('http://');
  if (!isSafe) return;
  activeModal.querySelector('#modal-photo-title').textContent = title || _t('modal.photo_title');
  const img = activeModal.querySelector('#modal-photo-img');
  img.src = src;
  img.alt = title || _t('modal.photo_title');
  activeModal.querySelector('#modal-photo-attribution').textContent = attribution || '';
  const closeBtn = activeModal.querySelector('[data-close-modal]');
  openAccessibleModal(activeModal, closeBtn, triggerEl);
}

/**
 * Coordinates interactive exhibition controls across museum pages:
 * - Mobile drawer navigation + keyboard dropdown submenus
 * - Global archival search & photo lightbox modals with focus trap/restoration
 * - Graceful archival image error fallback
 * - On-demand Three.js local GLB loading & Sketchfab dual-engine controls
 */
function initMuseumUI() {
  // Independent Show More / Show Less controls for homepage collection sections
  document.querySelectorAll('[data-expand-section]').forEach((section) => {
    const limit = Math.max(1, parseInt(section.dataset.initialLimit || '4', 10));
    const cards = Array.from(section.querySelectorAll('[data-expand-card]'));
    const toggleBtn = section.querySelector('[data-expand-toggle]');
    const countMeta = section.querySelector('[data-expand-count]');
    const itemNoun = section.dataset.itemNoun || 'entries';
    if (!toggleBtn || cards.length <= limit) return;

    let isExpanded = false;

    const renderExpandState = (animateReveal) => {
      cards.forEach((card, idx) => {
        if (idx < limit) {
          card.classList.remove('is-expand-hidden', 'is-expand-revealing');
          card.removeAttribute('aria-hidden');
          return;
        }
        if (isExpanded) {
          card.classList.remove('is-expand-hidden');
          card.removeAttribute('aria-hidden');
          if (animateReveal) {
            card.classList.add('is-expand-revealing');
          }
        } else {
          card.classList.add('is-expand-hidden');
          card.classList.remove('is-expand-revealing');
          card.setAttribute('aria-hidden', 'true');
        }
      });

      const remaining = cards.length - limit;
      toggleBtn.setAttribute('aria-expanded', isExpanded ? 'true' : 'false');
      toggleBtn.textContent = isExpanded
        ? _t('common.show_less')
        : _t('common.show_more', { count: remaining });
      if (countMeta) {
        countMeta.textContent = isExpanded
          ? _t('common.showing_all', { total: cards.length, noun: itemNoun })
          : _t('common.showing_partial', { limit, total: cards.length, noun: itemNoun });
      }
    };

    toggleBtn.addEventListener('click', () => {
      isExpanded = !isExpanded;
      renderExpandState(isExpanded);
      if (!isExpanded) {
        const rect = toggleBtn.getBoundingClientRect();
        if (rect.top < 80 || rect.top > window.innerHeight) {
          section.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
    });

    renderExpandState(false);
  });

  // Global Collapsible Filter Systems across catalogues
  document.querySelectorAll('[data-filter-system]').forEach((sys) => {
    const toggleBtn = sys.querySelector('[data-filter-toggle]');
    const drawer = sys.querySelector('[data-filter-drawer]');
    if (!toggleBtn || !drawer) return;

    const filterKey = sys.dataset.filterKey || window.location.pathname;
    const storageKey = `ma_filter_open:${filterKey}`;
    const hasQueryParams = Boolean(window.location.search && window.location.search !== '?');

    const applyDrawerState = (open, skipAnim = false) => {
      if (skipAnim) {
        drawer.classList.add('no-anim');
      }
      drawer.classList.toggle('is-open', open);
      drawer.setAttribute('aria-hidden', open ? 'false' : 'true');
      toggleBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      if (skipAnim) {
        requestAnimationFrame(() => drawer.classList.remove('no-anim'));
      }
    };

    // Hide by default unless user explicitly kept it open while filtering via GET params
    let shouldOpen = false;
    try {
      if (hasQueryParams && sessionStorage.getItem(storageKey) === '1') {
        shouldOpen = true;
      } else if (!hasQueryParams) {
        sessionStorage.removeItem(storageKey);
      }
    } catch (_) {
      shouldOpen = false;
    }
    applyDrawerState(shouldOpen, true);

    toggleBtn.addEventListener('click', () => {
      const nextOpen = !drawer.classList.contains('is-open');
      applyDrawerState(nextOpen, false);
      try {
        sessionStorage.setItem(storageKey, nextOpen ? '1' : '0');
      } catch (_) {}
    });

    const clearBtn = sys.querySelector('[data-clear-filters]');
    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        try {
          sessionStorage.removeItem(storageKey);
        } catch (_) {}
      });
    }
  });

  // Mobile navigation drawer + accessible submenu toggles
  const navToggle = document.querySelector('[data-nav-toggle]');
  const navLinks = document.querySelector('[data-nav-links]');

  if (navToggle && navLinks) {
    navToggle.addEventListener('click', () => {
      setNavOpen(!navLinks.classList.contains('open'));
    });

    navLinks.querySelectorAll('[data-submenu-toggle]').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        const dropdown = btn.closest('.nav-item-dropdown');
        if (!dropdown) return;
        const willOpen = !dropdown.classList.contains('is-open');
        navLinks.querySelectorAll('.nav-item-dropdown.is-open').forEach((other) => {
          if (other !== dropdown) {
            other.classList.remove('is-open');
            const otherBtn = other.querySelector('[data-submenu-toggle]');
            if (otherBtn) otherBtn.setAttribute('aria-expanded', 'false');
          }
        });
        dropdown.classList.toggle('is-open', willOpen);
        btn.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      });
    });

    navLinks.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => {
        setNavOpen(false);
      });
    });
  }

  // Layout switcher on /models
  const exhibitionList = document.getElementById('exhibition-list');
  const layoutButtons = document.querySelectorAll('[data-layout-mode]');
  if (exhibitionList && layoutButtons.length) {
    layoutButtons.forEach((btn) => {
      btn.addEventListener('click', () => {
        layoutButtons.forEach((b) => {
          b.classList.remove('active');
          b.setAttribute('aria-pressed', 'false');
        });
        btn.classList.add('active');
        btn.setAttribute('aria-pressed', 'true');
        if (btn.dataset.layoutMode === 'grid') {
          exhibitionList.classList.add('grid-mode');
        } else {
          exhibitionList.classList.remove('grid-mode');
        }
        window.dispatchEvent(new Event('resize'));
      });
    });
  }

  // Mount Three.js viewers only when present in the page
  if (document.querySelector('[data-glb-viewer]')) {
    loadGlbModule().then((mod) => mod.mountAllGLBViewers(document));
  }

  // Sketchfab iframe loading states
  document.querySelectorAll('.viewer-stage').forEach((stage) => {
    attachIframeLoader(stage);
  });

  // Delegate viewer toolbar interactions (bind once globally)
  if (!_globalListenersBound) {
    document.addEventListener('click', async (event) => {
    const btn = event.target.closest('[data-action]');
    if (!btn) return;

    const action = btn.dataset.action;
    const shell = btn.closest('.viewer-shell, .detail-viewer-box');
    const stage = shell ? shell.querySelector('.viewer-stage') : null;

    if (action === 'fullscreen' && (shell || stage)) {
      const fsTarget = shell && shell.classList.contains('viewer-shell') ? shell : stage;
      if (!fsTarget) return;
      const activeFs = document.fullscreenElement || document.webkitFullscreenElement;
      if (activeFs === fsTarget || activeFs === stage) {
        if (document.exitFullscreen) document.exitFullscreen();
        else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
      } else if (fsTarget.requestFullscreen) {
        fsTarget.requestFullscreen();
      } else if (fsTarget.webkitRequestFullscreen) {
        fsTarget.webkitRequestFullscreen();
      }
      return;
    }

    if (action === 'reset-camera' && stage) {
      const glbEl = stage.querySelector('[data-glb-viewer]');
      if (glbEl) {
        const viewer = await getLoadedGLBViewer(glbEl);
        if (viewer) viewer.resetCamera();
        return;
      }
      const iframe = stage.querySelector('iframe.sketchfab-iframe');
      if (iframe) {
        const loading = stage.querySelector('.viewer-loading');
        if (loading) loading.classList.remove('is-ready');
        const currentSrc = iframe.getAttribute('src');
        iframe.setAttribute('src', currentSrc);
      }
      return;
    }

    if (action === 'toggle-rotate' && stage) {
      const glbEl = stage.querySelector('[data-glb-viewer]');
      const viewer = await getLoadedGLBViewer(glbEl);
      if (viewer) {
        const active = viewer.toggleAutoRotate();
        btn.classList.toggle('active', active);
      }
      return;
    }

    if (action === 'zoom-in' && stage) {
      const glbEl = stage.querySelector('[data-glb-viewer]');
      const viewer = await getLoadedGLBViewer(glbEl);
      if (viewer) viewer.zoomStep(0.82);
      return;
    }

    if (action === 'zoom-out' && stage) {
      const glbEl = stage.querySelector('[data-glb-viewer]');
      const viewer = await getLoadedGLBViewer(glbEl);
      if (viewer) viewer.zoomStep(1.22);
      return;
    }

    if (action === 'toggle-wireframe' && stage) {
      const glbEl = stage.querySelector('[data-glb-viewer]');
      const viewer = await getLoadedGLBViewer(glbEl);
      if (viewer) {
        const wire = viewer.toggleWireframe();
        btn.classList.toggle('active', wire);
      }
      return;
    }

    if (action === 'switch-engine' && shell) {
      await switchEngine(shell, btn);
      return;
    }

    if (action === 'open-photo-modal') {
      openPhotoModal(btn.dataset.photoSrc, btn.dataset.photoTitle, btn.dataset.photoAttribution, btn);
    }
  });

  // Dedicated Individual Weapon 3D Viewer Modal trigger (by unique weapon ID)
  document.addEventListener('click', (event) => {
    const open3dBtn = event.target.closest('[data-open-weapon-3d]');
    if (!open3dBtn) return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) {
      return;
    }
    const rawId = open3dBtn.dataset.openWeapon3d;
    const weaponId = parseInt(rawId || '', 10);
    if (!weaponId || Number.isNaN(weaponId)) return;
    event.preventDefault();
    openWeapon3DViewerModal(weaponId, open3dBtn);
  });

  // Update fullscreen toggle button labels (including Safari prefix)
  const syncFullscreenButtons = () => {
    const activeFs = document.fullscreenElement || document.webkitFullscreenElement;
    document.querySelectorAll('[data-action="fullscreen"]').forEach((fsBtn) => {
      const shell = fsBtn.closest('.viewer-shell, .detail-viewer-box');
      const isActive =
        Boolean(activeFs) &&
        Boolean(shell && (activeFs === shell || shell.contains(activeFs)));
      fsBtn.classList.toggle('active', isActive);
      fsBtn.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    });
  };
  document.addEventListener('fullscreenchange', syncFullscreenButtons);
  document.addEventListener('webkitfullscreenchange', syncFullscreenButtons);
  }

  // Global Search Modal & Photo Modal wiring (re-runs after DOM swap)
  const modal = document.getElementById('photo-modal');
  if (modal) {
    modal.addEventListener('click', (e) => {
      if (e.target === modal || e.target.closest('[data-close-modal]')) {
        closeAccessibleModal(modal);
      }
    });
  }

  const weapon3dModal = document.getElementById('weapon-3d-modal');
  if (weapon3dModal && weapon3dModal.dataset.bound !== '1') {
    weapon3dModal.dataset.bound = '1';
    weapon3dModal.addEventListener('click', (e) => {
      if (e.target === weapon3dModal || e.target.closest('[data-close-weapon-3d]')) {
        closeAccessibleModal(weapon3dModal);
      }
    });
  }

  const searchModal = document.getElementById('search-modal');
  const searchInput = document.getElementById('global-search-input');
  const searchResults = document.getElementById('global-search-results');
  const openSearchBtn = document.querySelector('[data-open-search]');

  const renderSearchMessage = (msg) => {
    if (!searchResults) return;
    searchResults.replaceChildren();
    const box = document.createElement('div');
    box.className = 'search-status-msg';
    box.textContent = msg;
    searchResults.appendChild(box);
  };

  if (searchModal && searchInput && searchResults && openSearchBtn) {
    openSearchBtn.addEventListener('click', () => {
      setNavOpen(false);
      if (!searchInput.value.trim()) {
        renderSearchMessage(_t('search.prompt_min'));
      }
      openAccessibleModal(searchModal, searchInput, openSearchBtn);
    });

    searchModal.addEventListener('click', (e) => {
      if (e.target === searchModal || e.target.closest('[data-close-search]')) {
        closeAccessibleModal(searchModal);
      }
    });

    let debounceTimer = null;
    let activeController = null;
    searchInput.addEventListener('input', () => {
      clearTimeout(debounceTimer);
      if (activeController) {
        activeController.abort();
        activeController = null;
      }
      const q = searchInput.value.trim();
      if (!q) {
        renderSearchMessage(_t('search.prompt_min'));
        return;
      }
      renderSearchMessage(_t('search.searching'));
      debounceTimer = setTimeout(async () => {
        activeController = new AbortController();
        try {
          const resp = await fetch(`/api/search?q=${encodeURIComponent(q)}`, {
            signal: activeController.signal,
          });
          if (!resp.ok) {
            renderSearchMessage(_t('search.unavailable'));
            return;
          }
          const data = await resp.json();
          if (!data.results || !data.results.length) {
            renderSearchMessage(_t('search.no_results', { q }));
            return;
          }
          searchResults.replaceChildren();
          data.results.forEach((item) => {
            const rawUrl = typeof item.url === 'string' ? item.url : '';
            const safeUrl =
              (rawUrl.startsWith('/') && !rawUrl.startsWith('//')) ||
              rawUrl.startsWith('https://') ||
              rawUrl.startsWith('http://')
                ? rawUrl
                : '#';
            const card = document.createElement('a');
            card.href = safeUrl;
            card.className = 'search-result-card';

            const left = document.createElement('div');
            const titleEl = document.createElement('div');
            titleEl.className = 'search-result-title';
            titleEl.textContent = item.title || 'Museum Exhibit';
            left.appendChild(titleEl);
            if (item.subtitle) {
              const metaEl = document.createElement('div');
              metaEl.className = 'search-result-meta';
              metaEl.textContent = item.subtitle;
              left.appendChild(metaEl);
            }

            const badgeEl = document.createElement('span');
            badgeEl.className = 'search-result-type';
            badgeEl.textContent = item.type || 'Archive';

            card.appendChild(left);
            card.appendChild(badgeEl);
            card.addEventListener('click', () => closeAccessibleModal(searchModal));
            searchResults.appendChild(card);
          });
        } catch (err) {
          if (err && err.name === 'AbortError') return;
          renderSearchMessage(_t('search.network_error'));
        }
      }, 180);
    });
  }

  if (_globalListenersBound) return;
  _globalListenersBound = true;

  document.addEventListener('click', (e) => {
    const discToggle = e.target.closest('[data-disclosure-toggle]');
    if (discToggle) {
      const targetId = discToggle.dataset.disclosureToggle;
      const panel = targetId ? document.getElementById(targetId) : null;
      if (panel) {
        const nextOpen = !panel.classList.contains('is-open');
        panel.classList.toggle('is-open', nextOpen);
        panel.setAttribute('aria-hidden', nextOpen ? 'false' : 'true');
        discToggle.setAttribute('aria-expanded', nextOpen ? 'true' : 'false');
        const labelOpen = discToggle.dataset.labelOpen || _t('common.learn_more');
        const labelClose = discToggle.dataset.labelClose || _t('common.close_details');
        if (discToggle.dataset.keepLabel !== '1') {
          discToggle.textContent = nextOpen ? labelClose : labelOpen;
        }
      }
      return;
    }

    const discClose = e.target.closest('[data-disclosure-close]');
    if (discClose) {
      const targetId = discClose.dataset.disclosureClose;
      const panel = targetId ? document.getElementById(targetId) : null;
      if (panel) {
        panel.classList.remove('is-open');
        panel.setAttribute('aria-hidden', 'true');
        const trigger = document.querySelector(`[data-disclosure-toggle="${targetId}"]`);
        if (trigger) {
          trigger.setAttribute('aria-expanded', 'false');
          if (trigger.dataset.keepLabel !== '1') {
            trigger.textContent = trigger.dataset.labelOpen || _t('common.learn_more');
          }
          trigger.focus();
          const rect = trigger.getBoundingClientRect();
          if (rect.top < 64) {
            trigger.scrollIntoView({ behavior: 'smooth', block: 'center' });
          }
        }
      }
      return;
    }

    if (!e.target.closest('.site-nav')) {
      setNavOpen(false);
    }
  });

  window.addEventListener('resize', () => {
    const curNavLinks = document.querySelector('[data-nav-links]');
    if (window.innerWidth > 1080 && curNavLinks && curNavLinks.classList.contains('open')) {
      setNavOpen(false);
    }
  });

  document.addEventListener(
    'error',
    (e) => {
      const img = e.target;
      if (!(img instanceof HTMLImageElement)) return;
      if (img.classList.contains('leaflet-tile') || img.id === 'modal-photo-img') return;
      if (img.dataset.fallbackApplied) return;
      img.dataset.fallbackApplied = '1';
      const customFallback = img.dataset.fallbackSrc;
      if (customFallback && customFallback.startsWith('/') && !customFallback.startsWith('//')) {
        img.src = customFallback;
        const parentEl = img.parentElement;
        if (parentEl) parentEl.classList.add('is-fallback-visual');
        return;
      }
      img.style.display = 'none';
      const parent = img.parentElement;
      if (parent && !parent.querySelector('.media-fallback-box')) {
        parent.classList.add('is-broken-media');
        const fallback = document.createElement('div');
        fallback.className = 'media-fallback-box';
        const badge = document.createElement('span');
        badge.className = 'media-fallback-badge';
        badge.textContent = _t('common.visual_unavailable');
        const label = document.createElement('span');
        label.style.fontSize = '0.82rem';
        label.textContent = img.getAttribute('alt') || _t('common.preserved_record');
        fallback.appendChild(badge);
        fallback.appendChild(label);
        parent.appendChild(fallback);
      }
    },
    true
  );

  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement)) return;
    const confirmMsg = form.dataset.confirm;
    if (confirmMsg && !window.confirm(confirmMsg)) {
      e.preventDefault();
      return;
    }
    const method = (form.getAttribute('method') || 'get').toLowerCase();
    if (method === 'post' && !form.dataset.submitting) {
      form.dataset.submitting = '1';
      const submitBtn = form.querySelector('button[type="submit"], input[type="submit"]');
      setTimeout(() => {
        if (submitBtn && submitBtn instanceof HTMLButtonElement) {
          submitBtn.disabled = true;
          submitBtn.setAttribute('aria-busy', 'true');
          if (submitBtn.dataset.loadingText) {
            submitBtn.textContent = submitBtn.dataset.loadingText;
          }
        }
      }, 0);
      setTimeout(() => {
        delete form.dataset.submitting;
        if (submitBtn && submitBtn instanceof HTMLButtonElement) {
          submitBtn.disabled = false;
          submitBtn.removeAttribute('aria-busy');
        }
      }, 6000);
    }
  });

  document.addEventListener('keydown', (e) => {
    const activeModal = document.querySelector('.modal-backdrop.is-open');
    const curNavLinks = document.querySelector('[data-nav-links]');
    const curNavToggle = document.querySelector('[data-nav-toggle]');
    if (e.key === 'Escape') {
      if (activeModal) {
        closeAccessibleModal(activeModal);
        return;
      }
      if (curNavLinks && curNavLinks.classList.contains('open')) {
        curNavLinks.classList.remove('open');
        if (curNavToggle) {
          curNavToggle.setAttribute('aria-expanded', 'false');
          curNavToggle.focus();
        }
      }
      return;
    }

    if (e.key === 'Tab' && activeModal) {
      const focusables = getFocusableIn(activeModal);
      if (!focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  });
}

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initMuseumUI);
  } else {
    initMuseumUI();
  }
  document.addEventListener('ma:content-swapped', initMuseumUI);

function attachIframeLoader(stage) {
  const iframe = stage.querySelector('iframe.sketchfab-iframe');
  const loading = stage.querySelector('.viewer-loading');
  if (!iframe || !loading) return;

  const markReady = () => loading.classList.add('is-ready');
  iframe.addEventListener('load', markReady);
  // Safety fallback in case cross-origin embed delays onload signal
  setTimeout(markReady, 4500);
}

async function switchEngine(shell, btn) {
  const stage = shell.querySelector('.viewer-stage');
  if (!stage) return;

  const current = stage.dataset.activeMethod;
  const sketchfabUrl = stage.dataset.sketchfabUrl;
  const glbUrl = stage.dataset.glbUrl;
  const title = stage.dataset.title || '3D Artifact';
  const isGlbCurrent = current === 'local_glb' || current === 'ai_glb';
  const nextMethod = current === 'sketchfab' ? 'local_glb' : 'sketchfab';
  const isAiModel = stage.dataset.isAi === '1';

  if (nextMethod === 'local_glb' && !glbUrl) return;
  if (nextMethod === 'sketchfab' && !sketchfabUrl) return;

  // Clean up existing GLB renderer and remove it from WeakMap registry if switching away
  const oldGlb = stage.querySelector('[data-glb-viewer]');
  if (oldGlb) {
    const glbMod = await loadGlbModule();
    glbMod.disposeAllGLBViewers(stage);
  }

  const loadingWrap = document.createElement('div');
  loadingWrap.className = 'viewer-loading';
  const ring = document.createElement('div');
  ring.className = 'loader-ring';
  const loadingText = document.createElement('div');
  loadingText.className = 'viewer-loading-text';
  const prog = document.createElement('span');
  prog.className = 'viewer-progress';
  loadingText.appendChild(document.createTextNode(`${_t('viewer.init')} `));
  loadingText.appendChild(prog);
  loadingWrap.appendChild(ring);
  loadingWrap.appendChild(loadingText);
  stage.replaceChildren(loadingWrap);

  if (nextMethod === 'local_glb') {
    const glbDiv = document.createElement('div');
    glbDiv.className = 'glb-stage';
    glbDiv.dataset.glbViewer = '';
    glbDiv.dataset.modelUrl = glbUrl;
    glbDiv.dataset.title = title;
    stage.appendChild(glbDiv);

    const hint = document.createElement('div');
    hint.className = 'viewer-hint-pill';
    hint.textContent = _t('viewer.hint');
    stage.appendChild(hint);

    stage.dataset.activeMethod = isAiModel ? 'ai_glb' : 'local_glb';
    btn.textContent = _t('viewer.switch_to_sketchfab');
    toggleGlbControls(shell, true);
    const rotateBtn = shell.querySelector('[data-action="toggle-rotate"]');
    if (rotateBtn) {
      const reducedMotion =
        typeof window.matchMedia === 'function' &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      rotateBtn.classList.toggle('active', !reducedMotion);
    }
    const wireBtn = shell.querySelector('[data-action="toggle-wireframe"]');
    if (wireBtn) wireBtn.classList.remove('active');
    const glbMod = await loadGlbModule();
    glbMod.mountAllGLBViewers(stage);
  } else {
    const iframe = document.createElement('iframe');
    iframe.className = 'sketchfab-iframe';
    iframe.title = `${title} — Interactive 3D Model`;
    iframe.src = `${sketchfabUrl}?ui_theme=dark&ui_hint=2&dnt=1`;
    iframe.allow = 'autoplay; fullscreen; xr-spatial-tracking';
    iframe.allowFullscreen = true;
    stage.appendChild(iframe);

    stage.dataset.activeMethod = 'sketchfab';
    btn.textContent = isAiModel ? _t('viewer.switch_to_ai') : _t('viewer.switch_to_local');
    toggleGlbControls(shell, false);
    attachIframeLoader(stage);
  }

  const engineLabel = shell.querySelector('.engine-tag');
  if (engineLabel) {
    if (nextMethod === 'local_glb') {
      engineLabel.textContent = isAiModel ? _t('viewer.engine_ai') : _t('viewer.engine_local');
    } else {
      engineLabel.textContent = _t('viewer.engine_sketchfab');
    }
  }
}

function toggleGlbControls(shell, show) {
  shell.querySelectorAll('[data-glb-only]').forEach((el) => {
    el.style.display = show ? 'inline-flex' : 'none';
  });
}

function isSafeSameOriginOrHttpsUrl(rawUrl, allowHttp = false) {
  if (typeof rawUrl !== 'string' || !rawUrl.trim()) return false;
  if (rawUrl.startsWith('/') && !rawUrl.startsWith('//')) return true;
  if (rawUrl.startsWith('https://')) return true;
  return Boolean(allowHttp && rawUrl.startsWith('http://'));
}

let _weapon3dReqSeq = 0;

function makeToolButton(labelText, actionName, { active = false, glbOnly = false, ariaLabel = '' } = {}) {
  const b = document.createElement('button');
  b.type = 'button';
  b.className = active ? 'btn-tool active' : 'btn-tool';
  b.dataset.action = actionName;
  b.textContent = labelText;
  if (glbOnly) b.dataset.glbOnly = '';
  if (ariaLabel) b.setAttribute('aria-label', ariaLabel);
  return b;
}

function buildDedicatedViewerShell(spec) {
  const shell = document.createElement('div');
  shell.className = 'viewer-shell';
  const lbl = spec.labels || {};

  const method = spec.render_method || 'none';
  const isGlb = method === 'local_glb' || method === 'ai_glb';
  const glbUrl = isSafeSameOriginOrHttpsUrl(spec.glb_url) ? spec.glb_url : '';
  const sfUrl =
    typeof spec.sketchfab_embed_url === 'string' && spec.sketchfab_embed_url.startsWith('https://sketchfab.com/')
      ? spec.sketchfab_embed_url
      : '';

  if (method === 'none' || (isGlb && !glbUrl) || (method === 'sketchfab' && !sfUrl)) {
    if (isSafeSameOriginOrHttpsUrl(spec.primary_photo_url)) {
      const photoBox = document.createElement('div');
      photoBox.className = 'media-weapon-detail';
      const img = document.createElement('img');
      img.src = spec.primary_photo_url;
      img.alt = spec.name || '';
      photoBox.appendChild(img);
      shell.appendChild(photoBox);
    }
    const missingBox = document.createElement('div');
    missingBox.className = 'weapon-3d-missing-panel';
    const msgP = document.createElement('p');
    msgP.textContent = _t('viewer.missing_model_msg');
    missingBox.appendChild(msgP);
    shell.appendChild(missingBox);

    const toolbar = document.createElement('div');
    toolbar.className = 'viewer-toolbar';
    const leftAttr = document.createElement('span');
    leftAttr.className = 'attribution-line';
    leftAttr.textContent = spec.primary_photo_attribution || _t('modal.photo_title');
    const tag = document.createElement('span');
    tag.className = 'engine-tag';
    tag.textContent = lbl.engine_pending || _t('viewer.engine_pending');
    toolbar.appendChild(leftAttr);
    toolbar.appendChild(tag);
    shell.appendChild(toolbar);
    return shell;
  }

  const stage = document.createElement('div');
  stage.className = 'viewer-stage';
  stage.dataset.activeMethod = method;
  stage.dataset.sketchfabUrl = sfUrl;
  stage.dataset.glbUrl = glbUrl;
  stage.dataset.isAi = spec.is_ai_generated ? '1' : '0';
  stage.dataset.title = spec.name || '3D Artifact';

  const loading = document.createElement('div');
  loading.className = 'viewer-loading';
  const ring = document.createElement('div');
  ring.className = 'loader-ring';
  const lText = document.createElement('div');
  lText.className = 'viewer-loading-text';
  const prog = document.createElement('span');
  prog.className = 'viewer-progress';
  lText.appendChild(document.createTextNode(`${lbl.loading || _t('viewer.init')} `));
  lText.appendChild(prog);
  loading.appendChild(ring);
  loading.appendChild(lText);
  stage.appendChild(loading);

  if (isGlb) {
    const glbDiv = document.createElement('div');
    glbDiv.className = 'glb-stage';
    glbDiv.dataset.glbViewer = '';
    glbDiv.dataset.modelUrl = glbUrl;
    glbDiv.dataset.title = spec.name || '3D Artifact';
    stage.appendChild(glbDiv);

    if (method === 'ai_glb' && spec.is_ai_generated && spec.ai_badge_label) {
      const aiPill = document.createElement('div');
      aiPill.className = 'ai-disclaimer-pill';
      aiPill.textContent = spec.ai_badge_label;
      stage.appendChild(aiPill);
    }
    const hint = document.createElement('div');
    hint.className = 'viewer-hint-pill';
    hint.textContent = _t('viewer.hint');
    stage.appendChild(hint);
  } else if (method === 'sketchfab') {
    const iframe = document.createElement('iframe');
    iframe.className = 'sketchfab-iframe';
    iframe.title = `${spec.name || '3D Artifact'} — Interactive 3D Model`;
    iframe.src = `${sfUrl}?ui_theme=dark&ui_hint=2&dnt=1`;
    iframe.allow = 'autoplay; fullscreen; xr-spatial-tracking';
    iframe.allowFullscreen = true;
    stage.appendChild(iframe);
  }

  shell.appendChild(stage);

  const toolbar = document.createElement('div');
  toolbar.className = 'viewer-toolbar';
  const group = document.createElement('div');
  group.className = 'toolbar-group';

  const reducedMotion =
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  group.appendChild(makeToolButton(lbl.reset_camera || 'Reset Camera', 'reset-camera'));

  const rotateBtn = makeToolButton(lbl.auto_rotate || 'Auto-Rotate', 'toggle-rotate', {
    active: !reducedMotion,
    glbOnly: true,
  });
  const zoomInBtn = makeToolButton(lbl.zoom_in || '+ Zoom', 'zoom-in', {
    glbOnly: true,
    ariaLabel: lbl.zoom_in || '+ Zoom',
  });
  const zoomOutBtn = makeToolButton(lbl.zoom_out || '- Zoom', 'zoom-out', {
    glbOnly: true,
    ariaLabel: lbl.zoom_out || '- Zoom',
  });
  const wireBtn = makeToolButton(lbl.wireframe || 'Wireframe', 'toggle-wireframe', {
    glbOnly: true,
  });
  [rotateBtn, zoomInBtn, zoomOutBtn, wireBtn].forEach((b) => {
    if (!isGlb) b.style.display = 'none';
    group.appendChild(b);
  });

  const fsBtn = makeToolButton(lbl.fullscreen || 'Fullscreen', 'fullscreen');
  fsBtn.setAttribute('aria-pressed', 'false');
  group.appendChild(fsBtn);

  if (spec.has_dual_models && glbUrl && sfUrl) {
    let switchLabel = _t('viewer.switch_to_sketchfab');
    if (method === 'sketchfab') {
      switchLabel = spec.is_ai_generated ? _t('viewer.switch_to_ai') : _t('viewer.switch_to_local');
    }
    group.appendChild(makeToolButton(switchLabel, 'switch-engine'));
  }

  toolbar.appendChild(group);

  const engineTag = document.createElement('span');
  engineTag.className = 'engine-tag';
  if (method === 'ai_glb') engineTag.textContent = _t('viewer.engine_ai');
  else if (method === 'local_glb') engineTag.textContent = _t('viewer.engine_local');
  else engineTag.textContent = _t('viewer.engine_sketchfab');
  toolbar.appendChild(engineTag);

  shell.appendChild(toolbar);
  return shell;
}

async function openWeapon3DViewerModal(weaponId, triggerEl) {
  const modalEl = document.getElementById('weapon-3d-modal');
  const stageHost = document.getElementById('weapon-3d-stage-host');
  const titleEl = document.getElementById('weapon-3d-modal-title');
  const catEl = document.getElementById('weapon-3d-modal-category');
  const subEl = document.getElementById('weapon-3d-modal-subtitle');
  const metaWrap = document.getElementById('weapon-3d-meta');
  const descEl = document.getElementById('weapon-3d-desc');
  const specsEl = document.getElementById('weapon-3d-specs');
  const attrEl = document.getElementById('weapon-3d-attr');
  const detailLink = document.getElementById('weapon-3d-detail-link');
  const closeBtn = modalEl ? modalEl.querySelector('[data-close-weapon-3d]') : null;

  if (!modalEl || !stageHost || !titleEl) {
    if (triggerEl && triggerEl.href) window.location.href = triggerEl.href;
    return;
  }

  const reqId = ++_weapon3dReqSeq;

  // Dispose any prior Three.js viewer or Sketchfab iframe before loading the selected weapon
  if (stageHost.querySelector('[data-glb-viewer]')) {
    try {
      const glbMod = await loadGlbModule();
      glbMod.disposeAllGLBViewers(stageHost);
    } catch (_) {}
  }
  disposeWeapon3DContainer(stageHost);

  const loadingPlaceholder = document.createElement('div');
  loadingPlaceholder.className = 'viewer-shell';
  const stageWait = document.createElement('div');
  stageWait.className = 'viewer-stage';
  const loaderBox = document.createElement('div');
  loaderBox.className = 'viewer-loading';
  const ring = document.createElement('div');
  ring.className = 'loader-ring';
  const loadTxt = document.createElement('div');
  loadTxt.className = 'viewer-loading-text';
  loadTxt.textContent = _t('viewer.init');
  loaderBox.appendChild(ring);
  loaderBox.appendChild(loadTxt);
  stageWait.appendChild(loaderBox);
  loadingPlaceholder.appendChild(stageWait);
  stageHost.replaceChildren(loadingPlaceholder);

  titleEl.textContent = _t('viewer.init');
  if (catEl) catEl.textContent = '';
  if (subEl) {
    subEl.textContent = '';
    subEl.hidden = true;
  }
  if (metaWrap) metaWrap.hidden = true;
  if (detailLink && triggerEl && triggerEl.dataset.weaponSlug) {
    detailLink.href = `/artifacts/${encodeURIComponent(triggerEl.dataset.weaponSlug)}`;
  }

  openAccessibleModal(modalEl, closeBtn, triggerEl);

  try {
    const resp = await fetch(`/api/artifacts/${encodeURIComponent(String(weaponId))}/3d`, {
      headers: { Accept: 'application/json' },
      cache: 'no-store',
    });
    if (reqId !== _weapon3dReqSeq || !modalEl.classList.contains('is-open')) return;
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const spec = await resp.json();
    if (reqId !== _weapon3dReqSeq || !modalEl.classList.contains('is-open')) return;

    titleEl.textContent = spec.name || '';
    if (catEl) {
      catEl.textContent = [spec.origin_classification, spec.category].filter(Boolean).join(' · ');
    }
    if (subEl) {
      subEl.textContent = spec.subtitle || '';
      subEl.hidden = !spec.subtitle;
    }
    if (detailLink && isSafeSameOriginOrHttpsUrl(spec.detail_url)) {
      detailLink.href = spec.detail_url;
    }

    const shell = buildDedicatedViewerShell(spec);
    stageHost.replaceChildren(shell);

    if (metaWrap) {
      const lbl = spec.labels || {};
      if (descEl) descEl.textContent = spec.short_description || '';
      if (specsEl) {
        specsEl.replaceChildren();
        [
          [lbl.spec_era || 'Era', spec.era],
          [lbl.spec_materials || 'Materials', spec.materials],
          [lbl.spec_dimensions || 'Dimensions', spec.dimensions],
        ].forEach(([lText, val]) => {
          if (!val) return;
          const chip = document.createElement('span');
          chip.className = 'weapon-3d-spec-chip';
          const b = document.createElement('strong');
          b.textContent = `${lText}: `;
          chip.appendChild(b);
          chip.appendChild(document.createTextNode(val));
          specsEl.appendChild(chip);
        });
      }
      if (attrEl) {
        attrEl.replaceChildren();
        const attrTxt = [
          spec.model_attribution || '',
          spec.model_license ? `${lbl.license || 'License:'} ${spec.model_license}` : '',
        ]
          .filter(Boolean)
          .join(' · ');
        if (attrTxt) attrEl.appendChild(document.createTextNode(attrTxt));
        if (isSafeSameOriginOrHttpsUrl(spec.model_source_url, true)) {
          attrEl.appendChild(document.createTextNode(' · '));
          const extA = document.createElement('a');
          extA.href = spec.model_source_url;
          extA.target = '_blank';
          extA.rel = 'noopener noreferrer';
          extA.textContent = `${lbl.source || 'Source'} ↗`;
          attrEl.appendChild(extA);
        }
      }
      metaWrap.hidden = false;
    }

    const newStage = shell.querySelector('.viewer-stage');
    if (newStage) {
      attachIframeLoader(newStage);
      if (newStage.querySelector('[data-glb-viewer]')) {
        const glbMod = await loadGlbModule();
        if (reqId === _weapon3dReqSeq && modalEl.classList.contains('is-open')) {
          requestAnimationFrame(() => {
            glbMod.mountAllGLBViewers(shell);
          });
        }
      }
    }
  } catch (_) {
    if (reqId !== _weapon3dReqSeq || !modalEl.classList.contains('is-open')) return;
    const errBox = document.createElement('div');
    errBox.className = 'weapon-3d-missing-panel';
    const p = document.createElement('p');
    p.textContent = _t('viewer.fetch_error');
    errBox.appendChild(p);
    stageHost.replaceChildren(errBox);
  }
}

// Note: openPhotoModal is scoped inside DOMContentLoaded above to access modal focus management
