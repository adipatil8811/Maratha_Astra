# MARATHA ASTRA — Production Security Checklist

Check off every item before switching DNS to public traffic.

## Secrets & Accounts
- [ ] Local weak admin password replaced with a unique 12+ character passphrase.
- [ ] Production `MARATHA_ADMIN_PASSWORD` is 16+ characters, unique, stored in a password manager (NOT in Git).
- [ ] `MARATHA_RESET_ADMIN_PASSWORD=0` after initial admin bootstrap.
- [ ] `SECRET_KEY` is unique, random, ≥32 characters (`generateValue: true` on Render).
- [ ] GitHub account has **2FA enabled** and **Secret Scanning + Push Protection** enabled.
- [ ] `.env`, `.venv/`, `instance/`, `*.db`, `*.sql`, `*.bak`, `*.key`, `*.pem` confirmed excluded from Git (`git status`).
- [ ] API keys (`TRIPO_API_KEY`, `MESHY_API_KEY`, `CARTO_API_KEY`) set only in Render env, never in frontend JS.

## Runtime & Transport Security
- [ ] `MARATHA_ENV=production` and `FLASK_DEBUG=0`.
- [ ] `SESSION_COOKIE_SECURE=1` and `PREFERRED_URL_SCHEME=https`.
- [ ] `SITE_CANONICAL_ORIGIN=https://<your-domain>` (no trailing slash).
- [ ] `TRUSTED_HOSTS=<your-domain>,www.<your-domain>` (remove `*.onrender.com` after DNS cutover).
- [ ] `PROXY_FIX_HOPS=1` (Render direct) or `2` (Cloudflare orange cloud → Render).
- [ ] `GET /health` returns HTTP 200 `{"status":"ok"}`.
- [ ] `GET /admin/login` over spoofed `Host` header returns HTTP 400.

## Cloudflare Edge Protection (Recommended)
- [ ] Proxy DNS (`A`/`CNAME`) set to **Proxied (orange cloud)**.
- [ ] SSL/TLS mode set to **Full (strict)**.
- [ ] **Always Use HTTPS** + **Minimum TLS Version 1.2** enabled.
- [ ] **Bot Fight Mode** enabled (verify it does not block Sketchfab/Google crawlers).
- [ ] **Rate Limiting rules**:
  - `POST /admin/login`: max 5 requests / 1 min per IP → Block / Managed Challenge 15 min.
  - `GET /api/search`: max 60 requests / 1 min per IP → Throttle.
  - `GET /tiles/*`: max 120 requests / 1 min per IP → Throttle.
- [ ] Optional (strongly recommended): Protect `/admin/*` behind **Cloudflare Access (Zero Trust)** with email OTP/SSO MFA — adds 2FA without modifying Flask login!

## Dependencies & Monitoring
- [ ] Run `pip install -r requirements-dev.txt && pip-audit` on an internet-connected machine.
- [ ] Enable **Dependabot** alerts on GitHub.
- [ ] Configure Render log drains or alerts on `LOGIN_LOCKED` / HTTP 5xx spikes.
- [ ] Enable **Render PostgreSQL automated backups** and test one restore (see `BACKUP_AND_RECOVERY_GUIDE.md`).

## Browser Verification (Post-Deploy)
- [ ] Open DevTools Console on `/`, `/models`, `/artifacts/bhala/3d`, `/warriors`, `/forts`, `/battles`, `/timeline`, `/admin/login`: confirm **0 CSP violations** and **0 JS errors**.
- [ ] Confirm Sketchfab embeds, Three.js `.glb` models, Google Fonts, and Leaflet fort maps load properly.
- [ ] Confirm Marathi & English switching persists across reload and sets `Secure` cookie on HTTPS.
