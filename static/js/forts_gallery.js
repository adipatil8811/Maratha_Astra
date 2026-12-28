/**
 * Progressive "Load More" gallery loader for the Maharashtra Forts Collection (/forts).
 * Safely builds DOM nodes using textContent and fetches pre-localized JSON batches from /api/forts.
 */
function initFortsGallery() {
  const grid = document.getElementById('forts-gallery-grid');
  const loadBtn = document.getElementById('forts-load-more-btn');
  const metaEl = document.getElementById('forts-showing-meta');
  if (!grid || !loadBtn || loadBtn.dataset.bound === '1') return;

  loadBtn.dataset.bound = '1';
  const _t = (key, vars = null) => (typeof window.tJs === 'function' ? window.tJs(key, vars) : key);

  let shown = parseInt(grid.dataset.shown || '0', 10) || grid.children.length;
  const pageSize = Math.max(1, parseInt(grid.dataset.pageSize || '24', 10));
  const apiUrl = grid.dataset.apiUrl || '/api/forts';
  let isLoading = false;

  const appendCard = (item, exploreLabel, fallbackCaption) => {
    const article = document.createElement('article');
    article.className = 'artifact-tile fort-card';

    const media = document.createElement('div');
    media.className = 'artifact-tile-media media-fort fort-card-media';
    if (item.is_fallback) {
      media.classList.add('is-fallback-visual');
    }

    const img = document.createElement('img');
    img.src = item.photo_url;
    img.dataset.fallbackSrc = item.fallback_url || '/static/assets/forts/fort-fallback.svg';
    img.alt = item.name || '';
    img.width = 400;
    img.height = 300;
    img.loading = 'lazy';
    img.decoding = 'async';
    media.appendChild(img);

    if (item.is_fallback && fallbackCaption) {
      const tag = document.createElement('span');
      tag.className = 'fort-fallback-tag';
      tag.textContent = fallbackCaption;
      media.appendChild(tag);
    }

    const body = document.createElement('div');
    body.className = 'artifact-tile-body artifact-tile-body--minimal fort-card-body';

    if (item.fort_type_label) {
      const kicker = document.createElement('span');
      kicker.className = 'card-kicker';
      kicker.textContent = item.fort_type_label;
      body.appendChild(kicker);
    }

    const h3 = document.createElement('h3');
    h3.textContent = item.name || '';
    body.appendChild(h3);

    if (item.district_label) {
      const locP = document.createElement('p');
      locP.className = 'fort-card-location';
      locP.textContent = item.district_label;
      body.appendChild(locP);
    }

    const actions = document.createElement('div');
    actions.className = 'card-actions card-actions--single';

    const link = document.createElement('a');
    link.href = item.detail_url;
    link.className = 'btn-secondary';
    link.textContent = `${exploreLabel || _t('forts.explore_fort')} \u2192`;
    actions.appendChild(link);

    body.appendChild(actions);
    article.appendChild(media);
    article.appendChild(body);
    grid.appendChild(article);
  };

  loadBtn.addEventListener('click', async (e) => {
    e.preventDefault();
    if (isLoading) return;
    isLoading = true;
    const origText = loadBtn.textContent;
    loadBtn.textContent = _t('forts.loading_more');
    loadBtn.setAttribute('aria-busy', 'true');

    try {
      const params = new URLSearchParams();
      if (grid.dataset.filterType) params.set('type', grid.dataset.filterType);
      if (grid.dataset.filterLocation) params.set('location', grid.dataset.filterLocation);
      if (grid.dataset.filterQ) params.set('q', grid.dataset.filterQ);
      params.set('offset', String(shown));
      params.set('limit', String(pageSize));

      const resp = await fetch(`${apiUrl}?${params.toString()}`, {
        headers: { Accept: 'application/json' },
      });
      if (!resp.ok) {
        window.location.href = loadBtn.href;
        return;
      }
      const data = await resp.json();
      const items = Array.isArray(data.items) ? data.items : [];
      items.forEach((item) => appendCard(item, data.explore_label, data.fallback_caption));

      shown = Number(data.shown || shown + items.length);
      const total = Number(data.total || grid.dataset.total || shown);
      const remaining = Math.max(0, total - shown);
      grid.dataset.shown = String(shown);

      if (metaEl) {
        metaEl.textContent = _t('forts.showing_progress', { shown, total });
      }
      if (!data.has_more || remaining <= 0) {
        loadBtn.hidden = true;
      } else {
        loadBtn.textContent = _t('forts.load_more', { count: remaining });
      }
    } catch (_) {
      window.location.href = loadBtn.href;
      return;
    } finally {
      isLoading = false;
      loadBtn.removeAttribute('aria-busy');
      if (!loadBtn.hidden && loadBtn.textContent === _t('forts.loading_more')) {
        loadBtn.textContent = origText;
      }
    }
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', initFortsGallery);
} else {
  initFortsGallery();
}
document.addEventListener('ma:content-swapped', initFortsGallery);
