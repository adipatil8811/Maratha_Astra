import io
import json
import os
import time

from PIL import Image
import trimesh

from app import create_app
from heritage_seed import seed_heritage_database
from models import ArtifactPhoto, WeaponArtifact, db
from seed_data import seed_database


def _make_png(color=(180, 140, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_real_glb() -> bytes:
    mesh = trimesh.creation.icosphere(subdivisions=1, radius=0.35)
    return trimesh.Scene(mesh).export(file_type="glb")


class _FakeResp:
    def __init__(self, body: str):
        self._data = body.encode("utf-8")
        self.headers = {"Content-Type": "application/json"}

    def read(self, amt=None):
        return self._data if amt is None else self._data[:amt]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_manual_glb_review_reject_replace_and_meshy_multiview(tmp_path, monkeypatch):
    db_file = tmp_path / "pipeline_test.db"
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "pipeline-test-secret-key-24-chars",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "TestCuratorPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "uploads" / "models"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "uploads" / "photos"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "uploads" / "heritage"),
        "GENERATED_MODEL_FOLDER": str(tmp_path / "static" / "generated_models"),
        "GENERATED_MODEL_STAGING_FOLDER": str(tmp_path / "instance" / "generated_models_staging"),
        "MESHY_API_KEY": "msy-fake-test-key-never-exposed",
        "AI_3D_PROVIDER": "meshy",
        "AI_3D_POLL_INTERVAL_SECONDS": 0.05,
        "AI_3D_JOB_TIMEOUT_SECONDS": 15,
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()

    with app.test_client() as client:
        client.post(
            "/admin/login",
            data={
                "username": app.config["DEFAULT_ADMIN_USERNAME"],
                "password": app.config["DEFAULT_ADMIN_PASSWORD"],
            },
            follow_redirects=True,
        )

        # Create artifact with front + side + back reference images
        client.post(
            "/admin/artifacts/new",
            data={
                "name": "Review Test Talwar",
                "subtitle": "Pipeline Verification Blade",
                "category": "Swords & Blades",
                "origin_classification": "Maratha-Associated Arms",
                "short_description": "Test sword for review and replacement pipeline.",
                "existing_local_model": "__keep__",
                "primary_photo_file": (io.BytesIO(_make_png((200, 160, 70))), "front.png"),
                "angle_left_file": (io.BytesIO(_make_png((170, 130, 50))), "left.png"),
                "angle_back_file": (io.BytesIO(_make_png((130, 100, 40))), "back.png"),
                "is_published": "on",
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

        with app.app_context():
            art = WeaponArtifact.query.filter_by(slug="review-test-talwar").first()
            assert art is not None
            aid = art.id
            left_photo = ArtifactPhoto.query.filter_by(artifact_id=aid, angle_label="left").first()
            assert left_photo is not None
            pid = left_photo.id
            old_left_path = left_photo.image_path

        # Replace reference photo
        rep_resp = client.post(
            f"/admin/photos/{pid}/replace",
            data={
                "replacement_photo": (io.BytesIO(_make_png((210, 120, 60))), "left_v2.png"),
                "angle_label": "right",
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert rep_resp.status_code == 200
        with app.app_context():
            updated_p = db.session.get(ArtifactPhoto, pid)
            assert updated_p.angle_label == "right"
            assert updated_p.image_path != old_left_path

        # Reject invalid empty/corrupt GLB upload
        bad_glb_resp = client.post(
            f"/admin/artifacts/{aid}/ai-3d/upload-glb",
            data={"corrected_glb_file": (io.BytesIO(b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00"), "empty.glb")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert bad_glb_resp.status_code == 200
        bad_text = bad_glb_resp.get_data(as_text=True).lower()
        assert "geometry verification" in bad_text or "valid 3d mesh geometry" in bad_text
        with app.app_context():
            assert db.session.get(WeaponArtifact, aid).generated_model_path == ""

        # Upload real corrected GLB -> staged (NOT auto-approved, NOT auto-published)
        real_glb = _make_real_glb()
        up_resp = client.post(
            f"/admin/artifacts/{aid}/ai-3d/upload-glb",
            data={"corrected_glb_file": (io.BytesIO(real_glb), "corrected_talwar.glb")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert up_resp.status_code == 200
        up_html = up_resp.get_data(as_text=True)
        assert "ai3d-review-grid" in up_html
        assert "msy-fake-test-key-never-exposed" not in up_html

        with app.app_context():
            a = db.session.get(WeaponArtifact, aid)
            assert a.generation_provider == "manual_upload"
            assert a.generated_model_approved is False
            assert a.generated_model_published is False
            assert a.has_publishable_ai_model is False

        # Reject model -> held back from visitors, photo intact
        rej_resp = client.post(
            f"/admin/artifacts/{aid}/ai-3d/reject",
            data={"reject_reason": "Hilt guard angle needs adjustment"},
            follow_redirects=True,
        )
        assert rej_resp.status_code == 200
        with app.app_context():
            a = db.session.get(WeaponArtifact, aid)
            assert a.generation_status == "rejected"
            assert "Hilt guard angle" in a.generation_error
            assert a.generated_model_published is False
            assert a.primary_photo_path != ""

        # Re-approve & publish corrected manual GLB -> public viewer renders WITHOUT false AI disclaimer
        client.post(f"/admin/artifacts/{aid}/ai-3d/approve", follow_redirects=True)
        client.post(f"/admin/artifacts/{aid}/ai-3d/publish", follow_redirects=True)
        pub_html = client.get("/artifacts/review-test-talwar").get_data(as_text=True)
        assert "data-glb-viewer" in pub_html
        assert "AI-Reconstructed 3D Approximation" not in pub_html
        api_entry = next(x for x in client.get("/api/artifacts").get_json() if x["slug"] == "review-test-talwar")
        assert api_entry["render_method"] == "ai_glb"
        assert api_entry["is_ai_generated"] is False

        # Meshy v2 multi-image generation test
        seen_urls = []

        def fake_urlopen(req, timeout=60):
            seen_urls.append(req.full_url)
            if req.full_url.endswith("/openapi/v2/multi-image-to-3d"):
                return _FakeResp(json.dumps({"id": "meshy-mv-42", "status": "PENDING"}))
            if req.full_url.endswith("/openapi/v2/tasks/meshy-mv-42"):
                return _FakeResp(json.dumps({
                    "id": "meshy-mv-42",
                    "status": "SUCCEEDED",
                    "progress": 100,
                    "output": {"model_urls": {"glb": "https://assets.meshy.ai/out/talwar.glb"}},
                }))
            raise AssertionError(f"Unexpected URL: {req.full_url}")

        def fake_dl(url, dest_path, allowed_suffixes, max_bytes, timeout=90):
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            with open(dest_path, "wb") as fh:
                fh.write(real_glb)
            return len(real_glb)

        monkeypatch.setattr("ai3d.providers.urllib.request.urlopen", fake_urlopen)
        monkeypatch.setattr("ai3d.service.download_model_stream", fake_dl)

        gen = client.post(
            f"/admin/artifacts/{aid}/ai-3d/generate",
            data={"ai_provider": "meshy", "ai_input_mode": "multiview", "ai_geometry_quality": "standard"},
            headers={"Accept": "application/json"},
        )
        assert gen.status_code == 202
        st = None
        for _ in range(50):
            st = client.get(f"/admin/artifacts/{aid}/ai-3d/status").get_json()
            if st["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

        assert st["status"] == "completed"
        assert st["task_id"] == "meshy-mv-42"
        assert st["approved"] is False
        assert any(u.endswith("/openapi/v2/multi-image-to-3d") for u in seen_urls)


def test_progressive_disclosure_ui_and_csp(tmp_path):
    db_file = tmp_path / "ui_disc.db"
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "SECRET_KEY": "disc-test-secret-key-at-least-24-chars",
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()

    with app.test_client() as client:
        # Homepage must NOT include "Curatorial Wings" and must enforce minimal card CTAs
        home_html = client.get("/").get_data(as_text=True)
        assert "curatorial wings" not in home_html.lower()
        assert "Read More" in home_html
        assert "Open 3D Model" in home_html
        assert "data-disclosure-toggle" in home_html

        # Weapons catalogue cards have exactly two actions (Read More + Open 3D Model)
        art_html = client.get("/artifacts").get_data(as_text=True)
        assert "card-actions--pair" in art_html
        assert art_html.count("card-actions--pair") >= 12
        assert "Read More" in art_html
        assert "Open 3D Model" in art_html
        assert "<script>" not in art_html

        # Forts cards have single Explore Fort button; Warriors cards have single View Details button (no Learn More); Battles cards have single Read More button
        for card_route, expected_cta in [("/forts", "Explore Fort"), ("/warriors", "View Details"), ("/battles", "Read More")]:
            c_html = client.get(card_route).get_data(as_text=True)
            assert "card-actions--single" in c_html, card_route
            assert "card-actions--pair" not in c_html, card_route
            assert expected_cta in c_html, card_route
            if card_route == "/warriors":
                w_grid = c_html[c_html.find("warriors-grid"):c_html.find("</section>", c_html.find("warriors-grid"))]
                assert "Learn More" not in w_grid
                assert "data-disclosure-toggle" not in w_grid
                assert w_grid.count("View Details") == w_grid.count("<article ")
            assert "<script>" not in c_html, card_route

        # Detail pages and long-form exhibition pages retain progressive disclosure controls
        for route in [
            "/",
            "/models",
            "/artifacts/bhala",
            "/about",
            "/empire",
            "/naval",
            "/administration",
            "/forts/raigad-fort",
            "/warriors/chhatrapati-shivaji-maharaj",
            "/battles/battle-of-pratapgad",
            "/timeline",
        ]:
            resp = client.get(route)
            assert resp.status_code == 200, route
            html = resp.get_data(as_text=True)
            assert "data-disclosure-toggle" in html, f"Missing Learn More disclosure on {route}"
            assert "data-disclosure-panel" in html, f"Missing disclosure panel on {route}"
            assert "data-disclosure-close" in html, f"Missing Back/Close button on {route}"
            assert "<script>" not in html, f"Inline script found on {route}"


def test_repair_regressions_db_uri_fk_delete_glbs_and_dedup(tmp_path):
    from config import BASE_DIR, _normalize_database_uri
    from ai3d.service import validate_and_inspect_model_file
    from models import Battle, Fort, HistoricalLocation, TimelineEvent, Warrior

    # 1. Relative sqlite:///instance/... normalizes to BASE_DIR/instance/... (never instance/instance/)
    normalized = _normalize_database_uri("sqlite:///instance/maratha_astra.db")
    assert normalized == f"sqlite:///{os.path.join(BASE_DIR, 'instance', 'maratha_astra.db')}"
    assert "instance/instance" not in normalized

    # 2. All four bundled local GLB models pass structure + geometry validation
    for fname in ("bhala.glb", "katar.glb", "bichwa.glb", "wagh_nakh.glb"):
        fpath = os.path.join(BASE_DIR, "static", "models", fname)
        size_b, verts, faces = validate_and_inspect_model_file(fpath, "glb")
        assert size_b > 1000
        assert verts >= 100
        assert faces >= 100

    # 3. FK-safe deletion under SQLite PRAGMA foreign_keys=ON + disclosure deduplication
    db_file = tmp_path / "repair_test.db"
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "repair-test-secret-key-at-least-24-chars",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "TestCuratorPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "m"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "p"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "h"),
        "GENERATED_MODEL_FOLDER": str(tmp_path / "gm"),
        "GENERATED_MODEL_STAGING_FOLDER": str(tmp_path / "gs"),
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()
        raigad = Fort.query.filter_by(slug="raigad-fort").first()
        pratap = Battle.query.filter_by(slug="battle-of-pratapgad").first()
        shivaji = Warrior.query.filter_by(slug="chhatrapati-shivaji-maharaj").first()
        assert raigad and pratap and shivaji
        raigad_id, pratap_id, shivaji_id = raigad.id, pratap.id, shivaji.id
        raigad_bg_prefix = raigad.historical_background[:60]
        pratap_bg_prefix = pratap.historical_background[:60]

    with app.test_client() as client:
        # fort_detail and battle_detail must NOT duplicate background prose outside the collapsed panel
        import html as html_lib
        fort_html = client.get("/forts/raigad-fort").get_data(as_text=True)
        fort_main = html_lib.unescape(fort_html.split("<main", 1)[1])
        assert fort_main.count(raigad_bg_prefix) == 1
        battle_html = client.get("/battles/battle-of-pratapgad").get_data(as_text=True)
        battle_main = html_lib.unescape(battle_html.split("<main", 1)[1])
        assert battle_main.count(pratap_bg_prefix) == 1

        # Log in and verify deleting linked Fort, Battle, and Warrior succeeds cleanly
        client.post(
            "/admin/login",
            data={
                "username": app.config["DEFAULT_ADMIN_USERNAME"],
                "password": app.config["DEFAULT_ADMIN_PASSWORD"],
            },
            follow_redirects=True,
        )
        assert client.post(f"/admin/forts/{raigad_id}/delete", follow_redirects=True).status_code == 200
        assert client.post(f"/admin/battles/{pratap_id}/delete", follow_redirects=True).status_code == 200
        assert client.post(f"/admin/warriors/{shivaji_id}/delete", follow_redirects=True).status_code == 200

    with app.app_context():
        assert db.session.get(Fort, raigad_id) is None
        assert db.session.get(Battle, pratap_id) is None
        assert db.session.get(Warrior, shivaji_id) is None
        assert TimelineEvent.query.filter_by(fort_id=raigad_id).count() == 0
        assert TimelineEvent.query.filter_by(battle_id=pratap_id).count() == 0
        assert TimelineEvent.query.filter_by(warrior_id=shivaji_id).count() == 0
        assert HistoricalLocation.query.filter_by(fort_id=raigad_id).count() == 0
        assert HistoricalLocation.query.filter_by(battle_id=pratap_id).count() == 0
