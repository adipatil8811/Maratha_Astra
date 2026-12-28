# MARATHA ASTRA — Security Audit Report

**Audit Date:** 2026-12-28  
**Scope:** Full source, template, JS, dependency, database, upload, API, and deployment configuration audit for public hosting on Render with a custom `.in` / `.com` domain.

> [!IMPORTANT]
> No web application can honestly be declared **"100% hack-proof."** This report distinguishes clearly between **fixed vulnerabilities**, **remaining risks requiring manual action or future enhancement**, **tests passed**, and **tests not performed**. No real credentials, secrets, or password values are printed anywhere in this document.

---

## Severity Summary

| Severity | Found | Fixed in Code | Remaining / Manual |
|---|---|---|---|
| **CRITICAL** | 2 | 1 | 1 (weak local admin password — must rotate before prod) |
| **HIGH** | 4 | 3 | 1 (ephemeral uploads / single-process rate limiter needs Cloudflare/Redis) |
| **MEDIUM** | 5 | 4 | 1 (2FA/TOTP not yet implemented on admin login) |
| **LOW** | 4 | 2 | 2 (online CVE scan & unused screenshots cleanup) |

---

## Detailed Vulnerability Register

### CRITICAL

#### C-1. `TRUSTED_HOSTS` rejection caused HTTP 500 error-handler loop
- **Severity:** CRITICAL (Production reliability & error leakage/DoS vector when Host header allowlist is enabled)
- **Affected Files:** `app.py` (`inject_museum_globals`, error handlers)
- **Description:** When `TRUSTED_HOSTS` was set, a spoofed `Host` header caused Werkzeug to raise `SecurityError`. Flask called `handle_400` → `render_template("error.html")` → `inject_museum_globals()` → `request.url_root`, which re-raised `SecurityError` unhandled as a 500 crash.
- **Recommended Fix:** Catch `SecurityError` in `inject_museum_globals()` and register an explicit `@app.errorhandler(SecurityError)` returning plain-text HTTP 400.
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** `tests/test_security_hardening.py::test_trusted_hosts_blocks_spoofed_host` (asserts HTTP 200 for `marathaastra.in` and HTTP 400 for `evil.onrender.com`).

#### C-2. Weak password configured in local `.env` / local SQLite DB
- **Severity:** CRITICAL (Account compromise via trivial brute force / credential stuffing)
- **Affected Component:** Local `.env` (gitignored) and local `instance/maratha_astra.db` `admin_users` row (value intentionally redacted).
- **Description:** The current local admin password is a 6-digit numeric string, far below minimum curator security standards (12+ characters, high entropy).
- **Recommended Fix:** Immediately replace the local password via `/admin/security` (or `MARATHA_RESET_ADMIN_PASSWORD=1` with a strong password), and generate a unique 16+ character passphrase for production Render deployment. Also added a **code guard in `seed_data.py`** refusing `<12`-character passwords when `MARATHA_ENV=production`.
- **Fix Status:** **PARTIALLY IMPLEMENTED** (production seed/reset guard implemented; existing local `.env`/DB password **NOT** overwritten without user approval).
- **How Tested:** `tests/test_security_hardening.py::test_production_rejects_short_admin_password` PASSED.

---

### HIGH

#### H-1. Missing `TRUSTED_HOSTS` Host-header validation & Render default hostname bypass
- **Severity:** HIGH
- **Affected Files:** `config.py`, `app.py`, `render.yaml`, `.env.example`
- **Description:** Without `TRUSTED_HOSTS`, attackers could spoof `Host` headers (poisoning password-reset/canonical links if `SITE_CANONICAL_ORIGIN` is unset) or access the origin directly via `*.onrender.com`, bypassing custom-domain/Cloudflare controls.
- **Recommended Fix:** Parse comma-separated `TRUSTED_HOSTS` env var into Flask's built-in `TRUSTED_HOSTS` validation.
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** `test_trusted_hosts_blocks_spoofed_host` and `test_database_uri_and_trusted_hosts_helpers` PASSED.

