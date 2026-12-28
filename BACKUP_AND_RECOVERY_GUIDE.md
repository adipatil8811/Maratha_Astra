# MARATHA ASTRA — Backup & Recovery Guide

> [!CAUTION]
> Never commit `.db`, `.sql`, `.dump`, or `.bak` backup files to Git. Store encrypted backups in private object storage or an encrypted local drive.

---

## 1. Local SQLite Backup (Before Any Local Change)

Use SQLite's online backup API (safe even while the app runs):

```zsh
mkdir -p backups
.venv/bin/python -c "import sqlite3, datetime; dst='backups/maratha_astra_' + datetime.date.today().isoformat() + '.db'; src=sqlite3.connect('instance/maratha_astra.db'); out=sqlite3.connect(dst); src.backup(out); out.close(); src.close(); print('Backed up to', dst)"
```

Verify backup integrity:

```zsh
.venv/bin/python -c "import sqlite3, glob; p=sorted(glob.glob('backups/*.db'))[-1]; c=sqlite3.connect(p); print(c.execute('PRAGMA integrity_check').fetchall()); print('weapons:', c.execute('SELECT COUNT(*) FROM weapon_artifacts').fetchone()[0], 'warriors:', c.execute('SELECT COUNT(*) FROM warriors').fetchone()[0], 'forts:', c.execute('SELECT COUNT(*) FROM forts').fetchone()[0])"
```

---

## 2. Production Render PostgreSQL Backup

1. Enable **Render Managed PostgreSQL automated backups** (daily backups + Point-in-Time Recovery if on Pro plan).
2. Manual logical backup before major releases/migrations (run from trusted machine with `pg_dump` installed):

```zsh
export PG_URL="<paste Render External Database URL>"
pg_dump --format=custom --no-owner --no-acl --file="backups/maratha_astra_$(date +%Y%m%d).dump" "$PG_URL"
```

*(Clear `PG_URL` afterward: `unset PG_URL`.)*

---

## 3. Restoring PostgreSQL from Backup

1. Stop or place the web service in maintenance mode (or restore into a **fresh staging PostgreSQL database** first to verify!).
2. Restore:

```zsh
pg_restore --clean --if-exists --no-owner --no-acl --dbname="<target-db-url>" backups/maratha_astra_YYYYMMDD.dump
```

3. Verify row counts (`weapon_artifacts`, `warriors`, `forts`, `battles`, `timeline_events`, `media_assets`, `admin_users`), then point `DATABASE_URL` or resume traffic and check `GET /health`.

---

## 4. Safe SQLite → PostgreSQL Migration Strategy

Because `seed_database()` and `seed_heritage_database()` are **idempotent**, a fresh Render PostgreSQL database will automatically create all tables and populate the full curated seed dataset (14 weapons, 30 warriors, 266 forts, 15 battles, 32 timeline events, 22 map locations, 203 media assets, 7 periods, 9 topics, 4 documents) on first boot!

- **If you have NO custom admin edits yet:** Simply deploy with Render PostgreSQL — automatic seeding populates everything with zero risk.
- **If you have custom edits in local SQLite:** Export edited rows via JSON/CSV or `pgloader` into PostgreSQL **after** `db.create_all()` creates the schema, test on a staging PostgreSQL DB first, and never delete `instance/maratha_astra.db` until verified.

---

## 5. Media & Runtime Uploads Backup

- Core museum assets live in `static/` (version-controlled in Git).
- Runtime curator uploads live in `static/uploads/` and `static/generated_models/`. Attach a Render Persistent Disk or back up to S3/Cloudflare R2 separately from PostgreSQL.
