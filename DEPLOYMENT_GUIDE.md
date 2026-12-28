# MARATHA ASTRA — Deployment Guide (Render + Custom Domain)

This guide deploys Maratha Astra safely to **Render** with **PostgreSQL** and a custom `.in` or `.com` domain.

---

## 1. Prerequisites

- GitHub repository (private recommended while finalizing content; enable GitHub 2FA & secret scanning).
- Render account (Starter web service + Basic PostgreSQL recommended for production reliability).
- Custom `.in` or `.com` domain (optionally managed through Cloudflare DNS/WAF).

---

## 2. Prepare Git Repository Safely

> [!CAUTION]
> Confirm `.env`, `.venv/`, `instance/`, `*.db`, and any backups are **never** staged or committed.

```zsh
git init
git status
# Verify .env, .venv/, instance/, and *.db do NOT appear under untracked files!
git add .
git commit -m "Prepare Maratha Astra for Render production deployment"
```

Push to GitHub (never include secrets in commit messages, READMEs, or issues).

---

## 3. Deploy Using Render Blueprint (`render.yaml`)

1. In the Render Dashboard, click **New + → Blueprint**.
2. Select your GitHub repository containing `render.yaml`.
3. Render automatically creates:
   - **Web Service:** `maratha-astra` (Python 3.12.8, `pip install -r requirements.txt`, `gunicorn -c gunicorn.conf.py app:app`, health check `/health`).
   - **PostgreSQL Database:** `maratha-astra-db` (`DATABASE_URL` linked automatically).
   - **Auto-generated `SECRET_KEY`**.
4. Enter these required environment variables (`sync: false` in `render.yaml`):

| Variable | Example Value | Notes |
|---|---|---|
| `MARATHA_ADMIN_PASSWORD` | *(strong 16+ char password)* | Required on first boot in production (≥12 chars enforced). Change to `0` reset afterward. |
| `SITE_CANONICAL_ORIGIN` | `https://marathaastra.in` | Exact HTTPS origin (no trailing slash). |
| `TRUSTED_HOSTS` | `marathaastra.in,www.marathaastra.in` | Blocks spoofed `Host` headers and `*.onrender.com` bypasses after custom domain is active. |
| `PROXY_FIX_HOPS` | `1` (or `2` with Cloudflare proxy) | Ensures accurate HTTPS detection and client IP for rate limiting. |
| `TRIPO_API_KEY` | *(optional)* | Server-side only, if using AI 3D reconstruction. |
| `MESHY_API_KEY` | *(optional)* | Server-side only, if using Meshy AI. |
| `CARTO_API_KEY` | *(optional)* | Server-side only for `/tiles/` map proxy. |

> [!TIP]
> Before attaching your custom domain, temporarily include your Render hostname (e.g. `maratha-astra.onrender.com`) in `TRUSTED_HOSTS` to verify the first deploy. Remove it once your custom domain DNS is verified and active.

5. After first successful login at `/admin/login`:
   - Clear `MARATHA_ADMIN_PASSWORD` from Render env (optional) and confirm `MARATHA_RESET_ADMIN_PASSWORD=0`.
   - Confirm `/health` returns `{"status":"ok"}`.
   - Confirm `/sitemap.xml` and `/robots.txt` use `https://marathaastra.in`.

---

## 4. Custom Domain (`.in` / `.com`) Setup

1. Render Dashboard → `maratha-astra` → **Settings → Custom Domains → Add Custom Domain**.
2. Add both root (`marathaastra.in`) and `www.marathaastra.in`.
3. Add the DNS records Render shows at your registrar (or Cloudflare):
   - Root `@` → `ALIAS`/`ANAME` (or Cloudflare flattened `CNAME`) to your Render hostname.
   - `www` → `CNAME` to `<your-service>.onrender.com`.
4. Wait for Render TLS certificate provisioning, verify `https://` redirect works, then lock `TRUSTED_HOSTS` strictly to `marathaastra.in,www.marathaastra.in`.

---

## 5. Runtime Storage Note

Standard Render web services use an **ephemeral filesystem**.
- All core museum data lives safely in **Render PostgreSQL**.
- Existing static images and GLB models are committed under `static/` and served reliably.
- Any **new uploads** made through `/admin` (`static/uploads/`, `static/generated_models/`) will be wiped on redeploy unless you attach a **Render Persistent Disk** or migrate uploads to S3/Cloudflare R2.

---

## 6. Updates & Rollbacks

- Push to your production branch (`main`) → Render builds and checks `/health` before switching traffic.
- If a deploy fails or misbehaves: Render Dashboard → **Events / Deploys → Rollback** to the previous healthy release.
- Always back up PostgreSQL before running schema/data changes (see [BACKUP_AND_RECOVERY_GUIDE.md](file:///Users/adityasachinpatil/Downloads/maratha-main%203/BACKUP_AND_RECOVERY_GUIDE.md)).

---

## 7. Local Gunicorn Test (Linux / macOS after installing prod deps)

```zsh
.venv/bin/python -m pip install -r requirements.txt
PORT=8000 .venv/bin/gunicorn -c gunicorn.conf.py app:app
```
