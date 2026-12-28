import io
import os
import re
import tempfile
import pytest
from PIL import Image

from app import create_app
from heritage_seed import seed_heritage_database
from models import AdminUser, Battle, Fort, HistoricalLocation, TimelineEvent, Warrior, WeaponArtifact, db
from seed_data import seed_database
from utils import normalize_sketchfab_url


def _make_valid_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(180, 140, 60)).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_museum.db"
    model_dir = tmp_path / "uploads" / "models"
    photo_dir = tmp_path / "uploads" / "photos"
    heritage_dir = tmp_path / "uploads" / "heritage"
    test_app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "test-only-secret-key-for-pytest-suite-do-not-use-in-prod",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "TestCuratorPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(model_dir),
        "PHOTO_UPLOAD_FOLDER": str(photo_dir),
        "HERITAGE_UPLOAD_FOLDER": str(heritage_dir),
        "SKIP_SEED": True,
    })
    with test_app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()
    with test_app.test_client() as test_client:
        yield test_client, test_app


def test_sketchfab_url_normalizer():
    uid = "e516950f2fc04208a475d2455ed24b15"
    expected = f"https://sketchfab.com/models/{uid}/embed"
    assert normalize_sketchfab_url(uid) == expected
    assert normalize_sketchfab_url(f"https://sketchfab.com/3d-models/firangi-{uid}") == expected
    assert normalize_sketchfab_url(f'<iframe src="https://sketchfab.com/models/{uid}/embed"></iframe>') == expected
    assert normalize_sketchfab_url("") == ""


def test_models_page_requirements_and_collection(client):
    test_client, _ = client
    resp = test_client.get("/models")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # Required title & subtitle
    assert "EXPLORE WEAPONS IN 3D" in html
    assert "Discover the craftsmanship of historic Maratha arms through immersive three-dimensional exploration." in html

    # All remaining weapon entries present; deprecated Gada and Dhanusha removed
    for required_weapon in [
        "Firangi Sword",
        "Pata / Dandpatta",
        "Sosun Pattah",
        "Khanda",
        "Dhal (Shield)",
        "Katar",
        "Tabar Axe",
        "Wagh Nakh",
        "Bichwa",
        "Bhala",
        "Dhup (Sukhela) Sword",
        "Zaghnal (Crow&#39;s Beak)",
        "Guruj Mace",
        "Kulah Khud Helmet",
    ]:
        assert required_weapon in html
    assert "Gada" not in html
    assert "Dhanusha" not in html
    assert test_client.get("/artifacts/gada").status_code == 404
    assert test_client.get("/artifacts/dhanusha").status_code == 404

    # Catalogue & Tabar image + isolated per-weapon 3D viewer routes and ID API
    art_html = test_client.get("/artifacts").get_data(as_text=True)
    assert "Gada" not in art_html
    assert "Dhanusha" not in art_html
    assert "cutouts/tabar.webp" in art_html
    assert "/models#exhibit-" not in art_html
    assert 'data-open-weapon-3d="' in art_html
    assert "/artifacts/tabar-axe/3d" in art_html

    tabar_detail = test_client.get("/artifacts/tabar-axe").get_data(as_text=True)
    assert "images/artifacts/tabar.webp" in tabar_detail

    # Individual 3D viewer route displays ONLY the selected weapon (never full catalogue)
    tabar_3d_html = test_client.get("/artifacts/tabar-axe/3d").get_data(as_text=True)
    assert "Tabar Axe" in tabar_3d_html
    assert "EXPLORE WEAPONS IN 3D" not in tabar_3d_html
    assert "Kulah Khud Helmet" not in tabar_3d_html
    assert "Back to Catalogue" in tabar_3d_html
    assert "aa2283ac6d7f4bcca1e7d26da8c1435c" in tabar_3d_html

    bhala_3d_html = test_client.get("/artifacts/bhala/3d").get_data(as_text=True)
    assert "Bhala" in bhala_3d_html
    assert "models/bhala.glb" in bhala_3d_html
    assert "Tabar Axe" not in bhala_3d_html

    # Unique ID -> distinct 3D model API mapping
    tabar_api = test_client.get("/api/artifacts").get_json()
    tabar_row = next(r for r in tabar_api if r["slug"] == "tabar-axe")
    katar_row = next(r for r in tabar_api if r["slug"] == "katar")
    tabar_spec = test_client.get(f"/api/artifacts/{tabar_row['id']}/3d").get_json()
    katar_spec = test_client.get(f"/api/artifacts/{katar_row['id']}/3d").get_json()
    assert tabar_spec["id"] == tabar_row["id"]
    assert katar_spec["id"] == katar_row["id"]
    assert tabar_spec["sketchfab_embed_url"] != katar_spec["sketchfab_embed_url"]
    assert "tabar.webp" in tabar_spec["primary_photo_url"]

    # Option A Sketchfab iframe with required attributes & Option B Three.js local GLB viewer
    assert 'allow="autoplay; fullscreen; xr-spatial-tracking"' in html
    assert "allowfullscreen" in html
    assert "data-glb-viewer" in html
    assert "models/bhala.glb" in html
    assert "viewer-loading" in html
    assert "Reset Camera" in html
    assert "Fullscreen" in html

    # Provenance distinction between Maratha-associated and broader Indian arms
    assert "Maratha-Associated Arms" in html
    assert "Broader Indian Arms (Used in Maratha History)" in html


