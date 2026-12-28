# MARATHA ASTRA — Secure Deployment Guide (Render + Cloudflare)

Combine this guide with [DEPLOYMENT_GUIDE.md](file:///Users/adityasachinpatil/Downloads/maratha-main%203/DEPLOYMENT_GUIDE.md) and [PRODUCTION_SECURITY_CHECKLIST.md](file:///Users/adityasachinpatil/Downloads/maratha-main%203/PRODUCTION_SECURITY_CHECKLIST.md).

## 1. Architecture

```text
Visitor → Cloudflare (HTTPS Full Strict, DDoS, WAF, Rate Limits, Bot Fight)
        → Render Web Service (Gunicorn gthread, ProxyFix hops=2, TRUSTED_HOSTS)
        → Render PostgreSQL (TLS connection, least-privilege app user, daily backups)
```

- **Without Cloudflare:** Set `PROXY_FIX_HOPS=1`.
- **With Cloudflare proxied (orange cloud):** Set `PROXY_FIX_HOPS=2` so `request.remote_addr` resolves to the visitor's real IP rather than a Cloudflare edge IP.

## 2. Cloudflare Configuration

1. **DNS:** Add `CNAME` records for `@` (flattened) and `www` pointing to `<service>.onrender.com` with **Proxy status: Proxied (orange cloud)**.
2. **SSL/TLS:** Mode = **Full (strict)**, **Always Use HTTPS = On**, **Minimum TLS = 1.2**, **HSTS** enabled carefully after verifying HTTPS works on all subdomains.
3. **WAF Rate Limiting Rules:**
   - Rule 1: `http.request.uri.path eq "/admin/login" and http.request.method eq "POST"` → 5 req / 1 min per IP → Block for 15 min.
   - Rule 2: `http.request.uri.path eq "/api/search"` → 60 req / 1 min per IP → Managed Challenge / Block.
   - Rule 3: `starts_with(http.request.uri.path, "/tiles/")` → 120 req / 1 min per IP → Throttle.
4. **Zero Trust MFA for `/admin/*` (Strongly Recommended):**
   - Put `/admin` and `/admin/*` behind **Cloudflare Access** with email OTP or Google SSO restricted solely to your curator email(s). This adds hardware/OTP-grade 2FA in front of Flask login without changing any site UX.
5. **Caching Rules:**
   - Cache `/static/*` (excluding `/static/uploads/*`) aggressively at edge.
   - **Bypass cache** for `/admin/*`, `/api/*`, and dynamic HTML pages containing CSRF tokens/language state.

## 3. Preventing `.onrender.com` Hostname Bypass

- After your custom domain is live and verified on Render, set:
  ```text
  TRUSTED_HOSTS=marathaastra.in,www.marathaastra.in
  SITE_CANONICAL_ORIGIN=https://marathaastra.in
  ```
- Any request sent directly to `https://<service>.onrender.com` will receive **HTTP 400 (`Bad Request: untrusted host header.`)** from Flask's `TRUSTED_HOSTS` validation + our `SecurityError` handler.

## 4. Database Least Privilege & Secrets

- Use the Render-managed PostgreSQL connection string stored exclusively as a Render secret env var (`fromDatabase` in `render.yaml`).
- Do **not** expose database URLs, `SECRET_KEY`, `TRIPO_API_KEY`, `MESHY_API_KEY`, or `CARTO_API_KEY` in Git, logs, or frontend code.
- Keep `MARATHA_RESET_ADMIN_PASSWORD=0` after initial setup.

## 5. Post-Deploy Verification Commands

```zsh
curl -sI https://marathaastra.in/ | grep -iE "strict-transport|content-security|x-frame|x-content-type|referrer-policy|cross-origin-opener|x-permitted"
curl -s  https://marathaastra.in/health
curl -s -o /dev/null -w "%{http_code}\n" -H "Host: spoofed.example" https://marathaastra.in/health
# Expected: 400
```