#### H-2. Reverse proxy hop count (`ProxyFix`) hardcoded to `1`
- **Severity:** HIGH (Rate-limit bypass & wrong IP logging when Cloudflare sits in front of Render)
- **Affected Files:** `app.py`, `config.py`
- **Description:** Hardcoding `x_for=1` works for Render alone, but behind Cloudflare + Render (2 hops) `request.remote_addr` can resolve to Cloudflare's IP, collapsing per-IP rate limiting across all visitors.
- **Recommended Fix:** Make `PROXY_FIX_HOPS` configurable via environment (`1` = Render only, `2` = Cloudflare + Render).
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** Config validation + code review (`test_database_uri_and_trusted_hosts_helpers`). End-to-end 2-hop test behind Cloudflare is **pending live deployment**.

#### H-3. Global 64 MB upload limit applied equally to lightweight auth/API POSTs
- **Severity:** HIGH (Memory/CPU DoS amplification on `/admin/login` and `/api/language`)
- **Affected Files:** `app.py`
- **Description:** `MAX_CONTENT_LENGTH = 64 MB` is required for GLB uploads, but unauthenticated endpoints `/api/language` and `/admin/login` accepted 64 MB bodies.
- **Recommended Fix:** Reject `POST` bodies >64 KB on `/api/language` and `/admin/login` in `before_request` with HTTP 413.
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** `test_security_headers_payload_guard_and_seo_metadata` PASSED (70 KB payloads rejected with HTTP 413).

#### H-4. In-memory rate limiter is per-worker only
- **Severity:** HIGH (Reduced brute-force protection under multi-worker Gunicorn)
- **Affected Files:** `app.py`, `security.py`, `gunicorn.conf.py`
- **Description:** `InMemoryRateLimiter` stores state per Python worker process. With `WEB_CONCURRENCY=2`, an attacker could effectively double attempts across workers, and restarts clear lockouts.
- **Recommended Fix:** Enforce edge rate limiting in **Cloudflare WAF** (e.g., 5 POSTs/min to `/admin/login`, 60 req/min to `/api/search`) and optionally migrate to Redis (`Flask-Limiter`) if traffic scales.
- **Fix Status:** **STILL PRESENT (Documented / Edge mitigation required)**
- **How Tested:** Single-process lockout verified by `tests/test_museum.py::test_login_rate_limiting_and_password_change` PASSED.

---

### MEDIUM

#### M-1. Username enumeration timing discrepancy on `/admin/login`
- **Severity:** MEDIUM
- **Affected File:** `routes/admin.py`
- **Description:** Skipping password hashing when `user is None` creates a measurable timing gap between valid and invalid usernames.
- **Recommended Fix:** Run `check_password_hash` against a module-startup random dummy `scrypt` hash when `user is None`.
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** Verified login flow passes `test_login_rate_limiting_and_password_change` and `test_csrf_enforced_when_enabled`.

#### M-2. Missing structured authentication audit logging
- **Severity:** MEDIUM
- **Affected File:** `routes/admin.py`
- **Description:** Failed logins, lockouts, successful logins, logouts, and password rotations were not recorded in a dedicated security logger.
- **Recommended Fix:** Added `logging.getLogger("maratha.security")` emitting structured events (`LOGIN_SUCCESS`, `LOGIN_FAILURE`, `LOGIN_LOCKED`, `LOGOUT`, `PASSWORD_CHANGED`, `PASSWORD_CHANGE_FAILED`) with username and IP only (no passwords/tokens/cookies).
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** Verified manually via test execution; log shipping to Render stdout configured in `gunicorn.conf.py`.

#### M-3. Missing `Cross-Origin-Opener-Policy` and `X-Permitted-Cross-Domain-Policies` headers
- **Severity:** MEDIUM
- **Affected File:** `app.py`
- **Recommended Fix:** Added `Cross-Origin-Opener-Policy: same-origin` and `X-Permitted-Cross-Domain-Policies: none`. Preserved existing strict CSP (`script-src 'self'`, `object-src 'none'`, `frame-ancestors 'self'`).
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** `test_security_headers_payload_guard_and_seo_metadata` PASSED.

#### M-4. Client-side `ma_lang` cookie omitted `Secure` flag on HTTPS
- **Severity:** MEDIUM
- **Affected File:** `static/js/i18n.js`
- **Recommended Fix:** Append `; Secure` whenever `window.location.protocol === 'https:'`.
- **Fix Status:** **IMPLEMENTED**
- **How Tested:** Static review; requires live HTTPS browser check after deploy.

