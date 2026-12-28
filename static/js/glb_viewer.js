import * as THREE from '../vendor/three/three.module.min.js';
import { OrbitControls } from '../vendor/three/OrbitControls.js';
import { GLTFLoader } from '../vendor/three/GLTFLoader.js';

/**
 * Interactive Museum Three.js Viewer for local GLB/GLTF weapon artifacts.
 * Supports 360-degree mouse/touch orbit, zoom in/out, camera reset,
 * auto-rotation toggle, wireframe inspection, and fullscreen resize.
 */
class MuseumGLBViewer {
  constructor(container) {
    this.container = container;
    this.modelUrl = container.dataset.modelUrl;
    this.stageEl = container.closest('.viewer-stage');
    this.loadingEl = this.stageEl ? this.stageEl.querySelector('.viewer-loading') : null;
    this.progressEl = this.stageEl ? this.stageEl.querySelector('.viewer-progress') : null;
    this.isInitialized = false;
    this.isDisposed = false;
    this.isVisible = false;
    this.rafId = null;
    this.wireframeEnabled = false;
    this.modelRoot = null;
    this.initialCameraPos = new THREE.Vector3(0, 0.4, 2.6);
    this.initialTarget = new THREE.Vector3(0, 0, 0);
    this.visibilityHandler = null;
    this.ioObserver = null;

    this.initObserver();
  }

