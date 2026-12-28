/**
 * MARATHA ASTRA — AI 3D Model Generator Controller
 * - Single-Image (Mode A) & Multi-Image 4–6 View (Mode B) drag-and-drop uploader
 * - Live image previews with angle tag selector, Replace & Remove controls
 * - Real server-side validation, upload, async AI task submission & live polling
 * - Interactive Three.js GLB preview via existing glb_viewer.js
 * - Save as Draft, Regenerate, Approve & Publish directly to public 3D viewer
 * Strictly CSP-compliant (zero inline JS) with CSRF headers on all POST requests.
 */
let _genPollTimer = null;
let _genGlbPromise = null;

function _getCsrf() {
  const m = document.querySelector('meta[name="csrf-token"]');
  return m ? m.getAttribute('content') || '' : '';
}

async function _loadGlbMod() {
  if (!_genGlbPromise) _genGlbPromise = import('./glb_viewer.js');
  return _genGlbPromise;
}

function initAIGeneratorPage() {
  if (_genPollTimer) {
    clearTimeout(_genPollTimer);
    _genPollTimer = null;
  }

  const root = document.querySelector('[data-ai-generator]');
  if (!root) return;

  const validateUrl = root.dataset.validateUrl;
  const uploadUrl = root.dataset.uploadUrl;
  const maxMb = Number(root.dataset.maxMb || '20');

  const form = document.getElementById('aigen-form');
  const dropzone = document.getElementById('aigen-dropzone');
  const fileInput = document.getElementById('aigen-file-input');
  const dropHint = document.getElementById('aigen-drop-hint');
  const imgList = document.getElementById('aigen-image-list');
  const valBanner = document.getElementById('aigen-validation-banner');
  const weaponSel = document.getElementById('aigen-existing-weapon');
  const nameInput = document.getElementById('aigen-weapon-name');
  const catSel = document.getElementById('aigen-category');
  const originSel = document.getElementById('aigen-origin');
  const descInput = document.getElementById('aigen-description');
  const providerSel = document.getElementById('aigen-provider');
  const qualitySel = document.getElementById('aigen-quality');
  const pbrCheck = document.getElementById('aigen-pbr');
  const generateBtn = document.getElementById('aigen-generate-btn');

  // Workspace elements
  const ws = document.getElementById('aigen-workspace');
  const wsTitle = document.getElementById('aigen-ws-title');
  const wsPill = document.getElementById('aigen-ws-pill');
  const wsText = document.getElementById('aigen-ws-text');
  const wsTrack = document.getElementById('aigen-ws-track');
  const wsFill = document.getElementById('aigen-ws-fill');
  const wsError = document.getElementById('aigen-ws-error');
  const wsMeta = document.getElementById('aigen-ws-meta');
  const metaProv = document.getElementById('aigen-meta-provider');
  const metaTask = document.getElementById('aigen-meta-task');
  const metaSize = document.getElementById('aigen-meta-size');
  const metaMesh = document.getElementById('aigen-meta-mesh');
  const wsViewerWrap = document.getElementById('aigen-ws-viewer-wrap');
  const wsStage = document.getElementById('aigen-ws-stage');
  const btnRegen = document.getElementById('aigen-btn-regenerate');
  const btnDraft = document.getElementById('aigen-btn-draft');
  const btnPublish = document.getElementById('aigen-btn-publish');
  const btnPublic = document.getElementById('aigen-btn-public');
  const btnEdit = document.getElementById('aigen-btn-edit');

  const ANGLES = ['front', 'back', 'left', 'right', 'top', 'closeup'];
  let mode = 'single';
  /** @type {Array<{id: string, file: File, url: string, angle: string}>} */
  let entries = [];
  let activeArtifact = null;

  const setBanner = (msg, kind = 'info') => {
    if (!valBanner) return;
    if (!msg) {
      valBanner.hidden = true;
      valBanner.textContent = '';
      return;
    }
    valBanner.hidden = false;
    valBanner.className = `aigen-note-box is-${kind}`;
    valBanner.textContent = msg;
  };

  const syncModeUI = () => {
    const checked = form.querySelector('input[name="mode"]:checked');
    mode = checked && checked.value === 'multiview' ? 'multiview' : 'single';
    form.querySelectorAll('[data-mode-card]').forEach((card) => {
      card.classList.toggle('is-active', card.dataset.modeCard === mode);
    });
    if (fileInput) {
      fileInput.multiple = mode === 'multiview';
    }
    if (dropHint) {
      dropHint.textContent =
        mode === 'multiview'
          ? `Mode B: Upload 4–6 reference views — front, back, left, right, top & close-up (max ${maxMb} MB each).`
          : `Mode A: Upload 1 clear front weapon photograph (max ${maxMb} MB).`;
    }
    if (mode === 'single' && entries.length > 1) {
      const removed = entries.slice(1);
      removed.forEach((e) => URL.revokeObjectURL(e.url));
      entries = entries.slice(0, 1);
      entries[0].angle = 'front';
      renderPreviews();
    }
  };

  form.querySelectorAll('input[name="mode"]').forEach((r) => {
    r.addEventListener('change', syncModeUI);
  });

  if (weaponSel) {
    weaponSel.addEventListener('change', () => {
      const opt = weaponSel.options[weaponSel.selectedIndex];
      if (!opt || !opt.value) return;
      if (nameInput) nameInput.value = opt.dataset.name || '';
      if (catSel && opt.dataset.category) catSel.value = opt.dataset.category;
      if (originSel && opt.dataset.origin) originSel.value = opt.dataset.origin;
      if (descInput && opt.dataset.desc) descInput.value = opt.dataset.desc;
    });
  }

  const validateFilesWithServer = async () => {
    if (!entries.length || !validateUrl) {
      setBanner('');
      return true;
    }
    const fd = new FormData();
    fd.append('mode', mode);
    entries.forEach((e) => fd.append('images', e.file, e.file.name));
    try {
      const resp = await fetch(validateUrl, {
        method: 'POST',
        headers: { 'X-CSRFToken': _getCsrf(), Accept: 'application/json' },
        body: fd,
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        const bad = (data.results || []).filter((r) => !r.valid).map((r) => `${r.filename}: ${r.error}`);
        setBanner(bad.join(' · ') || data.error || 'One or more images failed validation.', 'error');
        return false;
      }
      const warns = (data.results || []).filter((r) => r.warning).map((r) => r.warning);
      const notes = [data.provider_limit_note, ...warns].filter(Boolean).join(' ');
      if (notes) {
        setBanner(notes, 'warn');
      } else {
        setBanner(`Validated ${entries.length} photograph(s) — ready to generate.`, 'ok');
      }
      return true;
    } catch (_) {
      setBanner('Unable to validate images with the server right now.', 'error');
      return false;
    }
  };

  const renderPreviews = () => {
    imgList.replaceChildren();
    entries.forEach((item, idx) => {
      const card = document.createElement('div');
      card.className = 'aigen-preview-card';

      const img = document.createElement('img');
      img.src = item.url;
      img.alt = item.file.name;

      const meta = document.createElement('div');
      meta.className = 'aigen-preview-meta';

      const fname = document.createElement('div');
      fname.className = 'aigen-preview-name';
      fname.textContent = item.file.name;

      const sel = document.createElement('select');
      sel.ariaLabel = `View angle for ${item.file.name}`;
      ANGLES.forEach((ang) => {
        const o = document.createElement('option');
        o.value = ang;
        o.textContent = ang === 'closeup' ? 'Close-Up' : ang.charAt(0).toUpperCase() + ang.slice(1);
        if (item.angle === ang) o.selected = true;
        sel.appendChild(o);
      });
      sel.addEventListener('change', () => {
        entries[idx].angle = sel.value;
      });

      const actions = document.createElement('div');
      actions.className = 'aigen-preview-actions';

      const repInput = document.createElement('input');
      repInput.type = 'file';
      repInput.accept = '.jpg,.jpeg,.png,.webp';
      repInput.hidden = true;
      repInput.addEventListener('change', async () => {
        const nextFile = repInput.files && repInput.files[0];
        if (!nextFile) return;
        URL.revokeObjectURL(entries[idx].url);
        entries[idx].file = nextFile;
        entries[idx].url = URL.createObjectURL(nextFile);
        renderPreviews();
        await validateFilesWithServer();
      });

      const repBtn = document.createElement('button');
      repBtn.type = 'button';
      repBtn.className = 'btn-tool';
      repBtn.style.cssText = 'padding: 4px 8px; font-size: 0.72rem;';
      repBtn.textContent = 'Replace';
      repBtn.addEventListener('click', () => repInput.click());

      const rmBtn = document.createElement('button');
      rmBtn.type = 'button';
      rmBtn.className = 'btn-danger';
      rmBtn.style.cssText = 'padding: 4px 8px; font-size: 0.72rem;';
      rmBtn.textContent = 'Remove';
      rmBtn.addEventListener('click', async () => {
        URL.revokeObjectURL(entries[idx].url);
        entries.splice(idx, 1);
        renderPreviews();
        await validateFilesWithServer();
      });

      actions.append(repInput, repBtn, rmBtn);
      meta.append(fname, sel, actions);
      card.append(img, meta);
      imgList.appendChild(card);
    });
  };

  const addFiles = async (fileList) => {
    const incoming = Array.from(fileList || []);
    if (!incoming.length) return;
    const maxCount = mode === 'multiview' ? 6 : 1;
    if (mode === 'single') {
      entries.forEach((e) => URL.revokeObjectURL(e.url));
      entries = [];
    }
    for (const f of incoming) {
      if (entries.length >= maxCount) {
        setBanner(`Maximum ${maxCount} photograph(s) allowed in ${mode === 'multiview' ? 'Multi-Image' : 'Single-Image'} mode.`, 'warn');
        break;
      }
      const nextAngle = ANGLES[Math.min(entries.length, ANGLES.length - 1)];
      entries.push({
        id: `${Date.now()}-${Math.random()}`,
        file: f,
        url: URL.createObjectURL(f),
        angle: nextAngle,
      });
    }
    renderPreviews();
    await validateFilesWithServer();
  };

  if (dropzone && fileInput) {
    dropzone.addEventListener('click', () => fileInput.click());
    dropzone.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        fileInput.click();
      }
    });
    fileInput.addEventListener('change', () => {
      addFiles(fileInput.files);
      fileInput.value = '';
    });
    ['dragenter', 'dragover'].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.classList.add('is-drag');
      });
    });
    ['dragleave', 'drop'].forEach((evt) => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.classList.remove('is-drag');
      });
    });
    dropzone.addEventListener('drop', (e) => {
      if (e.dataTransfer && e.dataTransfer.files) {
        addFiles(e.dataTransfer.files);
      }
    });
  }

  const mountStageGLB = async (stageEl, modelUrl, title) => {
    const mod = await _loadGlbMod();
    mod.disposeAllGLBViewers(stageEl);
    const loading = document.createElement('div');
    loading.className = 'viewer-loading';
    const ring = document.createElement('div');
    ring.className = 'loader-ring';
    const txt = document.createElement('div');
    txt.className = 'viewer-loading-text';
    const prog = document.createElement('span');
    prog.className = 'viewer-progress';
    txt.append(document.createTextNode('Loading 3D Specimen '), prog);
    loading.append(ring, txt);

    const glbDiv = document.createElement('div');
    glbDiv.className = 'glb-stage';
    glbDiv.dataset.glbViewer = '';
    glbDiv.dataset.modelUrl = modelUrl;
    glbDiv.dataset.title = title;

    const hint = document.createElement('div');
    hint.className = 'viewer-hint-pill';
    hint.textContent = 'Drag to rotate 360° · Scroll or pinch to zoom · Right-drag to pan';

    stageEl.replaceChildren(loading, glbDiv, hint);
    mod.mountAllGLBViewers(stageEl);
  };

  const renderWorkspaceStatus = async (data) => {
    const st = (data.status || 'none').toLowerCase();
    ws.hidden = false;
    wsPill.textContent = st === 'processing' ? 'Generating' : st.charAt(0).toUpperCase() + st.slice(1);
    wsPill.className = `ai3d-status-pill is-${st}`;

    const isActive = st === 'pending' || st === 'processing';
    wsTrack.hidden = !isActive;
    wsFill.style.width = `${Math.max(5, Math.min(100, Number(data.progress || 0)))}%`;

    if (data.error) {
      wsError.hidden = false;
      wsError.textContent = data.error;
    } else {
      wsError.hidden = true;
      wsError.textContent = '';
    }

    if (st === 'pending') wsText.textContent = 'Queued — preparing to submit photographs to AI 3D provider…';
    else if (st === 'processing') wsText.textContent = `Reconstructing 3D geometry & PBR textures (${Number(data.progress || 0)}%)…`;
    else if (st === 'completed') wsText.textContent = data.published ? 'Published directly to the public 3D Weapon Viewer.' : 'Model ready in staging! Inspect below, then Save as Draft or Approve & Publish.';
    else if (st === 'draft') wsText.textContent = 'Saved as an unpublished draft. Safe to review or publish later.';
    else if (st === 'failed') wsText.textContent = 'Generation failed honestly — original weapon photographs are preserved.';

    if (data.has_model || data.task_id) {
      wsMeta.hidden = false;
      metaProv.textContent = (data.provider || '—').toUpperCase();
      metaTask.textContent = data.task_id || '—';
      metaSize.textContent = data.file_bytes
        ? `${(data.model_format || 'GLB').toUpperCase()} · ${(data.file_bytes / (1024 * 1024)).toFixed(2)} MB`
        : '—';
      metaMesh.textContent = data.vertex_count ? `${data.vertex_count} verts · ${data.face_count} faces` : '—';
    }

    const canReview = Boolean(data.has_model && ['completed', 'draft', 'rejected'].includes(st));
    btnRegen.hidden = !activeArtifact || isActive;
    btnDraft.hidden = !canReview || Boolean(data.published);
    btnPublish.hidden = !canReview || Boolean(data.published);
    btnPublic.hidden = !data.published;
    btnEdit.hidden = !activeArtifact;
    if (activeArtifact) {
      btnEdit.href = activeArtifact.edit_url;
      btnPublic.href = activeArtifact.public_url;
    }

    if (data.has_model && data.preview_url && wsViewerWrap.hidden) {
      wsViewerWrap.hidden = false;
      await mountStageGLB(wsStage, data.preview_url, activeArtifact ? activeArtifact.name : '3D Specimen');
    }
  };

  const pollStatus = async () => {
    if (!activeArtifact) return;
    try {
      const resp = await fetch(activeArtifact.status_url, { headers: { Accept: 'application/json' }, cache: 'no-store' });
      if (!resp.ok) return;
      const data = await resp.json();
      await renderWorkspaceStatus(data);
      if (data.status === 'pending' || data.status === 'processing') {
        _genPollTimer = setTimeout(pollStatus, 2500);
      }
    } catch (_) {
      _genPollTimer = setTimeout(pollStatus, 4000);
    }
  };

  const submitGeneration = async (artifactInfo) => {
    const fd = new FormData();
    fd.append('ai_provider', providerSel ? providerSel.value : 'meshy');
    fd.append('ai_input_mode', mode);
    fd.append('ai_geometry_quality', qualitySel ? qualitySel.value : 'standard');
    if (pbrCheck && pbrCheck.checked) fd.append('ai_enable_pbr', 'on');

    const resp = await fetch(artifactInfo.generate_url, {
      method: 'POST',
      headers: { 'X-CSRFToken': _getCsrf(), Accept: 'application/json' },
      body: fd,
    });
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      await renderWorkspaceStatus({
        status: 'failed',
        error: data.error || 'AI 3D generation could not start.',
        has_model: false,
      });
      return;
    }
    await renderWorkspaceStatus(data.status || { status: 'pending', progress: 5 });
    pollStatus();
  };

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!entries.length) {
      setBanner('Upload at least one weapon photograph before generating.', 'error');
      return;
    }
    if (mode === 'multiview' && entries.length < 2) {
      setBanner('Multi-Image mode requires at least 2 angles (4–6 recommended). Switch to Single Image mode for 1 photo.', 'error');
      return;
    }
    if (!weaponSel.value && !nameInput.value.trim()) {
      setBanner('Enter a weapon name or select an existing weapon exhibit.', 'error');
      nameInput.focus();
      return;
    }

    const okValid = await validateFilesWithServer();
    if (!okValid) return;

    generateBtn.disabled = true;
    generateBtn.textContent = 'Uploading & Starting…';
    try {
      const fd = new FormData();
      fd.append('mode', mode);
      fd.append('artifact_id', weaponSel.value || '');
      fd.append('name', nameInput.value.trim());
      fd.append('category', catSel.value);
      fd.append('origin_classification', originSel.value);
      fd.append('short_description', descInput.value.trim());
      entries.forEach((item) => {
        fd.append('images', item.file, item.file.name);
        fd.append('angles', item.angle);
      });

      const upResp = await fetch(uploadUrl, {
        method: 'POST',
        headers: { 'X-CSRFToken': _getCsrf(), Accept: 'application/json' },
        body: fd,
      });
      const upData = await upResp.json();
      if (!upResp.ok || !upData.ok) {
        setBanner(upData.error || 'Upload failed.', 'error');
        return;
      }

      activeArtifact = upData;
      wsTitle.textContent = upData.name;
      wsViewerWrap.hidden = true;
      await submitGeneration(upData);
    } finally {
      generateBtn.disabled = false;
      generateBtn.textContent = 'Generate 3D Model';
    }
  });

  if (btnRegen) {
    btnRegen.addEventListener('click', () => {
      if (activeArtifact) {
        wsViewerWrap.hidden = true;
        submitGeneration(activeArtifact);
      }
    });
  }

  if (btnDraft) {
    btnDraft.addEventListener('click', async () => {
      if (!activeArtifact) return;
      const resp = await fetch(activeArtifact.draft_url, {
        method: 'POST',
        headers: { 'X-CSRFToken': _getCsrf(), Accept: 'application/json' },
      });
      const data = await resp.json();
      if (resp.ok && data.ok) await renderWorkspaceStatus(data.status);
    });
  }

  if (btnPublish) {
    btnPublish.addEventListener('click', async () => {
      if (!activeArtifact) return;
      const resp = await fetch(activeArtifact.approve_publish_url, {
        method: 'POST',
        headers: { 'X-CSRFToken': _getCsrf(), Accept: 'application/json' },
      });
      const data = await resp.json();
      if (resp.ok && data.ok) {
        await renderWorkspaceStatus(data.status);
        setBanner(`Published directly to ${data.public_url}!`, 'ok');
      } else {
        setBanner(data.error || 'Could not publish model.', 'error');
      }
    });
  }

  // 6-Tab Model Management
  document.querySelectorAll('[data-bucket-tab]').forEach((tab) => {
    tab.addEventListener('click', () => {
      const target = tab.dataset.bucketTab;
      document.querySelectorAll('[data-bucket-tab]').forEach((t) => {
        const active = t.dataset.bucketTab === target;
        t.classList.toggle('active', active);
        t.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      document.querySelectorAll('[data-bucket-panel]').forEach((p) => {
        p.hidden = p.dataset.bucketPanel !== target;
      });
    });
  });

  const refreshBtn = document.getElementById('aigen-refresh-models');
  if (refreshBtn) {
    refreshBtn.addEventListener('click', () => window.location.reload());
  }

  // Shared Quick Preview Modal in Model Management
  const modal = document.getElementById('aigen-preview-modal');
  const modalTitle = document.getElementById('aigen-modal-title');
  const modalStage = document.getElementById('aigen-modal-stage');

  const closeModal = async () => {
    if (!modal || !modalStage) return;
    if (_genGlbPromise) {
      const mod = await _genGlbPromise;
      mod.disposeAllGLBViewers(modalStage);
    }
    modalStage.replaceChildren();
    modal.classList.remove('is-open');
    modal.setAttribute('aria-hidden', 'true');
  };

  document.querySelectorAll('[data-open-gen-preview]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!modal || !modalStage) return;
      modalTitle.textContent = btn.dataset.previewTitle || '3D Model Preview';
      modal.classList.add('is-open');
      modal.setAttribute('aria-hidden', 'false');
      await mountStageGLB(modalStage, btn.dataset.openGenPreview, modalTitle.textContent);
    });
  });

  if (modal) {
    modal.addEventListener('click', (e) => {
      if (e.target === modal || e.target.closest('[data-close-gen-modal]')) closeModal();
    });
  }

  syncModeUI();
}

document.addEventListener('DOMContentLoaded', initAIGeneratorPage);
document.addEventListener('ma:content-swapped', initAIGeneratorPage);
window.addEventListener('beforeunload', () => {
  if (_genPollTimer) clearTimeout(_genPollTimer);
});