def test_models_filters_and_detail_exhibition(client):
    test_client, _ = client

    filtered = test_client.get("/models?origin=maratha&q=Wagh")
    assert filtered.status_code == 200
    f_html = filtered.get_data(as_text=True)
    assert "Wagh Nakh" in f_html
    assert "Kulah Khud Helmet" not in f_html

    detail = test_client.get("/artifacts/bhala")
    assert detail.status_code == 200
    d_html = detail.get_data(as_text=True)
    assert "Bhala" in d_html
    assert "models/bhala.glb" in d_html
    assert "Original Museum Photography" in d_html
    assert "Verified Historical References" in d_html


def test_admin_auth_create_upload_and_renderer_switch(client):
    test_client, test_app = client

    # Redirect unauthenticated access
    unauth = test_client.get("/admin/")
    assert unauth.status_code == 302
    assert "/admin/login" in unauth.headers["Location"]

    # Login with seeded curator credentials
    login_resp = test_client.post(
        "/admin/login",
        data={
            "username": test_app.config["DEFAULT_ADMIN_USERNAME"],
            "password": test_app.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=True,
    )
    assert login_resp.status_code == 200
    assert "Curator Studio" in login_resp.get_data(as_text=True)

    # Create a new weapon with both a GLB upload and Sketchfab URL + photo upload
    fake_glb = (io.BytesIO(b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00"), "test_weapon.glb")
    fake_photo = (io.BytesIO(_make_valid_png_bytes()), "test_photo.png")
    create_resp = test_client.post(
        "/admin/artifacts/new",
        data={
            "name": "Gupti Sword Cane",
            "subtitle": "Concealed Deccani Walking-Stick Blade",
            "category": "Daggers & Concealed",
            "origin_classification": "Broader Indian Arms (Used in Maratha History)",
            "origin_notes": "Used across Indian courts and Deccan nobles as a discreet self-defense blade.",
            "era": "18th Century CE",
            "region": "Western & Central India",
            "materials": "Steel Blade, Lacquered Wood Scabbard",
            "dimensions": "Length: 92 cm",
            "render_method": "local_glb",
            "sketchfab_embed_url": "https://sketchfab.com/models/e516950f2fc04208a475d2455ed24b15",
            "existing_local_model": "__keep__",
            "local_model_file": fake_glb,
            "model_attribution": "Curator Test GLB Specimen",
            "model_license": "CC0",
            "short_description": "Concealed straight blade hidden within an ornate hardwood walking cane.",
            "historical_description": "Detailed essay on concealed Gupti blades in Maratha and Mughal towns.",
            "historical_references": "Indian Arms and Armour | G.N. Pant (1980) | https://example.org/gupti",
            "primary_photo_file": fake_photo,
            "primary_photo_attribution": "Test Museum Archive CC0",
            "display_order": "20",
            "is_published": "on",
            "is_featured": "on",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert "Gupti Sword Cane" in create_resp.get_data(as_text=True)

    with test_app.app_context():
        created = WeaponArtifact.query.filter_by(slug="gupti-sword-cane").first()
        assert created is not None
        assert created.active_render_method == "local_glb"
        assert created.local_model_path.startswith("uploads/models/")
        assert created.sketchfab_embed_url == "https://sketchfab.com/models/e516950f2fc04208a475d2455ed24b15/embed"
        assert created.primary_photo_path.startswith("uploads/photos/")
        assert len(created.references_list) == 1
        created_id = created.id

    # Verify it appears immediately on /models using Three.js local GLB
    models_resp = test_client.get("/models")
    models_html = models_resp.get_data(as_text=True)
    assert "Gupti Sword Cane" in models_html
    assert "Switch to Sketchfab Embed" in models_html

    # Switch preferred rendering method to sketchfab via admin dashboard action
    switch_resp = test_client.post(
        f"/admin/artifacts/{created_id}/render-method",
        data={"render_method": "sketchfab"},
        follow_redirects=True,
    )
    assert switch_resp.status_code == 200
    with test_app.app_context():
        updated = db.session.get(WeaponArtifact, created_id)
        assert updated.active_render_method == "sketchfab"


def test_api_artifacts_and_home_page(client):
    test_client, _ = client
    home_resp = test_client.get("/")
    assert home_resp.status_code == 200
    assert "MARATHA ASTRA" in home_resp.get_data(as_text=True)

    api_resp = test_client.get("/api/artifacts")
    assert api_resp.status_code == 200
    payload = api_resp.get_json()
    assert isinstance(payload, list)
    assert len(payload) >= 12
    assert any(item["slug"] == "bhala" and item["render_method"] == "local_glb" for item in payload)


def test_warriors_exhibition_and_profiles(client):
    test_client, test_app = client
    resp = test_client.get("/warriors")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    for name in [
        "Chhatrapati Shivaji Maharaj",
        "Chhatrapati Sambhaji Maharaj",
        "Maharani Tarabai Bhonsale",
        "Tanaji Malusare",
        "Baji Prabhu Deshpande",
        "Sarkhel Kanhoji Angre",
        "Punyashlok Ahilyabai Holkar",
        "Mahadji Shinde",
    ]:
        assert name in html

    # Filter by Women in Maratha History
    women_resp = test_client.get("/warriors?role=Women+in+Maratha+History")
    assert women_resp.status_code == 200
    w_html = women_resp.get_data(as_text=True)
    assert "Maharani Tarabai Bhonsale" in w_html
    assert "Rajmata Jijabai Bhonsale" in w_html
    assert "Punyashlok Ahilyabai Holkar" in w_html

    # Profile detail page checks relational connections & historiography
    detail = test_client.get("/warriors/chhatrapati-shivaji-maharaj")
    assert detail.status_code == 200
    d_html = detail.get_data(as_text=True)
    assert "Documented History vs. Traditional Accounts" in d_html
    assert "Battle of Pratapgad" in d_html
    assert "Raigad Fort" in d_html
    assert "Wagh Nakh" in d_html


def test_heritage_pages_forts_battles_empire_naval_admin_timeline_map(client):
    test_client, _ = client

    for route, expected_text in [
        ("/empire", "THE MARATHA EMPIRE"),
        ("/battles", "HISTORICAL BATTLES &amp; CAMPAIGNS"),
        ("/battles/battle-of-pratapgad", "Battle of Pratapgad"),
        ("/battles/third-battle-of-panipat-1761", "Third Battle of Panipat"),
        ("/forts", "FORTS OF THE MARATHA EMPIRE"),
        ("/forts/raigad-fort", "Raigad Fort"),
        ("/forts/sindhudurg-fort", "Sindhudurg Fort"),
        ("/forts/vijaydurg-fort", "Vijaydurg Fort"),
        ("/forts/gingee-fort", "Gingee Fort"),
        ("/naval", "MARATHA NAVAL HISTORY"),
        ("/administration", "Ashtapradhan Mandal"),
        ("/timeline", "CHRONICLES OF SWARAJYA"),
        ("/about", "ABOUT MARATHA ASTRA"),
    ]:
        resp = test_client.get(route)
        assert resp.status_code == 200, f"Failed route {route}"
        assert expected_text in resp.get_data(as_text=True), f"Missing text in {route}"

    # Heritage Map endpoints were removed
    assert test_client.get("/map").status_code == 404
    assert test_client.get("/api/map-locations").status_code == 404

    # JSON APIs
    tl_json = test_client.get("/api/timeline").get_json()
    assert len(tl_json) >= 25
    search_json = test_client.get("/api/search?q=Pratapgad").get_json()
    assert len(search_json["results"]) >= 2


def test_admin_heritage_sections_crud_and_authenticated_links(client):
    test_client, test_app = client

    test_client.post(
        "/admin/login",
        data={
            "username": test_app.config["DEFAULT_ADMIN_USERNAME"],
            "password": test_app.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=True,
    )

    # Check all new admin listing tabs load HTTP 200
    for admin_route in [
        "/admin/warriors",
        "/admin/forts",
        "/admin/battles",
        "/admin/timeline",
        "/admin/locations",
        "/admin/topics",
        "/admin/documents",
        "/admin/media",
    ]:
        r = test_client.get(admin_route)
        assert r.status_code == 200, f"Admin route {admin_route} failed"

    # Also verify authenticated warrior detail renders Edit link cleanly without BuildError
    w_auth = test_client.get("/warriors/chhatrapati-shivaji-maharaj")
    assert w_auth.status_code == 200
    assert "Edit Dossier in Admin Studio" in w_auth.get_data(as_text=True)

    # Create a new warrior & verify relational links + publish toggle
    with test_app.app_context():
        first_battle = Battle.query.first()
        first_fort = Fort.query.first()
        b_id, b_name = str(first_battle.id), first_battle.name
        f_id, f_name = str(first_fort.id), first_fort.name

    c_resp = test_client.post(
        "/admin/warriors/new",
        data={
            "name": "Malharrao Holkar",
            "historical_title": "Founder of the Indore Holkar State",
            "role_category": "Regional Leaders",
            "role_tags": "Regional Leaders, Military Commanders",
            "birth_date": "1693 CE",
            "death_date": "1766 CE",
            "era_label": "1693 – 1766 CE",
            "introduction": "Veteran cavalry commander under Bajirao I who founded Holkar rule in Malwa.",
            "battle_ids": [b_id],
            "fort_ids": [f_id],
            "display_order": "35",
            "is_published": "on",
        },
        follow_redirects=True,
    )
    assert c_resp.status_code == 200
    assert "Malharrao Holkar" in c_resp.get_data(as_text=True)

    w_detail = test_client.get("/warriors/malharrao-holkar")
    assert w_detail.status_code == 200
    w_html = w_detail.get_data(as_text=True)
    assert "Malharrao Holkar" in w_html
    assert b_name in w_html
    assert f_name in w_html


def test_tile_proxy_and_ui_accessibility_framing(client, tmp_path, monkeypatch):
    test_client, test_app = client
    monkeypatch.setattr(test_app, "instance_path", str(tmp_path / "instance"))
    test_app.config["CARTO_API_KEY"] = "secret_test_carto_key_12345"

    # Non-exposure check on fort route (tile logic lives in external JS for strict CSP)
    for route, js_name in [("/forts/raigad-fort", "fort_map.js")]:
        resp = test_client.get(route)
        assert resp.status_code == 200
        body = resp.get_data(as_text=True)
        assert js_name in body
        assert "secret_test_carto_key_12345" not in body
        js_body = test_client.get(f"/static/js/{js_name}").get_data(as_text=True)
        assert "/tiles/voyager/" in js_body
        assert "secret_test_carto_key_12345" not in js_body

    # Disallowed style, out-of-range zoom, and out-of-range coordinates return 404
    assert test_client.get("/tiles/invalid_style/5/10/10.png").status_code == 404
    assert test_client.get("/tiles/voyager/25/10/10.png").status_code == 404
    assert test_client.get("/tiles/voyager/2/99/1.png").status_code == 404

    # Mock upstream tile fetch & verify disk cache hit on replay
    fake_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"
    calls = []

    class DummyResp:
        def __init__(self, data):
            self._data = data

        def read(self, amt=None):
            return self._data if amt is None else self._data[:amt]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=8):
        calls.append(req.full_url)
        return DummyResp(fake_png)

    monkeypatch.setattr("routes.public.urllib.request.urlopen", fake_urlopen)

    r1 = test_client.get("/tiles/voyager/10/721/458.png")
    assert r1.status_code == 200
    assert r1.mimetype == "image/png"
    assert r1.data == fake_png
    assert len(calls) == 1
    assert "secret_test_carto_key_12345" in calls[0]

    # Second fetch hits disk cache without calling upstream again
    r2 = test_client.get("/tiles/voyager/10/721/458.png")
    assert r2.status_code == 200
    assert r2.data == fake_png
    assert len(calls) == 1

    # Verify unified design system media frames & accessible navigation hooks
    home_html = test_client.get("/").get_data(as_text=True)
    assert 'class="skip-link"' in home_html
    assert 'aria-controls="primary-nav-links"' in home_html
    assert 'aria-expanded="false"' in home_html
    assert "media-weapon" in home_html
    assert "media-portrait" in home_html

    warriors_html = test_client.get("/warriors").get_data(as_text=True)
    assert "media-portrait" in warriors_html

    forts_html = test_client.get("/forts").get_data(as_text=True)
    assert "media-fort" in forts_html

    admin_doc_html = test_client.get("/administration").get_data(as_text=True)
    assert "media-document" in admin_doc_html


def test_global_collapsible_filter_system(client):
    test_client, _ = client

    # Verify unified collapsible filter panel + active weapon taxonomy on /models and /artifacts
    required_weapon_filters = [
        "All Exhibits",
        "Maratha-Associated",
        "Broader Indian &amp; Deccani",
        "Daggers &amp; Concealed",
        "Maces &amp; Percussion",
        "Polearms &amp; Spears",
        "Shields &amp; Armour",
        "Swords &amp; Blades",
    ]
    for route in ["/models", "/artifacts"]:
        html = test_client.get(route).get_data(as_text=True)
        assert "data-filter-toggle" in html
        assert 'aria-expanded="false"' in html
        assert 'data-filter-drawer' in html
        assert 'aria-hidden="true"' in html
        assert "Bows &amp; Missile Arms" not in html
        for label in required_weapon_filters:
            assert label in html

    # Every heritage listing route mounts the unified collapsible filter bar
    for route in ["/warriors", "/battles", "/forts"]:
        html = test_client.get(route).get_data(as_text=True)
        assert "data-filter-toggle" in html
        assert "data-filter-drawer" in html

    # Weapon multi-filtering on /artifacts preserves hidden inputs & highlights active filters
    art_filtered = test_client.get("/artifacts?origin=maratha&category=Daggers+%26+Concealed&q=Wagh")
    assert art_filtered.status_code == 200
    a_html = art_filtered.get_data(as_text=True)
    assert "Wagh Nakh" in a_html
    assert "Firangi Sword" not in a_html
    assert "Clear Filters" in a_html
    assert 'name="category" value="Daggers &amp; Concealed"' in a_html
    assert 'name="origin" value="maratha"' in a_html

    # Forts typology + location + search combination
    forts_loc = test_client.get("/forts?type=Hill+Fort+(Gad)&location=Raigad+District")
    assert forts_loc.status_code == 200
    f_html = forts_loc.get_data(as_text=True)
    assert "Raigad Fort" in f_html
    assert "Sindhudurg Fort" not in f_html
    assert "Clear Filters" in f_html
    assert 'name="location" value="Raigad District"' in f_html

    # Battles type + period filter preservation
    battles_resp = test_client.get("/battles?type=Land+Battle")
    assert battles_resp.status_code == 200
    b_html = battles_resp.get_data(as_text=True)
    assert "Battle of Pratapgad" in b_html
    assert "Clear Filters" in b_html
    assert 'name="type" value="Land Battle"' in b_html

    # No weapon category leakage on unrelated pages
    for page_route in ["/warriors", "/forts", "/battles", "/timeline"]:
        p_html = test_client.get(page_route).get_data(as_text=True)
        assert "Swords &amp; Blades" not in p_html
        assert "Polearms &amp; Spears" not in p_html


def test_homepage_four_card_limit_and_show_more(client):
    test_client, test_app = client
    html = test_client.get("/").get_data(as_text=True)

    # Each collection shows four cards and links to its own full page
    for grid_id, page in [
        ("home-weapons-grid", "/artifacts"),
        ("home-forts-grid", "/forts"),
        ("home-warriors-grid", "/warriors"),
        ("home-battles-grid", "/battles"),
    ]:
        assert f'id="{grid_id}"' in html
        assert f'class="btn-show-more" href="{page}"' in html

    assert html.count('<article class="artifact-tile">') == 16
    assert "data-expand-toggle" not in html
    assert "Signature Arms of the Exhibition" in html
    assert "Architects &amp; Strongholds of Swarajya" in html
    assert "Legendary Warriors of Swarajya" in html
    assert "Historic Battles &amp; Campaigns" in html

    # Catalogue pages do NOT enforce the homepage 4-card collapse
    for catalogue in ["/models", "/artifacts", "/warriors", "/forts", "/battles"]:
        c_html = test_client.get(catalogue).get_data(as_text=True)
        assert "is-expand-hidden" not in c_html
        assert "data-expand-toggle" not in c_html

    # Homepage rotating relic ring includes Firangi Sword (cutouts/firangi.webp) instead of Zaghnal
    ring_start = html.find('data-relic-ring')
    ring_end = html.find('</figure>', ring_start)
    ring_html = html[ring_start:ring_end]
    assert "/artifacts/firangi-sword" in ring_html
    assert "cutouts/firangi.webp" in ring_html
    assert "Firangi Sword" in ring_html
    assert "zaghnal" not in ring_html.lower()

    # Hambirrao Mohite (Battle of Wai) displays his portrait on both /warriors and /warriors/hambirrao-mohite
    warriors_html = test_client.get("/warriors").get_data(as_text=True)
    w_grid = warriors_html[warriors_html.find("warriors-grid"):warriors_html.find("</section>", warriors_html.find("warriors-grid"))]
    assert "Hambirrao%20Mohite.jpeg" in w_grid or "Hambirrao Mohite.jpeg" in w_grid
    assert "Learn More" not in w_grid
    assert "data-disclosure-toggle" not in w_grid
    assert "View Details" in w_grid
    hambirrao_detail = test_client.get("/warriors/hambirrao-mohite").get_data(as_text=True)
    assert "Hambirrao%20Mohite.jpeg" in hambirrao_detail or "Hambirrao Mohite.jpeg" in hambirrao_detail
    assert "Battle%20of%20Wai%20.jpeg" in hambirrao_detail or "Battle of Wai .jpeg" in hambirrao_detail


def test_security_headers_csp_and_seo_routes(client):
    test_client, _ = client

    home = test_client.get("/")
    assert home.status_code == 200
    assert home.headers.get("X-Content-Type-Options") == "nosniff"
    assert home.headers.get("X-Frame-Options") == "SAMEORIGIN"
    assert home.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "Permissions-Policy" in home.headers
    csp = home.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in csp
    assert "unsafe-inline" not in csp.split("style-src")[0]
    home_html = home.get_data(as_text=True)
    assert 'rel="canonical"' in home_html
    assert 'property="og:title"' in home_html
    assert 'application/ld+json' in home_html
    assert "favicon.ico" in home_html
    assert "<script>" not in home_html

    # Ensure externalized scripts replaced inline <script> blocks everywhere
    for route in ["/timeline", "/forts/raigad-fort"]:
        r_html = test_client.get(route).get_data(as_text=True)
        assert "<script>" not in r_html

    # Admin pages set no-store and noindex headers
    admin_login = test_client.get("/admin/login")
    assert admin_login.status_code == 200
    assert "no-store" in admin_login.headers.get("Cache-Control", "")
    assert "noindex" in admin_login.headers.get("X-Robots-Tag", "")
    assert 'content="noindex, nofollow"' in admin_login.get_data(as_text=True)

    # SEO & health endpoints
    health = test_client.get("/health")
    assert health.status_code == 200
    assert health.get_json() == {"status": "ok"}

    robots = test_client.get("/robots.txt")
    assert robots.status_code == 200
    r_text = robots.get_data(as_text=True)
    assert "Disallow: /admin/" in r_text
    assert "Sitemap:" in r_text

    sitemap = test_client.get("/sitemap.xml")
    assert sitemap.status_code == 200
    s_text = sitemap.get_data(as_text=True)
    assert "<urlset" in s_text
    assert "/warriors/chhatrapati-shivaji-maharaj" in s_text
    assert "/administration</loc>" in s_text
    assert not re.search(r"/admin(?:/|</loc>)", s_text)

    # Custom 404 page & JSON 404 for API
    missing = test_client.get("/nonexistent-museum-exhibit")
    assert missing.status_code == 404
    assert "Archive Entry Not Found" in missing.get_data(as_text=True)


def test_security_open_redirect_url_validation_and_uploads(client):
    test_client, test_app = client

    # Reject spoofed Sketchfab domains and unsafe URLs
    assert normalize_sketchfab_url("https://sketchfab.com.evil.example/models/e516950f2fc04208a475d2455ed24b15") == ""
    assert normalize_sketchfab_url("https://evil-sketchfab.com/models/e516950f2fc04208a475d2455ed24b15") == ""
    assert normalize_sketchfab_url("javascript:alert(1)") == ""

    # Open redirect blocked on login ?next=
    login_resp = test_client.post(
        "/admin/login?next=https://evil.example/phish",
        data={
            "username": test_app.config["DEFAULT_ADMIN_USERNAME"],
            "password": test_app.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=False,
    )
    assert login_resp.status_code == 302
    assert "evil.example" not in login_resp.headers["Location"]
    assert "/admin/" in login_resp.headers["Location"]

    # Reject fake/corrupt image disguised as .png
    bad_img = (io.BytesIO(b"<script>alert(1)</script>"), "fake.png")
    bad_upload_resp = test_client.post(
        "/admin/artifacts/new",
        data={
            "name": "Bad Upload Weapon",
            "short_description": "Testing upload content verification.",
            "existing_local_model": "__keep__",
            "primary_photo_file": bad_img,
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "not a valid image" in bad_upload_resp.get_data(as_text=True).lower()
    with test_app.app_context():
        assert WeaponArtifact.query.filter_by(slug="bad-upload-weapon").first() is None

    # Reject path traversal in existing_local_model
    traversal_resp = test_client.post(
        "/admin/artifacts/new",
        data={
            "name": "Traversal Test Weapon",
            "short_description": "Should reject invalid model path.",
            "existing_local_model": "../../config.py",
        },
        follow_redirects=True,
    )
    assert "not recognized" in traversal_resp.get_data(as_text=True).lower()
    with test_app.app_context():
        assert WeaponArtifact.query.filter_by(slug="traversal-test-weapon").first() is None

    # Reject javascript: URLs in model_source_url
    js_url_resp = test_client.post(
        "/admin/artifacts/new",
        data={
            "name": "JS URL Test Weapon",
            "short_description": "Should reject javascript scheme.",
            "existing_local_model": "__keep__",
            "model_source_url": "javascript:alert(1)",
        },
        follow_redirects=True,
    )
    assert "http://" in js_url_resp.get_data(as_text=True)
    with test_app.app_context():
        assert WeaponArtifact.query.filter_by(slug="js-url-test-weapon").first() is None

    # Reject invalid numeric values gracefully without HTTP 500
    bad_num_resp = test_client.post(
        "/admin/forts/new",
        data={
            "name": "Bad Coords Fort",
            "historical_background": "Testing coordinate validation.",
            "coordinates_lat": "not-a-number",
            "coordinates_lng": "73.5",
        },
        follow_redirects=True,
    )
    assert bad_num_resp.status_code == 200
    assert "decimal number" in bad_num_resp.get_data(as_text=True).lower()

    # Reject forged GLB disguised as .glb
    bad_glb = (io.BytesIO(b"NOT_A_GLB_FILE"), "spoof.glb")
    glb_resp = test_client.post(
        "/admin/artifacts/new",
        data={
            "name": "Bad GLB Weapon",
            "short_description": "Testing GLB header verification.",
            "existing_local_model": "__keep__",
            "local_model_file": bad_glb,
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "invalid glb" in glb_resp.get_data(as_text=True).lower()


def test_login_rate_limiting_and_password_change(client):
    test_client, test_app = client
    test_app.config["LOGIN_MAX_ATTEMPTS"] = 3

    for _ in range(3):
        r = test_client.post("/admin/login", data={"username": "admin", "password": "wrong"})
        assert r.status_code == 200

    blocked = test_client.post("/admin/login", data={"username": "admin", "password": "wrong"})
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers

    # Reset limiter for password rotation test
    test_app.extensions["login_limiter"].reset_all()
    test_client.post(
        "/admin/login",
        data={
            "username": test_app.config["DEFAULT_ADMIN_USERNAME"],
            "password": test_app.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=True,
    )

    # Reject short new password
    short_pw = test_client.post(
        "/admin/security",
        data={
            "current_password": test_app.config["DEFAULT_ADMIN_PASSWORD"],
            "new_password": "short",
            "confirm_password": "short",
        },
        follow_redirects=True,
    )
    assert "at least 12 characters" in short_pw.get_data(as_text=True)

    # Accept strong new password and verify persistence across seed_database()
    ok_pw = test_client.post(
        "/admin/security",
        data={
            "current_password": test_app.config["DEFAULT_ADMIN_PASSWORD"],
            "new_password": "NewStrongCuratorPassword!2026",
            "confirm_password": "NewStrongCuratorPassword!2026",
        },
        follow_redirects=True,
    )
    assert "updated successfully" in ok_pw.get_data(as_text=True).lower()

    with test_app.app_context():
        seed_database()  # Must NOT overwrite existing password!
        admin = AdminUser.query.filter_by(username="admin").first()
        assert admin.check_password("NewStrongCuratorPassword!2026")
        assert not admin.check_password(test_app.config["DEFAULT_ADMIN_PASSWORD"])


def test_csrf_enforced_when_enabled(tmp_path):
    db_file = tmp_path / "csrf_test.db"
    csrf_app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": True,
        "SECRET_KEY": "csrf-test-secret-key-at-least-24-chars",
        "DEFAULT_ADMIN_PASSWORD": "CsrfTestPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "m"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "p"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "h"),
        "SKIP_SEED": True,
    })
    with csrf_app.app_context():
        db.create_all()
        seed_database()
    with csrf_app.test_client() as c:
        resp = c.post("/admin/login", data={"username": "admin", "password": "CsrfTestPassword!2026"})
        assert resp.status_code == 400
        assert "Session Validation Failed" in resp.get_data(as_text=True)


def test_unpublished_links_hidden_and_xss_escaped(client):
    test_client, test_app = client

    with test_app.app_context():
        warrior = Warrior.query.filter_by(slug="chhatrapati-shivaji-maharaj").first()
        fort = Fort.query.filter_by(slug="raigad-fort").first()
        # Temporarily unpublish fort and inject XSS string into a published timeline event's notes
        fort.is_published = False
        ev = TimelineEvent.query.filter_by(is_published=True).first()
        ev.significance = '<img src=x onerror="alert(1)">'
        db.session.commit()

    # Unpublished fort link must not appear in warrior detail page or API timeline
    w_html = test_client.get("/warriors/chhatrapati-shivaji-maharaj").get_data(as_text=True)
    assert "/forts/raigad-fort" not in w_html
    tl = test_client.get("/api/timeline").get_json()
    assert all(not (e["fort"] and e["fort"]["slug"] == "raigad-fort") for e in tl)

    # XSS string in timeline page payload must not appear unescaped as raw HTML tag, and Heritage Map is removed
    tl_html = test_client.get("/timeline").get_data(as_text=True)
    assert '<img src=x onerror="alert(1)">' not in tl_html
    assert test_client.get("/map").status_code == 404

    # Naval page renders documented naval battles section
    naval_html = test_client.get("/naval").get_data(as_text=True)
    assert "Documented Naval Engagements" in naval_html
    assert "Naval Engagements of the Maratha Armada" in naval_html


def test_maharashtra_forts_gallery_assets_pagination_and_marathi(client):
    import json
    test_client, _ = client

    # Verify static/assets/forts/attributions.json & physical asset files
    attr_path = os.path.join("static", "assets", "forts", "attributions.json")
    assert os.path.isfile(attr_path)
    with open(attr_path, encoding="utf-8") as fh:
        attr_payload = json.load(fh)
    assert attr_payload["total_forts_collected"] == 265
    assert attr_payload["images_downloaded"] >= 170
    for item in attr_payload["items"][:25]:
        disk_fp = os.path.join("static", item["image_path"])
        assert os.path.isfile(disk_fp)
        assert os.path.getsize(disk_fp) > 2048
        assert item["wikimedia_commons_file_page"]
        assert item["license_name"]

    # Forts gallery renders strict 4-col grid class, local assets, Explore Fort CTA, and Load More
    forts_html = test_client.get("/forts").get_data(as_text=True)
    assert 'class="forts-grid"' in forts_html
    assert "assets/forts/raigad-fort.jpg" in forts_html
    assert "Explore Fort" in forts_html
    assert "Load More Forts" in forts_html

    # Pagination API loads additional forts cleanly
    page2 = test_client.get("/api/forts?offset=24&limit=12").get_json()
    assert len(page2["items"]) == 12
    assert page2["total"] == 265
    assert page2["shown"] == 36
    assert page2["has_more"] is True

    # Global search works beyond initial 24 cards
    daulatabad_search = test_client.get("/forts?q=Daulatabad").get_data(as_text=True)
    assert "Daulatabad Fort" in daulatabad_search
    vasota_search = test_client.get("/forts?q=Vasota").get_data(as_text=True)
    assert "Vasota Fort" in vasota_search
    assert test_client.get("/forts/vasota-fort").status_code == 200

    # Marathi language mode translates fort names, districts, and CTA
    mr_forts = test_client.get("/forts?lang=mr").get_data(as_text=True)
    assert '<html lang="mr">' in mr_forts
    assert "किल्ला पहा" in mr_forts
    assert "रायगड जिल्हा, महाराष्ट्र" in mr_forts


def test_individual_weapon_3d_viewer_and_missing_fallback(client):
    test_client, test_app = client

    with test_app.app_context():
        pata = WeaponArtifact.query.filter_by(slug="pata-dandpatta").first()
        orig_sf = pata.sketchfab_embed_url
        pata.sketchfab_embed_url = ""
        db.session.commit()
        pata_id = pata.id

    # API returns none with weapon's own photo — never another weapon's 3D model
    api_spec = test_client.get(f"/api/artifacts/{pata_id}/3d").get_json()
    assert api_spec["id"] == pata_id
    assert api_spec["render_method"] == "none"
    assert api_spec["glb_url"] == ""
    assert api_spec["sketchfab_embed_url"] == ""

    solo_html = test_client.get("/artifacts/pata-dandpatta/3d").get_data(as_text=True)
    assert "Interactive 3D model is currently unavailable for this weapon specimen." in solo_html
    assert "models/bhala.glb" not in solo_html

    with test_app.app_context():
        pata = db.session.get(WeaponArtifact, pata_id)
        pata.sketchfab_embed_url = orig_sf
        db.session.commit()