  initObserver() {
    this.visibilityHandler = () => {
      if (document.hidden) {
        this.pauseRender();
      } else if (this.isVisible && this.isInitialized) {
        this.resumeRender();
      }
    };
    document.addEventListener('visibilitychange', this.visibilityHandler);

    if (!('IntersectionObserver' in window)) {
      this.isVisible = true;
      this.init();
      return;
    }
    this.ioObserver = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          this.isVisible = entry.isIntersecting;
          if (entry.isIntersecting) {
            if (!this.isInitialized) {
              this.init();
            } else {
              this.handleResize();
              this.resumeRender();
            }
          } else {
            this.pauseRender();
          }
        }
      },
      { rootMargin: '280px 0px', threshold: 0.01 }
    );
    this.ioObserver.observe(this.container);
  }

  init() {
    if (this.isInitialized || this.isDisposed || !this.modelUrl) return;
    if (this.container.querySelector('canvas')) return;
    this.isInitialized = true;

    const width = this.container.clientWidth || 720;
    const height = this.container.clientHeight || 480;

    try {
      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      });
    } catch (err) {
      const msg = typeof window.tJs === 'function' ? window.tJs('viewer.error_webgl') : 'WebGL rendering is unavailable in this browser.';
      this.showError(msg);
      return;
    }

    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.28;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.contextLostHandler = (e) => {
      e.preventDefault();
      this.pauseRender();
      const msg = typeof window.tJs === 'function' ? window.tJs('viewer.error_webgl') : 'WebGL rendering context was lost.';
      this.showError(msg);
    };
    this.contextRestoredHandler = () => {
      this.clearError();
      this.handleResize();
      this.resumeRender();
    };
    this.renderer.domElement.addEventListener('webglcontextlost', this.contextLostHandler, false);
    this.renderer.domElement.addEventListener('webglcontextrestored', this.contextRestoredHandler, false);
    this.container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();

    // Procedural museum studio environment map so steel, brass, and bronze PBR
    // materials reflect realistic gallery highlights without external HDR downloads.
    try {
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      const envScene = new THREE.Scene();
      envScene.background = new THREE.Color(0x110e0a);

      const panelGeo = new THREE.PlaneGeometry(8, 4);
      const envMats = [];
      const addEnvPanel = (color, pos, lookOrigin, rotX = null) => {
        const mat = new THREE.MeshBasicMaterial({ color, side: THREE.DoubleSide });
        envMats.push(mat);
        const mesh = new THREE.Mesh(panelGeo, mat);
        mesh.position.set(pos[0], pos[1], pos[2]);
        if (rotX !== null) mesh.rotation.x = rotX;
        if (lookOrigin) mesh.lookAt(0, 0, 0);
        envScene.add(mesh);
      };
      addEnvPanel(0xfff0d0, [0, 6, 0], false, Math.PI / 2);
      addEnvPanel(0xffdf9e, [6, 3, 5], true);
      addEnvPanel(0xd4af37, [-6, 2, -5], true);
      addEnvPanel(0xaec4e0, [-5, -1, 5], true);

      this.envRT = pmrem.fromScene(envScene, 0.04);
      this.scene.environment = this.envRT.texture;
      panelGeo.dispose();
      envMats.forEach((m) => m.dispose());
      pmrem.dispose();
    } catch (_) {
      // Fallback cleanly to direct lighting if PMREM is unavailable
    }

    this.camera = new THREE.PerspectiveCamera(38, width / height, 0.05, 100);
    this.camera.position.copy(this.initialCameraPos);

    const reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.065;
    this.controls.enablePan = true;
    this.controls.screenSpacePanning = true;
    this.controls.enableZoom = true;
    this.controls.minDistance = 0.3;
    this.controls.maxDistance = 12;
    this.controls.autoRotate = !reducedMotion;
    this.controls.autoRotateSpeed = 0.85;

    // Three-point warm museum spotlight setup with soft shadow casting + gentle ambient fill
    const ambient = new THREE.AmbientLight(0xfff4dd, 0.32);
    this.scene.add(ambient);

    const hemi = new THREE.HemisphereLight(0xf6e6bf, 0x221a11, 1.15);
    this.scene.add(hemi);

    const keyLight = new THREE.DirectionalLight(0xffe8bd, 2.5);
    keyLight.position.set(3.2, 4.8, 3.8);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.width = 1024;
    keyLight.shadow.mapSize.height = 1024;
    keyLight.shadow.camera.near = 0.5;
    keyLight.shadow.camera.far = 16;
    const d = 2.2;
    keyLight.shadow.camera.left = -d;
    keyLight.shadow.camera.right = d;
    keyLight.shadow.camera.top = d;
    keyLight.shadow.camera.bottom = -d;
    keyLight.shadow.bias = -0.0005;
    this.keyLight = keyLight;
    this.scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0xd4af37, 1.7);
    rimLight.position.set(-3.5, 2.2, -3.2);
    this.scene.add(rimLight);

    const fillLight = new THREE.DirectionalLight(0xc2d4f0, 1.0);
    fillLight.position.set(-2.5, -1.2, 2.6);
    this.scene.add(fillLight);

    // Subtle antique bronze museum pedestal ring + soft shadow catcher plane
    const shadowGeo = new THREE.CircleGeometry(1.15, 64);
    const shadowMat = new THREE.ShadowMaterial({ opacity: 0.38 });
    this.shadowPlane = new THREE.Mesh(shadowGeo, shadowMat);
    this.shadowPlane.rotation.x = -Math.PI / 2;
    this.shadowPlane.position.y = -0.86;
    this.shadowPlane.receiveShadow = true;
    this.scene.add(this.shadowPlane);

    const ringGeo = new THREE.RingGeometry(0.78, 0.815, 64);
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0xd4af37,
      transparent: true,
      opacity: 0.28,
      side: THREE.DoubleSide,
    });
    this.pedestalRing = new THREE.Mesh(ringGeo, ringMat);
    this.pedestalRing.rotation.x = -Math.PI / 2;
    this.pedestalRing.position.y = -0.85;
    this.scene.add(this.pedestalRing);

    // Accessible keyboard inspection controls when viewer stage is focused
    this.container.setAttribute('tabindex', '0');
    this.container.setAttribute('role', 'region');
    this.container.setAttribute(
      'aria-label',
      `${this.container.dataset.title || '3D Artifact'} interactive viewer. Drag to orbit, R to reset, plus or minus to zoom, Space to pause rotation.`
    );
    this.keyHandler = (e) => {
      if (e.key === 'r' || e.key === 'R') {
        this.resetCamera();
      } else if (e.key === '+' || e.key === '=') {
        this.zoomStep(0.82);
      } else if (e.key === '-' || e.key === '_') {
        this.zoomStep(1.22);
      } else if (e.key === ' ') {
        e.preventDefault();
        this.toggleAutoRotate();
      }
    };
    this.container.addEventListener('keydown', this.keyHandler);

    this.loadModel();

    this.resizeHandler = () => {
      this.handleResize();
      requestAnimationFrame(() => this.handleResize());
    };
    window.addEventListener('resize', this.resizeHandler);
    document.addEventListener('fullscreenchange', this.resizeHandler);
    document.addEventListener('webkitfullscreenchange', this.resizeHandler);

    if ('ResizeObserver' in window) {
      this.resizeObserver = new ResizeObserver(() => this.handleResize());
      this.resizeObserver.observe(this.container);
    }

    this.animate();
  }

  loadModel() {
    this.clearError();
    if (this.loadingEl) {
      this.loadingEl.classList.remove('is-ready');
      const textEl = this.loadingEl.querySelector('.viewer-loading-text');
      if (textEl) {
        const prog = document.createElement('span');
        prog.className = 'viewer-progress';
        const initLabel = typeof window.tJs === 'function' ? window.tJs('viewer.init') : 'Initializing 3D Specimen';
        textEl.replaceChildren(document.createTextNode(`${initLabel} `), prog);
      }
      this.progressEl = this.loadingEl.querySelector('.viewer-progress');
    }

    const loader = new GLTFLoader();
    loader.load(
      this.modelUrl,
      (gltf) => {
        if (this.isDisposed) {
          gltf.scene.traverse((obj) => {
            if (obj.isMesh) {
              if (obj.geometry) obj.geometry.dispose();
              if (obj.material) {
                const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
                mats.forEach((m) => { if (typeof m.dispose === 'function') m.dispose(); });
              }
            }
          });
          return;
        }
        this.clearModelRoot();

        // Wrap gltf.scene in a pivot Group so baked GLTF node transforms stay intact
        const pivot = new THREE.Group();
        pivot.add(gltf.scene);
        this.modelRoot = pivot;
        this.modelRoot.updateMatrixWorld(true);

        // Center and normalize scale for consistent museum framing
        const box = new THREE.Box3().setFromObject(this.modelRoot);
        const size = new THREE.Vector3();
        box.getSize(size);

        const maxDim = Math.max(size.x, size.y, size.z) || 1;
        const scale = 1.65 / maxDim;
        this.modelRoot.scale.setScalar(scale);

        // Enable realistic shadow casting/receiving on all loaded artifact meshes
        this.modelRoot.traverse((obj) => {
          if (obj.isMesh) {
            obj.castShadow = true;
            obj.receiveShadow = true;
          }
        });

        // Recenter at origin after scaling
        this.modelRoot.updateMatrixWorld(true);
        const scaledBox = new THREE.Box3().setFromObject(this.modelRoot);
        const scaledCenter = new THREE.Vector3();
        scaledBox.getCenter(scaledCenter);
        this.modelRoot.position.sub(scaledCenter);

        // Slight diagonal exhibit tilt if tall vertical weapon
        if (size.y > size.x * 1.8) {
          this.modelRoot.rotation.z = -0.18;
        }

        // Recompute bounds after centering and optional tilt so pedestal and camera never clip
        this.modelRoot.updateMatrixWorld(true);
        const finalBox = new THREE.Box3().setFromObject(this.modelRoot);
        const finalCenter = new THREE.Vector3();
        finalBox.getCenter(finalCenter);
        this.modelRoot.position.sub(finalCenter);
        this.modelRoot.updateMatrixWorld(true);
        finalBox.setFromObject(this.modelRoot);

        const pedestalY = finalBox.min.y - 0.1;
        if (this.pedestalRing) {
          this.pedestalRing.position.y = pedestalY;
        }
        if (this.shadowPlane) {
          this.shadowPlane.position.y = pedestalY - 0.005;
        }

        this.scene.add(this.modelRoot);

        // Compute optimal aspect-aware 3/4 camera framing using bounding sphere
        const sphere = new THREE.Sphere();
        if (!finalBox.isEmpty()) {
          finalBox.getBoundingSphere(sphere);
        } else {
          sphere.radius = 0.9;
        }
        const safeRadius = Number.isFinite(sphere.radius) && sphere.radius > 0.01 ? sphere.radius : 0.9;
        const vFov = THREE.MathUtils.degToRad(this.camera.fov);
        const cW = this.container.clientWidth || 720;
        const cH = this.container.clientHeight || 480;
        const aspect = Math.max(0.4, cW / cH);
        const hFov = 2 * Math.atan(Math.tan(vFov / 2) * aspect);
        const halfMinFov = Math.min(vFov, hFov) / 2;
        const fitDist = Math.max(2.15, (safeRadius / Math.sin(halfMinFov)) * 1.15);

        const dir = new THREE.Vector3(0.58, 0.22, 0.78).normalize();
        this.initialCameraPos.copy(dir.multiplyScalar(fitDist));
        this.initialTarget.set(0, 0, 0);
        this.controls.minDistance = Math.max(0.25, safeRadius * 0.45);
        this.controls.maxDistance = Math.max(10, fitDist * 3.5);
        this.camera.position.copy(this.initialCameraPos);
        this.controls.target.copy(this.initialTarget);
        this.controls.update();
        if (typeof this.controls.saveState === 'function') {
          this.controls.saveState();
        }
        this.handleResize();

        if (this.loadingEl) {
          this.loadingEl.classList.add('is-ready');
        }
      },
      (xhr) => {
        if (this.progressEl && xhr.total) {
          const pct = Math.min(99, Math.round((xhr.loaded / xhr.total) * 100));
          this.progressEl.textContent = `${pct}%`;
        }
      },
      (err) => {
        if (typeof console !== 'undefined' && console.error) {
          console.error('Maratha Astra GLBViewer load failure:', this.modelUrl, err);
        }
        const msg = typeof window.tJs === 'function' ? window.tJs('viewer.error_msg') : 'Unable to load 3D GLB/GLTF asset.';
        this.showError(msg);
      }
    );
  }

  clearModelRoot() {
    if (this.modelRoot && this.scene) {
      const texKeys = ['map', 'normalMap', 'roughnessMap', 'metalnessMap', 'aoMap', 'emissiveMap', 'alphaMap'];
      this.modelRoot.traverse((obj) => {
        if (obj.isMesh) {
          if (obj.geometry) obj.geometry.dispose();
          if (obj.material) {
            const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
            mats.forEach((m) => {
              texKeys.forEach((k) => {
                if (m[k] && typeof m[k].dispose === 'function') m[k].dispose();
              });
              if (typeof m.dispose === 'function') m.dispose();
            });
          }
        }
      });
      this.scene.remove(this.modelRoot);
      this.modelRoot = null;
    }
  }

  clearError() {
    if (!this.stageEl) return;
    const prev = this.stageEl.querySelector('.viewer-error-panel');
    if (prev) prev.remove();
  }

  showError(msg) {
    if (this.loadingEl) {
      this.loadingEl.classList.add('is-ready');
    }
    if (!this.stageEl) return;
    this.clearError();

    const panel = document.createElement('div');
    panel.className = 'viewer-error-panel';
    panel.setAttribute('role', 'alert');

    const title = document.createElement('strong');
    title.style.color = 'var(--gold-bright)';
    title.style.fontFamily = 'var(--font-display)';
    title.textContent = typeof window.tJs === 'function' ? window.tJs('viewer.error_title') : '3D Specimen Failed to Load';

    const copy = document.createElement('p');
    copy.style.margin = '0';
    copy.style.maxWidth = '380px';
    copy.style.fontSize = '0.9rem';
    copy.style.color = 'var(--ivory-soft)';
    copy.textContent = msg;

    const retryBtn = document.createElement('button');
    retryBtn.type = 'button';
    retryBtn.className = 'btn-tool';
    retryBtn.textContent = typeof window.tJs === 'function' ? window.tJs('viewer.retry') : 'Retry 3D Asset';
    retryBtn.addEventListener('click', () => {
      if (!this.renderer) {
        this.isInitialized = false;
        this.init();
      } else {
        this.loadModel();
      }
    });

    panel.appendChild(title);
    panel.appendChild(copy);
    panel.appendChild(retryBtn);
    this.stageEl.appendChild(panel);
  }

  resetCamera() {
    if (!this.camera || !this.controls) return;
    if (typeof this.controls.reset === 'function') {
      this.controls.reset();
    } else {
      this.camera.position.copy(this.initialCameraPos);
      this.controls.target.copy(this.initialTarget);
      this.controls.update();
    }
  }

  toggleAutoRotate() {
    if (!this.controls) return false;
    this.controls.autoRotate = !this.controls.autoRotate;
    return this.controls.autoRotate;
  }

  zoomStep(factor) {
    if (!this.camera || !this.controls) return;
    const offset = this.camera.position.clone().sub(this.controls.target);
    offset.multiplyScalar(factor);
    const len = offset.length();
    if (len >= this.controls.minDistance && len <= this.controls.maxDistance) {
      this.camera.position.copy(this.controls.target).add(offset);
      this.controls.update();
    }
  }

  toggleWireframe() {
    if (!this.modelRoot) return false;
    this.wireframeEnabled = !this.wireframeEnabled;
    this.modelRoot.traverse((obj) => {
      if (obj.isMesh && obj.material) {
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        mats.forEach((m) => {
          m.wireframe = this.wireframeEnabled;
        });
      }
    });
    return this.wireframeEnabled;
  }

  handleResize() {
    if (!this.renderer || !this.camera || !this.container) return;
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    if (!width || !height) return;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height);
  }

  pauseRender() {
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  resumeRender() {
    if (this.isDisposed || this.rafId !== null || document.hidden || !this.isVisible) return;
    this.animate();
  }

  animate() {
    if (this.isDisposed || document.hidden || !this.isVisible) {
      this.rafId = null;
      return;
    }
    this.rafId = requestAnimationFrame(() => this.animate());
    if (this.controls) this.controls.update();
    if (this.renderer && this.scene && this.camera) {
      this.renderer.render(this.scene, this.camera);
    }
  }

  dispose() {
    this.isDisposed = true;
    this.pauseRender();
    if (this.ioObserver) this.ioObserver.disconnect();
    if (this.visibilityHandler) {
      document.removeEventListener('visibilitychange', this.visibilityHandler);
    }
    if (this.resizeHandler) {
      window.removeEventListener('resize', this.resizeHandler);
      document.removeEventListener('fullscreenchange', this.resizeHandler);
      document.removeEventListener('webkitfullscreenchange', this.resizeHandler);
    }
    if (this.keyHandler && this.container) {
      this.container.removeEventListener('keydown', this.keyHandler);
    }
    if (this.keyLight && this.keyLight.shadow && this.keyLight.shadow.map) {
      this.keyLight.shadow.map.dispose();
      this.keyLight.shadow.map = null;
    }
    if (this.envRT) {
      this.envRT.dispose();
      this.envRT = null;
    }
    this.clearModelRoot();
    if (this.shadowPlane) {
      this.shadowPlane.geometry.dispose();
      this.shadowPlane.material.dispose();
      this.shadowPlane = null;
    }
    if (this.pedestalRing) {
      this.pedestalRing.geometry.dispose();
      this.pedestalRing.material.dispose();
      this.pedestalRing = null;
    }
    if (this.resizeObserver) this.resizeObserver.disconnect();
    if (this.controls) this.controls.dispose();
    if (this.renderer) {
      const domEl = this.renderer.domElement;
      if (domEl) {
        if (this.contextLostHandler) domEl.removeEventListener('webglcontextlost', this.contextLostHandler);
        if (this.contextRestoredHandler) domEl.removeEventListener('webglcontextrestored', this.contextRestoredHandler);
      }
      this.renderer.dispose();
      if (typeof this.renderer.forceContextLoss === 'function') {
        try { this.renderer.forceContextLoss(); } catch (_) {}
      }
      if (domEl && domEl.parentNode) {
        domEl.parentNode.removeChild(domEl);
      }
      this.renderer = null;
    }
  }
}

const viewerRegistry = new WeakMap();

export function mountAllGLBViewers(scope = document) {
  const nodes = scope.querySelectorAll('[data-glb-viewer]');
  nodes.forEach((el) => {
    if (!viewerRegistry.has(el)) {
      viewerRegistry.set(el, new MuseumGLBViewer(el));
    }
  });
}

export function getGLBViewer(el) {
  return viewerRegistry.get(el) || null;
}

export function disposeAllGLBViewers(scope = document) {
  const nodes = scope.querySelectorAll('[data-glb-viewer]');
  nodes.forEach((el) => {
    const viewer = viewerRegistry.get(el);
    if (viewer) {
      viewer.dispose();
      viewerRegistry.delete(el);
    }
  });
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => mountAllGLBViewers());
} else {
  mountAllGLBViewers();
}
