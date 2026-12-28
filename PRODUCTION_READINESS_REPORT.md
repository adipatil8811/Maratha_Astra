# MARATHA ASTRA — Production Readiness Report

**Audit Date:** 2026-12-28  
**Target Platform:** Render Web Service + Render PostgreSQL + Custom `.in` / `.com` Domain  
**Runtime:** Python 3.12.16 · Flask 3.1.3 · SQLAlchemy 2.1.10 · Werkzeug 3.1.9

> [!IMPORTANT]
> No visual redesign was performed. Existing Maratha Astra branding, dark stone / antique gold / bronze / saffron styling, historical archives, Three.js viewers, animations, and English/Marathi switching are preserved intact.

---

## Executive Summary

The repository is structurally strong and clean (~50.9 MB excluding `.venv`, `.env`, `instance/`, and caches — well under GitHub's 100 MB per-file and ~1 GB recommended repo limits). Automated verification passed **36 / 36 pytest tests** after fixing a real `TRUSTED_HOSTS` error-handler crash and several production gaps.

**Not yet ready for public launch until manual items are completed**, primarily:
1. Replacing the weak local admin password (must be ≥12 characters; enforced in production mode).
2. Provisioning Render PostgreSQL and setting production secrets (`SECRET_KEY`, `MARATHA_ADMIN_PASSWORD`, `TRUSTED_HOSTS`, `SITE_CANONICAL_ORIGIN`).
3. Addressing optional cleanup/enhancements (unused screenshots in `static/images/timeline/`, Battle of Nesari / Prataprao Gujar image gap, optional Hindi `hi` locale — currently only `en` and `mr` exist).

---

## 1. Backend Audit

| Area | Status | Findings & Notes |
|---|---|---|
| Flask entry (`app.py`) | **Hardened** | Application factory `create_app()`, `app = create_app()` for Gunicorn (`app:app`). Debug disabled when `MARATHA_ENV=production`. |
| Config (`config.py`) | **Hardened** | Rejects missing/placeholder/`<24`-char `SECRET_KEY` in production. Added `postgres://` → `postgresql://` normalization, PostgreSQL `pool_pre_ping`/`pool_recycle`, `TRUSTED_HOSTS`, and configurable `PROXY_FIX_HOPS`. |
| Blueprints (`routes/`) | **Verified** | `public_bp` and `admin_bp` (`/admin`). All `/admin/*` endpoints except `/admin/login` use `@login_required`. Global `CSRFProtect` protects all `POST` endpoints. |
| Session & Cookies | **Verified** | `HttpOnly=True`, `SameSite=Lax`, `Secure=True` in production, 8-hour permanent lifetime, `session_protection="strong"`, `session.clear()` on login/logout/password change. |
| Error Handling | **Fixed** | Added explicit `SecurityError` handler and guarded `request.url_root` in `inject_museum_globals()` (prevented untrusted `Host` headers from crashing into HTTP 500). |
| Payload Guards | **Added** | Global 64 MB limit retained for GLB uploads; added 64 KB cap on `POST /api/language` and `POST /admin/login`. |
| Health Check | **Verified** | `GET /health` executes `SELECT 1` and returns HTTP 200 JSON (or 503 on DB error). |

---

## 2. Database Audit

- **Current Engine:** SQLite (`instance/maratha_astra.db`, 952 KB `instance/` total).
- **Schema & Record Counts (Preserved — 0 rows deleted or altered):**
  - `weapon_artifacts`: 14 · `artifact_photos`: 14 · `warriors`: 30 · `forts`: 266 · `battles`: 15
  - `historical_periods`: 7 · `timeline_events`: 32 · `historical_locations`: 22 · `heritage_topics`: 9
  - `historical_documents`: 4 · `media_assets`: 203 · `admin_users`: 1
  - Join tables: `warrior_battles` (35), `warrior_forts` (46), `warrior_weapons` (31), `warrior_relations` (54), `fort_battles` (11)
  - AI 3D tables: `ai3d_bulk_batches` (0), `artifact_generation_jobs` (0)
- **PostgreSQL Readiness:**
  - `config.py` now normalizes `postgres://` → `postgresql://` for SQLAlchemy 2.x.
  - Added `pool_pre_ping: True` and `pool_recycle: 300` for non-SQLite connections.
  - Added `psycopg[binary]>=3.2.0,<4.0` to `requirements.txt`.
  - `migrations.py` already handles PostgreSQL boolean/timestamp DDL adjustments (`BOOLEAN NOT NULL DEFAULT FALSE`, `TIMESTAMP NULL`).
- **Persistence Risk on Render:** Render's filesystem is ephemeral on standard web services. **You must use Render PostgreSQL** (not SQLite) in production, and note that runtime uploads under `static/uploads/` and `static/generated_models/` will be lost on redeploy unless moved to a Render Persistent Disk or object storage (S3/R2).

---

## 3. Asset & 3D Model Audit

- **Total `static/` Size:** 50 MB (34 MB `static/assets/forts/` · 15 MB `static/images/` · 92 KB `static/models/`).
- **DB Reference Integrity:** **0 broken DB image/model references**, **0 case mismatches** across all 13 DB media columns.
- **Detail Page Integrity:** All **325 published detail pages** returned HTTP 200 with **0 broken `/static/` images**.
- **Timeline Unescaped URLs:** **0 broken images** on `/timeline` (initial regex scan saw `&amp;` entities which browsers unescape normally).
- **GLB Models (all small & individually lazy-loaded via `IntersectionObserver`):**
  - `static/models/bhala.glb` — 14.8 KB
  - `static/models/bichwa.glb` — 25.2 KB
  - `static/models/katar.glb` — 15.4 KB
  - `static/models/wagh_nakh.glb` — 29.3 KB
- **Oversized Images (>500 KB, 8 total — originals preserved):**
  1. `static/images/artifacts/logo.png` — **1921.3 KB** (1254×1254 PNG). Hidden by `.hero-bg-emblem { display: none; }` in `heritage.css`; **fixed to `loading="lazy"`** in `templates/index.html`. Recommend manual conversion to compressed WebP/PNG if ever unhidden.
  2. `static/assets/forts/underi.jpg` — 765.8 KB (1200×1600)
  3. `static/assets/forts/dhak-bahiri.jpg` — 640.5 KB (1200×2133)
  4. `static/assets/forts/songir-fort.jpg` — 539.1 KB (1200×2136)
  5. `static/assets/forts/takmak-fort.jpg` — 535.1 KB (1200×1722)
  6. `static/images/timeline/Battle of Pavan Khind .jpg` — 532.8 KB (960×1446)
  7. `static/assets/forts/revdanda-fort.jpg` — 521.1 KB (1200×1600)
  8. `static/assets/forts/ghosalegad-fort.jpg` — 505.4 KB (1200×2136)
- **Known Content Gaps / Unused Files (Not Deleted or Fabricated):**
  - No authentic image exists in the repository for **Battle of Nesari / Prataprao Gujar / Anandrao Makaji** (`prataprao-gujar` and `anandrao-makaji` are omitted from `/warriors` portrait grid until supplied).
  - Two macOS UI screenshots remain inside `static/images/timeline/` (`Screenshot 2026-12-26 at 7.24.27 PM.png`, `7.24.33 PM.png`) — require manual approval before deletion.
  - Note: Filename `static/images/warriors/eshwa Balaji Bajirao (Nanasaheb).jpg` is missing leading `P`, but matches `WARRIOR_LOCAL_PORTRAITS` exactly so it loads properly.

---

## 4. Frontend & Localization Audit

- **Languages:** **English (`en`)** and **Marathi (`mr`)** are implemented and tested (100% key parity verified by `test_translation_dictionaries_and_template_keys_complete`). **Hindi (`hi`) is NOT implemented** in the codebase (`SUPPORTED_LANGUAGES = ("en", "mr")`).
- **Search Fix:** Extended `/api/search` to match Marathi warrior and battle names via `matching_content_slugs`.
- **Responsive Layouts:** Verified breakpoints via CSS (`1100px`, `960px`, `860px`, `640px`, `420px`, `340px`); live viewport testing was **not performed** (no browser tool run).
- **Three.js / CSP:** Strict `script-src 'self'` with zero inline `<script>` tags and zero inline `on*=` event handlers. `glb_viewer.js` uses `IntersectionObserver` lazy init, WebGL context-lost recovery, and disposal on language swap.
- **Browser Console Errors:** **Not performed** in a headless browser; static audit confirms zero inline JS/handlers and valid module URLs.

---

## 5. SEO Audit

- **Robots & Sitemap:** `GET /robots.txt` (`Allow: /`, `Disallow: /admin/`, `/api/`, `/tiles/`, points to `sitemap.xml`) and `GET /sitemap.xml` (39,229 bytes covering all public exhibits).
- **Canonical URLs & Open Graph:** Present on all public templates via `templates/base.html` and `SITE_CANONICAL_ORIGIN`.
- **Alt Attributes:** **0 missing `alt` attributes** across sampled routes.
- **Fixes Applied:** Added unique `meta_description` to `templates/admin/login.html` and differentiated `templates/weapon_3d_viewer.html` from `templates/artifact_detail.html`.
- **Remaining:** Set `SITE_CANONICAL_ORIGIN=https://<your-domain>` in Render so canonical URLs and `sitemap.xml` always emit the custom domain.

---

## 6. Deployment Preparation & Critical Errors Fixed

### Critical / High Fixes Applied
1. **`TRUSTED_HOSTS` 500-crash bug (`app.py`):** Spoofed `Host` header caused `handle_400` → `inject_museum_globals()` → `request.url_root` to re-raise `SecurityError` as an HTTP 500. Fixed with dedicated `@app.errorhandler(SecurityError)` returning HTTP 400 and guarded `request.url_root`.
2. **Render PostgreSQL URI incompatibility (`config.py`):** Added `postgres://` → `postgresql://` rewrite and pool health options (`pool_pre_ping`, `pool_recycle`).
3. **Production missing WSGI/DB dependencies (`requirements.txt`):** Added `gunicorn>=23.0.0,<24.0` and `psycopg[binary]>=3.2.0,<4.0`; split dev deps into `requirements-dev.txt`.
4. **Weak production admin password guard (`seed_data.py`):** Enforces ≥12-character `MARATHA_ADMIN_PASSWORD` in production during initial seed or reset.
5. **Security & proxy readiness (`app.py`, `config.py`, `routes/admin.py`, `static/js/i18n.js`):** Added `PROXY_FIX_HOPS`, `TRUSTED_HOSTS`, structured auth audit logging, constant-time dummy password check for missing usernames, 64 KB cap on `/api/language` and `/admin/login`, `X-Permitted-Cross-Domain-Policies`, `Cross-Origin-Opener-Policy`, `Cache-Control` for versioned static assets, and `Secure` flag on `ma_lang` cookie over HTTPS.
6. **Added deployment artifacts:** `gunicorn.conf.py`, `Procfile`, `render.yaml`, updated `.env.example`, hardened `.gitignore`.

### Manual Tasks Requiring Your Approval
1. **Replace weak admin password** (local `.env` password is shorter than 12 characters — rotate to a unique 16+ char password before deploying).
2. **Initialize Git repository safely** (current folder is not a `.git` repo yet) and verify `.env`, `.venv/`, `instance/`, and `*.db` are ignored before first push.
3. **Decide on Hindi (`hi`) support:** Confirm if you want a full Hindi translation dictionary (`translations_hi.py`, `taxonomy_hi.py`, `content_hi.py`) added in a future phase.
4. **Approve deletion of unused screenshot files** in `static/images/timeline/` (`Screenshot 2026-12-26 at 7.24.27 PM.png`, `7.24.33 PM.png`).
5. **Approve lossy/WebP re-encoding** of the 8 images >500 KB (especially `static/images/artifacts/logo.png`).
6. **Provide Battle of Nesari / Prataprao Gujar image** if you want him displayed on `/warriors`.
7. **Run `pip-audit` in an environment with internet access** (sandbox has no outbound network).
8. **Create Render Web Service + PostgreSQL database + custom domain + Cloudflare DNS/WAF** and populate `sync: false` secrets.
9. **Test in a live browser** on desktop & mobile viewports (DevTools console, Three.js WebGL, Sketchfab embeds, language switching).

---

## 7. Test Status Summary

| Check | Result |
|---|---|
| `py_compile` (core modules + `gunicorn.conf.py`) | **PASSED** |
| `pip check` | **PASSED** (`No broken requirements found.`) |
| `pytest -v` (36 tests including new hardening tests) | **36 PASSED, 0 FAILED** |
| All 325 published detail pages + `/static/` image check | **PASSED (0 errors)** |
| Live browser / mobile viewport / console check | **NOT PERFORMED** (no browser runtime) |
| Online CVE scan (`pip-audit` / PyPI) | **NOT PERFORMED** (no outbound network in sandbox) |
| Live PostgreSQL integration test | **NOT PERFORMED** (no PostgreSQL instance in sandbox) |
| Render / Gunicorn live Linux container test | **NOT PERFORMED** (`gunicorn` not installed in local `.venv`) |
