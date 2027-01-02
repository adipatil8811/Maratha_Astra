# MARATHA ASTRA — Digital Preservation of Maratha History, Heroism & Heritage

A Python Flask + SQLAlchemy + Jinja2 digital heritage museum uniting interactive 3D weapon exploration with comprehensive historical archives on the Maratha Empire, warriors, forts, battles, naval power, governance, and geography.


# 🏛️ MARATHA ASTRA
### Digital Preservation of Maratha History, Heroism & Heritage

## 🚀 Live Demo

**Maratha Astra – Digital Heritage Museum**

Explore the rich military heritage of the Maratha Empire through an interactive digital museum.

🌐 **Live Website:** [https://maratha-astra.onrender.com](https://maratha-astra.onrender.com)

**Deployment:** Render

---

## 📖 About the Project

Maratha Astra is a comprehensive digital heritage museum dedicated to preserving, documenting, and showcasing the history, military achievements, cultural legacy, and geographical heritage of the Maratha Empire.

Built using Python Flask, SQLAlchemy, Jinja2, JavaScript, and Three.js, the platform combines historical archives with modern interactive technologies.

Visitors can explore historical weapons through 3D visualization, discover documented warriors, investigate historic battles, explore forts and naval history, and navigate an interconnected historical timeline and heritage map.

The project aims to make Maratha history accessible through digital preservation, interactive storytelling, and historical documentation.

---

## 🏛️ Key Museum Sections

### 1. Museum Hall
- Grand overview of Maratha heritage.
- Curated highlights of weapons, warriors, forts, and campaigns.
- Interactive navigation across museum sections.

### 2. 3D Weapons Exhibition
**Routes:** `/models` and `/artifacts/<slug>`

- Interactive 3D weapon exploration.
- Three.js rendering with OrbitControls.
- Supports local `.glb` and `.gltf` models.
- Sketchfab 3D model embeds.
- Historical weapon photographs and origin distinctions.
- Individual artifact detail pages.

### 3. Great Maratha Warriors
**Routes:** `/warriors` and `/warriors/<slug>`

- 30 documented historical dossiers.
- Chhatrapatis, Peshwas, commanders, naval admirals, women sovereigns, administrators, and diplomats.
- Role and era filters.
- Historical timelines and historiography notes.
- Linked battles, forts, and weapons.

### 4. Forts of the Maratha Empire
**Routes:** `/forts` and `/forts/<slug>`

- 16 documented hill, coastal, and sea fortresses.
- Historical photography.
- Architectural descriptions and chronologies.
- Interactive Leaflet mini-maps.

### 5. Historical Battles & Campaigns
**Routes:** `/battles` and `/battles/<slug>`

- 15 documented battles and campaigns.
- Land battles, sieges, naval engagements, and strategic campaigns.
- Distinction between verified historical facts and bakhar traditions.

### 6. The Maratha Empire
**Route:** `/empire`

- Historical essays and documentation.
- Seven chronological eras covering 1595–1818.
- Political, military, and cultural developments.

### 7. Maratha Naval History
**Route:** `/naval`

- Development of Maratha naval power.
- Kanhoji Angre and maritime leadership.
- Coastal fortifications.
- Gurab and Galbat vessel engineering.
- Dastak and maritime sovereignty.

### 8. Administration, Culture & Documents
**Route:** `/administration`

- Ashtapradhan Mandal.
- Revenue, military, and fort administration.
- Historical documents and seals.
- Rajmudra, Treaty of Purandar, Ajnapatra, and Mahadji Shinde's Modi Dispatch.

### 9. Interactive Historical Timeline
**Route:** `/timeline`

- Chronological historical explorer (1594–1818).
- Filterable historical events.
- Cross-linked warriors, battles, and forts.

### 10. Interactive Maratha Heritage Map
**Route:** `/map`

- 22 documented historical sites across India.
- Interactive Leaflet.js mapping.
- Geographical exploration of Maratha heritage.

### 11. Sources & Visual Provenance
**Route:** `/about`

- Historical sourcing methodology.
- Archival documentation standards.
- Visual provenance and historical research notes.

### 12. Curator Studio – Admin Dashboard
**Route:** `/admin`

- Secure administrative dashboard.
- CSRF-protected CRUD operations.
- Manage weapons, warriors, forts, battles, timeline events, map locations, heritage topics, documents, and reusable media assets.

---

## 🤖 AI Image-to-3D Artifact Reconstruction

Maratha Astra includes an AI-powered Image-to-3D Studio inside Curator Studio.

It enables curators to reconstruct approximate 3D representations of historical artifacts using reference photographs.

### Supported AI Providers

**Tripo AI API v3 – Recommended**
- Single-image reconstruction.
- Multi-view reconstruction (2–4 images).
- PBR GLB export.
- Asynchronous generation.

**Meshy AI API v2 – Alternative**
- Single-image reconstruction.
- Multi-image reconstruction (1–4 images).
- PBR GLB export.
- Asynchronous generation.

### Configuration

For Tripo AI:

```env
AI_3D_PROVIDER=tripo
TRIPO_API_KEY=your_api_key
```

For Meshy AI:

```env
AI_3D_PROVIDER=meshy
MESHY_API_KEY=your_api_key
```

### Reconstruction Workflow

1. Upload front and optional additional reference photographs.
2. Start AI 3D generation.
3. Monitor generation progress through live status polling.
4. Preview the generated model using the Three.js viewer.
5. Approve the generated model.
6. Publish the GLB model to the museum.

Published AI-generated models display an honest **"AI-Reconstructed 3D Approximation"** label.

Original photographs are preserved independently of generated models.

### Bulk AI Conversion

Access `/admin/ai-3d` through Curator Studio.

Features include:
- Bulk artifact conversion.
- Image readiness auditing.
- Estimated provider credit and cost display.
- Bounded job concurrency.
- Submission pacing.
- Safe queue cancellation.
- Recovery of interrupted jobs.
- Optional image regeneration.

---

## 🛠️ Technology Stack

| Category | Technologies |
|---|---|
| Backend | Python, Flask |
| Frontend | HTML5, CSS3, JavaScript |
| Templates | Jinja2 |
| Database ORM | Flask-SQLAlchemy, SQLAlchemy |
| 3D Visualization | Three.js, OrbitControls |
| 3D Formats | GLB, GLTF |
| Mapping | Leaflet.js |
| AI 3D Generation | Tripo AI, Meshy AI |
| Security | Flask-WTF, CSRF Protection |
| Deployment | Render |
| Version Control | Git, GitHub |

---

## 📂 Project Architecture

```text
MARATHA-ASTRA/
│
├── app.py
├── config.py
├── requirements.txt
├── README.md
├── .env.example
│
├── instance/
│   └── generated_models_staging/
│
├── static/
│   ├── css/
│   ├── js/
│   ├── images/
│   ├── models/
│   └── generated_models/
│
├── templates/
│   ├── base.html
│   ├── index.html
│   ├── warriors/
│   ├── forts/
│   ├── battles/
│   ├── artifacts/
│   └── admin/
│
├── models/
│
└── tests/
```

*Illustrative project structure; actual folders may differ.*

---

## 💻 Running Locally

### Prerequisites

- Python 3.x
- pip
- Git

### 1. Clone the Repository

```bash
git clone YOUR_REPOSITORY_URL
cd MARATHA-ASTRA
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

### 3. Activate the Environment

**macOS / Linux**

```bash
source .venv/bin/activate
```

**Windows**

```bash
.venv\Scripts\activate
```

### 4. Install Dependencies

```bash
python -m pip install -r requirements.txt
```

### 5. Configure Environment Variables

Copy `.env.example` to `.env` and configure the required settings.

Never commit your `.env` file or API credentials.

### 6. Start the Application

```bash
python app.py
```

By default, Flask debug mode is disabled.

Set `FLASK_DEBUG=1` only during local development.

Open:

```text
http://127.0.0.1:5000
```

---

## 🧪 Automated Testing

Run the automated test suite:

```bash
python -m pytest -v
```

---

## 🔐 Production Deployment

Maratha Astra is deployed on Render.

**Live Application:** https://maratha-astra.onrender.com

### Production Configuration

- Set `MARATHA_ENV=production`.
- Set `FLASK_DEBUG=0`.
- Set `SESSION_COOKIE_SECURE=1`.
- Set `PREFERRED_URL_SCHEME=https`.
- Configure a strong, unique `SECRET_KEY`.
- Configure a secure `MARATHA_ADMIN_PASSWORD` before initial seeding.
- Set `SITE_CANONICAL_ORIGIN=https://maratha-astra.onrender.com`.
- Use a production WSGI server such as Gunicorn.
- Configure PostgreSQL through `DATABASE_URL` for persistent, multi-worker production deployments.

### Health Check

```http
GET /health
```

The health check verifies database connectivity.

---

## 🛡️ Security Features

- CSRF-protected administrative operations.
- Secure session cookie configuration.
- Environment-based secret management.
- Protected curator authentication.
- Production debug mode disabled.
- Separation of original photographs and generated 3D assets.

---

## 🎯 Project Objectives

- Digitally preserve Maratha history and heritage.
- Document historical warriors, battles, forts, and naval achievements.
- Make historical artifacts accessible through interactive 3D technology.
- Combine historical research with modern web development.
- Promote digital education and historical awareness.
- Explore AI-assisted reconstruction of historical artifacts.

---

## 👨‍💻 Developer

**Aditya Patil**

Computer Science & Engineering Student | Full-Stack Web Developer | AI & Technology Enthusiast

GitHub: [@adipatil8811](https://github.com/adipatil8811)

---

## 📜 Disclaimer

Maratha Astra is an independent digital heritage and educational project. Historical content is presented for educational and preservation purposes. AI-generated 3D artifact models are approximate reconstructions and should not be treated as authenticated historical originals only.
