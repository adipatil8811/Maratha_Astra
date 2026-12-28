/**
 * Bilingual English / Marathi (मराठी) runtime controller for MARATHA ASTRA.
 * - Reads initial bundle from #ma-i18n-bundle (strict CSP, zero inline JS).
 * - Persists choice in localStorage ('ma_lang') + server session/cookie via POST /api/language.
 * - Performs seamless in-place DOM swap without full page reload.
 */

function loadBundleFromDom() {
  const el = document.getElementById('ma-i18n-bundle');
  if (!el) return {};
  try {
    return JSON.parse(el.textContent || '{}');
  } catch (_) {
    return {};
  }
}

window.MA_I18N = loadBundleFromDom();
window.MA_LANG = document.documentElement.lang === 'mr' ? 'mr' : 'en';

window.tJs = function tJs(key, vars = null) {
  const dict = window.MA_I18N || {};
  let text = Object.prototype.hasOwnProperty.call(dict, key) ? dict[key] : key;
  if (vars && typeof vars === 'object') {
    Object.entries(vars).forEach(([k, v]) => {
      text = text.replaceAll(`{${k}}`, String(v));
    });
  }
  return text;
};

function updateToggleButtons(lang) {
  document.querySelectorAll('[data-lang-btn]').forEach((btn) => {
    const active = btn.dataset.langBtn === lang;
    btn.classList.toggle('is-active', active);
    btn.setAttribute('aria-pressed', active ? 'true' : 'false');
  });
}

let isSwitching = false;

async function switchLanguage(targetLang) {
  const lang = targetLang === 'mr' ? 'mr' : 'en';
  if (isSwitching) return;
  isSwitching = true;

  try {
    try {
      localStorage.setItem('ma_lang', lang);
    } catch (_) {}
    const secureAttr = window.location.protocol === 'https:' ? '; Secure' : '';
    document.cookie = `ma_lang=${lang}; path=/; max-age=31536000; SameSite=Lax${secureAttr}`;

    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

    const langResp = await fetch('/api/language', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(csrfToken ? { 'X-CSRFToken': csrfToken } : {}),
      },
      body: JSON.stringify({ lang }),
    });
    if (!langResp.ok) {
      const nextUrl = new URL(window.location.href);
      nextUrl.searchParams.set('lang', lang);
      window.location.href = nextUrl.toString();
      return;
    }

    const pageResp = await fetch(window.location.href, {
      headers: { 'X-Requested-With': 'ma-lang-swap' },
      cache: 'no-store',
    });
    if (!pageResp.ok) {
      window.location.reload();
      return;
    }

    const html = await pageResp.text();
    const doc = new DOMParser().parseFromString(html, 'text/html');

    document.title = doc.title;

    const pairs = [
      ['#ma-i18n-bundle', '#ma-i18n-bundle'],
      ['.site-nav', '.site-nav'],
      ['#main-content', '#main-content'],
      ['.site-footer', '.site-footer'],
      ['#photo-modal', '#photo-modal'],
      ['#weapon-3d-modal', '#weapon-3d-modal'],
      ['#search-modal', '#search-modal'],
    ];

    // Dispose active Three.js WebGL contexts & iframes before swapping DOM
    if (document.querySelector('[data-glb-viewer]')) {
      try {
        const mod = await import('./glb_viewer.js');
        mod.disposeAllGLBViewers(document);
      } catch (_) {}
    }
    document.querySelectorAll('iframe.sketchfab-iframe').forEach((fr) => {
      try { fr.src = 'about:blank'; } catch (_) {}
    });

    // Preserve scroll position & active Chronicles chapter across language swaps
    const savedScrollY = window.scrollY;
    const savedChapterEl = document.querySelector('.chronicle-chapter.is-in-view');
    const savedChapterId = savedChapterEl ? savedChapterEl.id : '';

    pairs.forEach(([sel]) => {
      const cur = document.querySelector(sel);
      const nxt = doc.querySelector(sel);
      if (cur && nxt) {
        cur.replaceWith(nxt);
      }
    });

    window.MA_I18N = loadBundleFromDom();
    document.documentElement.lang = lang;
    window.MA_LANG = lang;
    updateToggleButtons(lang);

    // Re-bind global and page-specific interactive controllers
    document.dispatchEvent(new CustomEvent('ma:content-swapped', { detail: { lang } }));

    // Restore exact reading position after DOM re-hydration
    requestAnimationFrame(() => {
      if (savedChapterId && savedScrollY > 200) {
        const nextChapter = document.getElementById(savedChapterId);
        if (nextChapter) {
          nextChapter.scrollIntoView({ behavior: 'auto', block: 'start' });
          return;
        }
      }
      window.scrollTo({ top: savedScrollY, behavior: 'auto' });
    });
  } catch (_) {
    window.location.reload();
  } finally {
    isSwitching = false;
  }
}

document.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-lang-btn]');
  if (!btn) return;
  const chosen = btn.dataset.langBtn;
  if (chosen && chosen !== window.MA_LANG) {
    switchLanguage(chosen);
  }
});

document.addEventListener('DOMContentLoaded', () => {
  updateToggleButtons(window.MA_LANG);
  let stored = null;
  try {
    stored = localStorage.getItem('ma_lang');
  } catch (_) {}
  if ((stored === 'mr' || stored === 'en') && stored !== window.MA_LANG) {
    switchLanguage(stored);
  }
});