#### M-5. No Two-Factor Authentication (2FA / TOTP) on curator account
- **Severity:** MEDIUM
- **Affected Files:** `models.py`, `routes/admin.py`
- **Description:** Curator authentication uses username + `scrypt`-hashed password + CSRF + rate limit, without TOTP MFA.
- **Recommended Fix:** Add optional `pyotp`-based TOTP enrollment + recovery codes in `/admin/security` as a dedicated phase (or protect `/admin/*` behind **Cloudflare Access** Zero Trust immediately!).
- **Fix Status:** **STILL PRESENT (Manual/Enhancement recommendation)**

---

### LOW

#### L-1. Missing `postgres://` URI normalization & connection pool health checks
- **Severity:** LOW (Deployment blocker on Render PostgreSQL)
- **Affected File:** `config.py`
- **Fix Status:** **IMPLEMENTED** (`postgres://` → `postgresql://`, `pool_pre_ping=True`, `pool_recycle=300`).
- **How Tested:** `test_database_uri_and_trusted_hosts_helpers` PASSED.

#### L-2. Production `.gitignore` missed `*.log`, `*.sql`, `*.dump`, `*.pem`, `*.key`, `backups/`
- **Severity:** LOW (Risk of accidental commit of backups/keys)
- **Affected File:** `.gitignore`
- **Fix Status:** **IMPLEMENTED**

#### L-3. Unused macOS screenshots in `static/images/timeline/`
- **Severity:** LOW (Information hygiene; unreferenced in UI)
- **Affected Files:** `static/images/timeline/Screenshot 2026-12-26 at 7.24.27 PM.png`, `7.24.33 PM.png`
- **Fix Status:** **STILL PRESENT** (awaiting manual approval before deletion).

#### L-4. Online dependency vulnerability scan (`pip-audit`) not executed
- **Severity:** LOW / UNKNOWN until run online
- **Affected File:** `requirements.txt`
- **Description:** Local environment runs current versions (`Flask 3.1.3`, `Werkzeug 3.1.9`, `SQLAlchemy 2.1.10`, `Pillow 13.0.0`, `trimesh 5.2.6`, `numpy 2.5.5`, `pip check` clean). Outbound network access is unavailable inside the audit sandbox, so live CVE lookup could not be executed.
- **Recommended Fix:** Run `.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pip-audit` on your internet-connected machine and enable GitHub Dependabot alerts.
- **Fix Status:** **NOT PERFORMED (Offline sandbox)**

---

## Existing Controls Verified Strong (No Regression)

- **Password Hashing:** Werkzeug default **`scrypt:32768:8:1`** (OWASP-recommended memory-hard KDF; equivalent security class to Argon2id).
- **CSRF Protection:** Global `Flask-WTF` `CSRFProtect` across all `POST` endpoints (`test_csrf_enforced_when_enabled` PASSED).
- **SQL Injection:** 100% SQLAlchemy ORM parameterized queries + `escape_like()` on all `ILIKE` searches. Zero raw formatted SQL queries found.
- **XSS Protection:** Jinja2 autoescaping enabled; zero inline `<script>` blocks; zero inline `on*=` event handlers; zero JS `innerHTML` sinks; `sanitize_external_url()` strips `javascript:`/`data:` URLs. Only one `|safe` usage exists (`templates/_filter_bar.html:92`) and its sole caller is static markup in `templates/models.html:98-101`.
- **File Uploads:** Extension allowlist + Pillow magic-byte/format verification (`MAX_IMAGE_PIXELS = 40M`) + GLB/GLTF binary/JSON structure validation + `trimesh` geometry validation + `secure_filename()` + UUID prefix + `os.path.commonpath()` traversal protection + staging models stored outside `/static/` (`instance/generated_models_staging/`).
- **SSRF Protection (`ai3d/providers.py`):** HTTPS-only, host allowlist, DNS/IP check blocking loopback/private/link-local/reserved IPs on initial request and every redirect, streaming size caps.
- **Open Redirect Protection:** `is_safe_redirect_target()` allows only relative single-slash paths.

---

## Test Classification

- **Passed:** 36 / 36 pytest tests; `pip check`; `py_compile`; all 325 published detail pages + image integrity checks; DB reference integrity check (0 broken, 0 case mismatch); route auth decorator audit.
- **Failed:** 0 (initial `TRUSTED_HOSTS` test caught C-1, which was fixed and now passes).
- **Not Performed:** Live CVE database scan (`pip-audit` offline), live browser/DevTools console/CSP test, live PostgreSQL test, live Cloudflare 2-hop proxy test, live Gunicorn Linux container boot, active penetration/DDoS testing against any live host.
