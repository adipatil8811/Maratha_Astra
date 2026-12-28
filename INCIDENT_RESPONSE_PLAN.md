# MARATHA ASTRA — Incident Response Plan

## 1. Severity Classification
- **SEV-1 (Critical):** Suspected admin compromise, exposed `SECRET_KEY`/API key, unauthorized DB access, or active site defacement/malware.
- **SEV-2 (High):** Sustained DDoS/scraping outage, repeated `LOGIN_LOCKED` alerts, DB corruption, or broken TLS/domain.
- **SEV-3 (Medium):** Single broken exhibit, AI 3D provider outage, or minor CSP/rendering defect.

## 2. Immediate Containment (First 15 Minutes)
1. **Suspected Admin Compromise / Exposed Credentials:**
   - Rotate `SECRET_KEY` in Render env (immediately invalidates all active Flask sessions).
   - Rotate `MARATHA_ADMIN_PASSWORD` (set `MARATHA_RESET_ADMIN_PASSWORD=1` for one restart, then immediately back to `0`).
   - Rotate `TRIPO_API_KEY`, `MESHY_API_KEY`, and `CARTO_API_KEY` at each provider console.
   - Check Render logs for `LOGIN_SUCCESS`, `LOGIN_FAILURE`, `LOGIN_LOCKED`, and `PASSWORD_CHANGED` entries.
   - Temporarily block `/admin/*` at Cloudflare WAF or enable **Under Attack Mode**.
2. **DDoS / Automated Traffic Spike:**
   - Enable Cloudflare **Under Attack Mode** and tighten WAF rate limits on `/admin/login`, `/api/search`, `/tiles/*`.
3. **Bad Deployment / Data Bug:**
   - Render Dashboard → **Deploys → Rollback** to the last known-good deploy immediately.
   - Do **not** run destructive SQL commands without exporting a backup first.

## 3. Investigation & Eradication
- Export relevant Render HTTP & `maratha.security` logs before log retention expires.
- Verify database integrity and check recent rows in `weapon_artifacts`, `warriors`, `forts`, `battles`, `media_assets`, and `admin_users` (`updated_at`/`created_at`).
- Check GitHub repository commit history and Render env var audit history.
- Patch root cause, add regression test in `tests/`, and redeploy.

## 4. Recovery & Post-Incident Review
- Restore PostgreSQL from verified backup if data was tampered with (see `BACKUP_AND_RECOVERY_GUIDE.md`).
- Confirm `/health` returns 200 and verify login with new credentials only.
- Document timeline, root cause, affected records, and preventive action within 48 hours.
