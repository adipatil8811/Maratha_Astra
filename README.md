# MARATHA ASTRA — Digital Preservation of Maratha History, Heroism & Heritage

A Python Flask + SQLAlchemy + Jinja2 digital heritage museum uniting interactive 3D weapon exploration with comprehensive historical archives on the Maratha Empire, warriors, forts, battles, naval power, governance, and geography.

## Key Museum Sections

- **`/` Museum Hall**: Grand overview with curated highlights across 3D weapons, warriors, forts, and campaigns.
- **`/models` & `/artifacts/<slug>` — 3D Weapons Exhibition**: Interactive 3D exploration (`EXPLORE WEAPONS IN 3D`) supporting both Sketchfab embeds and local `.glb`/`.gltf` meshes via Three.js `OrbitControls`, archival museum photos, and origin distinctions.
- **`/warriors` & `/warriors/<slug>` — Great Maratha Warriors**: 30 documented historical dossiers (Chhatrapatis, Peshwas, commanders, naval admirals, women sovereigns, administrators, and diplomats) with role/era filters, visual provenance tags, historiography notes, life timelines, and linked battles/forts/weapons.
- **`/forts` & `/forts/<slug>` — Forts of the Maratha Empire**: 16 hill, coastal, and sea fortresses with real location photography, architectural notes, chronologies, and interactive Leaflet mini-maps.
- **`/battles` & `/battles/<slug>` — Historical Battles & Campaigns**: 15 documented land, siege, naval, and strategic campaigns separating verified facts from bakhar traditions.
- **`/empire` — The Maratha Empire**: Thematic historical essays and 7 chronological eras (1595–1818).
- **`/naval` — Maratha Naval History**: Armada development, Kanhoji Angre, coastal forts, *Gurab*/*Galbat* vessel engineering, and dastak sovereignty.
- **`/administration` — Administration, Culture & Documents**: Ashtapradhan Mandal, revenue/fort/military organization, and primary documents/seals (*Rajmudra*, *Treaty of Purandar*, *Ajnapatra*, *Mahadji Shinde's Modi Dispatch*).
- **`/timeline` — Interactive Historical Timeline**: Filterable chronological explorer (1594–1818) cross-linked to personalities, battles, and forts.
- **`/map` — Interactive Maratha Heritage Map**: Vendored Leaflet.js map with 22 verified historical sites across India.
- **`/about` — Source & Visual Provenance Methodology**: Documentation of archival sourcing standards.
- **`/admin` — Curator Studio**: Full CSRF-protected CRUD for 3D weapons, warriors, forts, battles, timeline events, map locations, heritage topics, historical documents, and reusable media assets.

## Running Locally

```zsh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

By default `app.py` runs with `FLASK_DEBUG=0`. Set `FLASK_DEBUG=1` only during local development.

Run automated tests:

```zsh
.venv/bin/python -m pytest -v
```

## Production Deployment Checklist

- Copy `.env.example` to `.env` (never commit `.env`).
- Set `MARATHA_ENV=production`, `FLASK_DEBUG=0`, `SESSION_COOKIE_SECURE=1`, and `PREFERRED_URL_SCHEME=https`.
- Set a strong unique `SECRET_KEY` (24+ random characters, e.g. `python -c "import secrets; print(secrets.token_hex(32))"`).
- Set a strong `MARATHA_ADMIN_PASSWORD` before initial seeding, or rotate an existing curator account via `/admin/security` (minimum 12 characters).
- Set `SITE_CANONICAL_ORIGIN=https://your-domain.example` for accurate canonical tags, Open Graph URLs, `/robots.txt`, and `/sitemap.xml`.
- Run behind a production WSGI server (such as Gunicorn) and HTTPS reverse proxy (Nginx/Cloudflare) with edge rate limiting (the built-in rate limiter is per-process in-memory).
- For multi-worker deployments, configure `DATABASE_URL` with PostgreSQL instead of SQLite.
- Health check endpoint: `GET /health` (verifies database connectivity).

## AI Image-to-3D Artifact Reconstruction

Curator Studio (`/admin/artifacts/<id>/edit`) includes an asynchronous **AI Image-to-3D Studio** supporting two verified cloud APIs (keeping heavy ML inference off the Flask server):

- **Tripo AI API v3 (Recommended, Pay-As-You-Go):** Set `AI_3D_PROVIDER=tripo` and `TRIPO_API_KEY=<your-key>`. Supports single-image (`POST /v3/generation/image-to-model`) and 2–4 view (`POST /v3/generation/multiview-to-model`) reconstruction with PBR GLB export (~$0.15–$0.30/model).
- **Meshy AI API v2 (Alternative):** Set `AI_3D_PROVIDER=meshy` and `MESHY_API_KEY=<your-key>`. Supports single-image (`POST /openapi/v2/image-to-3d`) and 1–4 multi-image (`POST /openapi/v2/multi-image-to-3d`) reconstruction with PBR GLB export (~20–30 credits/model on Pro+ plans).

Workflow: Upload front (and optional left/right/back/top) photos → **Generate 3D Model** (async background job with live status polling) → private staging (`instance/generated_models_staging/`) → **Preview Generated Model** (Three.js PBR viewer) → **Approve Model** → **Publish Model** (promotes GLB to `static/generated_models/` and displays an honest *"AI-Reconstructed 3D Approximation"* label). Original photographs are always preserved if generation fails or the generated model is deleted.

To convert existing artifacts in bulk, open **`/admin/ai-3d` (AI 3D Conversion)** inside Curator Studio. It audits photograph readiness (flagging missing or low-resolution images), shows estimated provider credits/cost requiring explicit confirmation before launching, processes queued jobs with bounded concurrency (`AI_3D_QUEUE_CONCURRENCY`, default `2`) and submission pacing (`AI_3D_MIN_SUBMIT_INTERVAL_SECONDS`, default `1.5`), skips already-converted artifacts automatically unless regeneration is requested, supports inline photo upload for missing images, cancels remaining queued items safely, and recovers interrupted jobs after server restarts.
