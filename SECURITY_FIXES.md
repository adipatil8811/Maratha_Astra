# MARATHA ASTRA — Security Fixes Applied

All changes below were backed up first (outside the repository in scratch storage) and verified with `pytest` (**36 passed, 0 failed**).

| # | Fix | Files Modified / Added | Verification |
|---|---|---|---|
| 1 | Handled `SecurityError` from `TRUSTED_HOSTS` cleanly with HTTP 400 and guarded `request.url_root` in `inject_museum_globals()` | `app.py` | `test_trusted_hosts_blocks_spoofed_host` |
| 2 | Added `TRUSTED_HOSTS` allowlist & configurable `PROXY_FIX_HOPS` (`1` = Render, `2` = Cloudflare + Render) | `config.py`, `app.py` | `test_database_uri_and_trusted_hosts_helpers`, `test_trusted_hosts_blocks_spoofed_host` |
| 3 | Added `postgres://` → `postgresql://` URI normalization + `pool_pre_ping`/`pool_recycle` for PostgreSQL | `config.py` | `test_database_uri_and_trusted_hosts_helpers` |
| 4 | Enforced minimum 12-character `MARATHA_ADMIN_PASSWORD` in production seed/reset | `seed_data.py` | `test_production_rejects_short_admin_password` |
| 5 | Added 64 KB body size guard on `POST /api/language` and `POST /admin/login` (preserving 64 MB limit for admin GLB uploads) | `app.py` | `test_security_headers_payload_guard_and_seo_metadata` |
| 6 | Added constant-time dummy `scrypt` check when username is not found on `/admin/login` | `routes/admin.py` | `test_login_rate_limiting_and_password_change` |
| 7 | Added structured `maratha.security` logger for login success/failure/lockout, logout, and password changes (zero secrets logged) | `routes/admin.py` | Static review + test suite |
| 8 | Added `Cross-Origin-Opener-Policy: same-origin`, `X-Permitted-Cross-Domain-Policies: none`, and `Cache-Control` for versioned static assets (excluding `/static/uploads/`) | `app.py` | `test_security_headers_payload_guard_and_seo_metadata` |
| 9 | Appended `; Secure` to client-side `ma_lang` cookie on HTTPS origins | `static/js/i18n.js` | Static review |
| 10 | Extended `/api/search` to support Marathi warrior and battle queries | `routes/public.py` | `test_security_headers_payload_guard_and_seo_metadata` |
| 11 | Added `loading="lazy"` to hidden 1.9 MB `logo.png` and unique `meta_description` on `/admin/login` and `/artifacts/<slug>/3d` | `templates/index.html`, `templates/admin/login.html`, `templates/weapon_3d_viewer.html` | `test_security_headers_payload_guard_and_seo_metadata` |
| 12 | Added Gunicorn config, Render Blueprint, Procfile, prod `requirements.txt`, `requirements-dev.txt`, hardened `.gitignore` and `.env.example` | `gunicorn.conf.py`, `render.yaml`, `Procfile`, `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `.env.example` | `py_compile`, `pip check` |
| 13 | Added security regression test suite | `tests/test_security_hardening.py` | 4 new tests passing |
