/**
 * Admin AI 3D Model Conversion dashboard controller:
 * - Dynamic credit/cost estimate preview before starting bulk batches
 * - Select-ready / clear-selection helpers
 * - Live batch progress polling with auto-refresh when states transition
 * - On-demand Three.js GLB preview modal
 */
let _bulkPollTimer = null;
let _bulkKeyBound = false;
let _bulkGlbModPromise = null;

async function closeAI3DPreviewModal() {
  const modal = document.getElementById('ai3d-preview-modal');
  const modalStage = document.getElementById('ai3d-modal-stage');
  if (!modal || !modalStage) return;
  const oldEl = modalStage.querySelector('[data-glb-viewer]');
  if (oldEl && _bulkGlbModPromise) {
    const mod = await _bulkGlbModPromise;
    const v = mod.getGLBViewer(oldEl);
    if (v) v.dispose();
  }
  modalStage.replaceChildren();
  modal.classList.remove('is-open');
  modal.setAttribute('aria-hidden', 'true');
}

function initAI3DBulkDashboard() {
  if (_bulkPollTimer) {
    clearTimeout(_bulkPollTimer);
    _bulkPollTimer = null;
  }

  const root = document.querySelector('[data-ai3d-bulk-root]');
  if (!root) return;

  const _t = (k, fallback) => {
    if (typeof window.tJs === 'function') {
      const val = window.tJs(k);
      if (val && val !== k) return val;
    }
    return fallback;
  };

  const statusUrl = root.dataset.statusUrl;
  const checkboxes = Array.from(document.querySelectorAll('[data-artifact-checkbox]'));
  const selectedCountEl = document.querySelector('[data-selected-count]');
  const selectReadyBtn = document.querySelector('[data-select-ready]');
  const selectNoneBtn = document.querySelector('[data-select-none]');
  const providerSel = document.getElementById('bulk_provider');
  const qualitySel = document.getElementById('bulk_quality');
  const pbrCheck = document.querySelector('input[name="ai_enable_pbr"]');
  const costBanner = document.querySelector('[data-cost-banner]');
  const costText = document.querySelector('[data-cost-text]');

  const updateCostPreview = () => {
    if (!costBanner || !costText) return;
    const checkedCount = checkboxes.filter((c) => c.checked).length;
    const eligibleCount = Number(costBanner.dataset.eligibleCount || '0');
    const targetCount = checkedCount > 0 ? checkedCount : eligibleCount;
    const provider = providerSel ? providerSel.value : 'tripo';
    const quality = qualitySel ? qualitySel.value : 'standard';
    const enablePbr = pbrCheck ? pbrCheck.checked : true;

    if (selectedCountEl) selectedCountEl.textContent = String(checkedCount);

    if (provider === 'meshy') {
      const each = quality === 'detailed' ? 25 : 20;
      const total = each * targetCount;
      costText.textContent = `~${total} Meshy credits for ${targetCount} artifact(s) (${each}/model; Pro+ plan credits; failed tasks auto-refund).`;
    } else {
      const base = quality === 'detailed' ? 30 : 15;
      const each = base + (enablePbr ? 10 : 0);
      const total = each * targetCount;
      const usd = (total * 0.01).toFixed(2);
      costText.textContent = `~${total} Tripo credits (~$${usd} USD est.) for ${targetCount} artifact(s) (${each} credits/model; verify live rates in Tripo console).`;
    }
  };

  checkboxes.forEach((cb) => cb.addEventListener('change', updateCostPreview));
  if (providerSel) providerSel.addEventListener('change', updateCostPreview);
  if (qualitySel) qualitySel.addEventListener('change', updateCostPreview);
  if (pbrCheck) pbrCheck.addEventListener('change', updateCostPreview);

  if (selectReadyBtn) {
    selectReadyBtn.addEventListener('click', () => {
      checkboxes.forEach((cb) => {
        if (!cb.disabled && cb.dataset.eligible === '1') cb.checked = true;
      });
      updateCostPreview();
    });
  }
  if (selectNoneBtn) {
    selectNoneBtn.addEventListener('click', () => {
      checkboxes.forEach((cb) => {
        cb.checked = false;
      });
      updateCostPreview();
    });
  }

  updateCostPreview();

  // Live batch progress polling when a batch or item is active
  let hasActive = root.dataset.hasActive === '1';
  const batchFill = document.querySelector('[data-batch-progress-fill]');
  const batchSummary = document.querySelector('[data-batch-summary]');
  const batchPill = document.querySelector('[data-batch-status-pill]');

  const pollBulk = async () => {
    if (!statusUrl) return;
    try {
      const resp = await fetch(statusUrl, {
        headers: { Accept: 'application/json' },
        cache: 'no-store',
      });
      if (!resp.ok) return;
      const data = await resp.json();
      const counts = data.counts || {};
      const kpiTotal = document.querySelector('[data-kpi="total"]');
      const kpiConv = document.querySelector('[data-kpi="already_converted"]');
      const kpiReady = document.querySelector('[data-kpi="ready"]');
      const kpiActive = document.querySelector('[data-kpi="active"]');
      const kpiFailed = document.querySelector('[data-kpi="failed"]');
      const kpiNeeds = document.querySelector('[data-kpi="needs_image"]');
      if (kpiTotal) kpiTotal.textContent = String(counts.total ?? 0);
      if (kpiConv) kpiConv.textContent = String(counts.already_converted ?? 0);
      if (kpiReady) kpiReady.textContent = String(counts.ready ?? 0);
      if (kpiActive) kpiActive.textContent = String((counts.pending ?? 0) + (counts.processing ?? 0));
      if (kpiFailed) kpiFailed.textContent = String(counts.failed ?? 0);
      if (kpiNeeds) kpiNeeds.textContent = String((counts.missing_image ?? 0) + (counts.invalid_image ?? 0));

      const b = data.latest_batch;
      if (b && batchFill && batchSummary) {
        batchFill.style.width = `${b.progress_pct}%`;
        batchSummary.textContent = `Progress: ${b.progress_pct}% · Completed: ${b.completed_items} / ${b.total_items} · Failed: ${b.failed_items} · Skipped: ${b.skipped_items} · Cancelled: ${b.cancelled_items}`;
        if (batchPill) batchPill.textContent = String(b.status || '').replace(/_/g, ' ');
      }

      const nowActive = Boolean(data.has_active_batch || (counts.pending || 0) + (counts.processing || 0) > 0);
      if (nowActive) {
        _bulkPollTimer = setTimeout(pollBulk, 2500);
      } else if (hasActive && !nowActive) {
        setTimeout(() => window.location.reload(), 600);
      }
      hasActive = nowActive;
    } catch (_) {
      _bulkPollTimer = setTimeout(pollBulk, 4000);
    }
  };

  if (hasActive) {
    _bulkPollTimer = setTimeout(pollBulk, 2000);
  }

  // Interactive Three.js Preview Modal
  const modal = document.getElementById('ai3d-preview-modal');
  const modalTitle = document.getElementById('ai3d-modal-title');
  const modalStage = document.getElementById('ai3d-modal-stage');

  document.querySelectorAll('[data-open-ai-preview]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!modal || !modalStage) return;
      const url = btn.dataset.openAiPreview;
      if (!url) return;
      if (modalTitle) modalTitle.textContent = btn.dataset.previewTitle || 'AI 3D Model Preview';

      const loading = document.createElement('div');
      loading.className = 'viewer-loading';
      const ring = document.createElement('div');
      ring.className = 'loader-ring';
      const txt = document.createElement('div');
      txt.className = 'viewer-loading-text';
      const prog = document.createElement('span');
      prog.className = 'viewer-progress';
      txt.appendChild(document.createTextNode(`${_t('viewer.init', 'Initializing 3D Specimen')} `));
      txt.appendChild(prog);
      loading.appendChild(ring);
      loading.appendChild(txt);

      const glbDiv = document.createElement('div');
      glbDiv.className = 'glb-stage';
      glbDiv.dataset.glbViewer = '';
      glbDiv.dataset.modelUrl = url;
      glbDiv.dataset.title = btn.dataset.previewTitle || 'AI 3D Preview';

      const badge = document.createElement('div');
      badge.className = 'ai-disclaimer-pill';
      badge.textContent = _t('viewer.ai_badge', 'AI-Reconstructed 3D Approximation');

      const hint = document.createElement('div');
      hint.className = 'viewer-hint-pill';
      hint.textContent = _t('viewer.hint', 'Drag to rotate 360° · Scroll or pinch to zoom · Right-drag to pan');

      modalStage.replaceChildren(loading, glbDiv, badge, hint);
      modal.classList.add('is-open');
      modal.setAttribute('aria-hidden', 'false');

      if (!_bulkGlbModPromise) _bulkGlbModPromise = import('./glb_viewer.js');
      const mod = await _bulkGlbModPromise;
      mod.mountAllGLBViewers(modalStage);
    });
  });

  if (modal) {
    modal.addEventListener('click', (e) => {
      if (e.target === modal || e.target.closest('[data-close-ai-modal]')) closeAI3DPreviewModal();
    });
  }

  if (!_bulkKeyBound) {
    _bulkKeyBound = true;
    document.addEventListener('keydown', (e) => {
      const m = document.getElementById('ai3d-preview-modal');
      if (e.key === 'Escape' && m && m.classList.contains('is-open')) {
        closeAI3DPreviewModal();
      }
    });
    window.addEventListener('beforeunload', () => {
      if (_bulkPollTimer) clearTimeout(_bulkPollTimer);
    });
  }
}

document.addEventListener('DOMContentLoaded', initAI3DBulkDashboard);
document.addEventListener('ma:content-swapped', initAI3DBulkDashboard);
