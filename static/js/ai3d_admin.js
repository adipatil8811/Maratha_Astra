/**
 * Admin Studio live status polling, interactive preview bootstrapper,
 * weapon quick-selector, and live reference image previewer
 * for AI Image-to-3D Reconstruction jobs (strictly CSP-compliant, zero inline JS).
 */
let _activePollTimer = null;

function initAI3DAdminStudio() {
  if (_activePollTimer) {
    clearTimeout(_activePollTimer);
    _activePollTimer = null;
  }

  // Quick weapon switcher in editor header
  const jumpSel = document.querySelector('[data-weapon-jump]');
  if (jumpSel) {
    jumpSel.addEventListener('change', () => {
      if (jumpSel.value && jumpSel.value.startsWith('/')) {
        window.location.href = jumpSel.value;
      }
    });
  }

  // Live thumbnail preview for newly chosen reference image files
  document.querySelectorAll('[data-photo-preview-input]').forEach((input) => {
    input.addEventListener('change', () => {
      const targetSel = input.dataset.photoPreviewInput;
      const box = targetSel ? document.querySelector(targetSel) : null;
      if (!box) return;
      const file = input.files && input.files[0];
      if (!file) return;
      const objUrl = URL.createObjectURL(file);
      const img = document.createElement('img');
      img.src = objUrl;
      img.alt = file.name;
      img.addEventListener('load', () => URL.revokeObjectURL(objUrl), { once: true });
      box.replaceChildren(img);
      box.hidden = false;
    });
  });

  const studio = document.querySelector('[data-ai3d-studio]');
  if (!studio) return;

  const _t = (k, fallback) => {
    if (typeof window.tJs === 'function') {
      const val = window.tJs(k);
      if (val && val !== k) return val;
    }
    return fallback;
  };

  const statusUrl = studio.dataset.statusUrl;
  let currentStatus = (studio.dataset.initialStatus || 'none').toLowerCase();
  const statusPill = studio.querySelector('[data-ai-status-pill]');
  const progressBar = studio.querySelector('[data-ai-progress-bar]');
  const progressFill = studio.querySelector('[data-ai-progress-fill]');
  const progressText = studio.querySelector('[data-ai-progress-text]');
  const errorBox = studio.querySelector('[data-ai-error-box]');
  const previewBtn = studio.querySelector('[data-ai-preview-btn]');
  const previewShell = studio.querySelector('[data-ai-preview-shell]');

  let glbModPromise = null;
  const loadMod = () => {
    if (!glbModPromise) glbModPromise = import('./glb_viewer.js');
    return glbModPromise;
  };

  const mountPreview = async () => {
    if (!previewShell) return;
    previewShell.hidden = false;
    const glbEl = previewShell.querySelector('[data-glb-viewer]');
    if (!glbEl) return;
    const mod = await loadMod();
    mod.mountAllGLBViewers(previewShell);
    const viewer = mod.getGLBViewer(glbEl);
    if (viewer) {
      viewer.handleResize();
      viewer.resumeRender();
    }
  };

  // Side-by-side review panel is visible by default when a model exists
  if (previewShell && !previewShell.hidden) {
    mountPreview();
  }

  if (previewBtn && previewShell) {
    previewBtn.addEventListener('click', () => {
      previewShell.scrollIntoView({ behavior: 'smooth', block: 'center' });
      mountPreview();
    });
  }

  const labelMap = {
    none: _t('admin.ai3d_status_none', 'Not Generated'),
    pending: _t('admin.ai3d_status_pending', 'Pending'),
    processing: _t('admin.ai3d_status_processing', 'Processing'),
    completed: _t('admin.ai3d_status_completed', 'Completed'),
    rejected: _t('admin.ai3d_status_rejected', 'Rejected'),
    failed: _t('admin.ai3d_status_failed', 'Failed'),
  };

  const applyStatusUI = (data) => {
    const st = (data.status || 'none').toLowerCase();
    if (statusPill) {
      statusPill.textContent = labelMap[st] || st;
      statusPill.className = `ai3d-status-pill is-${st}`;
    }
    if (progressBar && progressFill) {
      const showBar = st === 'pending' || st === 'processing';
      progressBar.hidden = !showBar;
      progressFill.style.width = `${Math.max(4, Math.min(100, Number(data.progress || 0)))}%`;
    }
    if (progressText) {
      if (st === 'pending') {
        progressText.textContent = 'Queued — waiting to submit photograph to AI reconstruction provider...';
      } else if (st === 'processing') {
        progressText.textContent = `Generating 3D geometry & PBR textures (${Number(data.progress || 0)}%)...`;
      } else if (st === 'completed') {
        progressText.textContent = data.published
          ? 'Published and live for museum visitors.'
          : data.approved
          ? 'Approved — ready to publish.'
          : 'Completed in staging — preview and approve before publishing.';
      } else if (st === 'rejected') {
        progressText.textContent = 'Rejected during review. Original photographs remain intact — regenerate or upload a corrected GLB.';
      } else if (st === 'failed') {
        progressText.textContent = 'Generation failed. Original photographs are intact — you may retry.';
      } else {
        progressText.textContent = 'Upload an artifact photograph and start AI 3D reconstruction.';
      }
    }
    if (errorBox) {
      if (data.error) {
        errorBox.hidden = false;
        errorBox.textContent = data.error;
      } else {
        errorBox.hidden = true;
        errorBox.textContent = '';
      }
    }
  };

  const pollOnce = async () => {
    if (!statusUrl) return;
    try {
      const resp = await fetch(statusUrl, {
        headers: { Accept: 'application/json' },
        cache: 'no-store',
      });
      if (!resp.ok) return;
      const data = await resp.json();
      const prev = currentStatus;
      currentStatus = (data.status || 'none').toLowerCase();
      applyStatusUI(data);

      if (currentStatus === 'pending' || currentStatus === 'processing') {
        _activePollTimer = setTimeout(pollOnce, 2500);
      } else if (prev !== currentStatus && (currentStatus === 'completed' || currentStatus === 'failed')) {
        // Reload cleanly once so Approve / Reject / Publish / Preview controls & geometry stats render from server state
        setTimeout(() => window.location.reload(), 600);
      }
    } catch (_) {
      _activePollTimer = setTimeout(pollOnce, 4000);
    }
  };

  if (currentStatus === 'pending' || currentStatus === 'processing') {
    _activePollTimer = setTimeout(pollOnce, 2000);
  }
}

document.addEventListener('DOMContentLoaded', initAI3DAdminStudio);
document.addEventListener('ma:content-swapped', initAI3DAdminStudio);
window.addEventListener('beforeunload', () => {
  if (_activePollTimer) clearTimeout(_activePollTimer);
});
