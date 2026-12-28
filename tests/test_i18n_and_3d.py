import io
import os
import re

from PIL import Image
import trimesh

from app import create_app
from heritage_seed import seed_heritage_database
from i18n import _JS_KEYS
from i18n.taxonomy_mr import TAXONOMY_MR
from i18n.translations_en import TRANSLATIONS_EN
from i18n.translations_mr import TRANSLATIONS_MR
from migrations import run_schema_migrations
from models import WeaponArtifact, db
from seed_data import seed_database


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color=(190, 145, 65)).save(buf, format="PNG")
    return buf.getvalue()


def _make_glb_bytes() -> bytes:
    mesh = trimesh.creation.box(extents=[0.4, 1.2, 0.2])
    return trimesh.Scene(mesh).export(file_type="glb")


def test_translation_dictionaries_and_template_keys_complete():
    en_keys = set(TRANSLATIONS_EN.keys())
    mr_keys = set(TRANSLATIONS_MR.keys())
    assert en_keys == mr_keys

    for key in _JS_KEYS:
        assert key in en_keys
        assert key in mr_keys

    # Every t('...') call in every Jinja template must exist in both EN and MR dictionaries
    template_keys = set()
    for root, _, files in os.walk("templates"):
        for fname in files:
            if fname.endswith(".html"):
                src = open(os.path.join(root, fname), encoding="utf-8").read()
                template_keys.update(re.findall(r"\bt\(\s*['\"]([^'\"]+)['\"]", src))
                # Ensure strict CSP: zero inline executable <script> tags
                for tag in re.findall(r"<script\b[^>]*>", src, flags=re.IGNORECASE):
                    if "application/ld+json" in tag or "application/json" in tag or "src=" in tag:
                        continue
                    raise AssertionError(f"Disallowed inline <script> in {fname}: {tag}")

    missing_en = sorted(template_keys - en_keys)
    missing_mr = sorted(template_keys - mr_keys)
    assert missing_en == []
    assert missing_mr == []


def test_bilingual_switching_persistence_and_dual_engine_3d_paths(tmp_path):
    db_file = tmp_path / "bilingual_3d.db"
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "test-bilingual-secret-key-24-chars",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "TestCuratorPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "uploads" / "models"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "uploads" / "photos"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "uploads" / "heritage"),
        "GENERATED_MODEL_FOLDER": str(tmp_path / "static" / "generated_models"),
        "GENERATED_MODEL_STAGING_FOLDER": str(tmp_path / "instance" / "generated_models_staging"),
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        run_schema_migrations(db)
        seed_database()
        seed_heritage_database()

        # Verify all DB taxonomy strings are covered in TAXONOMY_MR
        for w in WeaponArtifact.query.all():
            assert w.category in TAXONOMY_MR
            assert w.origin_classification in TAXONOMY_MR

    with app.test_client() as client:
        # Verify default English & dual-engine artifacts expose available GLB URLs
        katar_html = client.get("/artifacts/katar").get_data(as_text=True)
        assert 'data-active-method="sketchfab"' in katar_html
        assert 'data-glb-url="/static/models/katar.glb"' in katar_html
        assert 'data-action="switch-engine"' in katar_html

        bhala_html = client.get("/artifacts/bhala").get_data(as_text=True)
        assert 'data-active-method="local_glb"' in bhala_html
        assert 'data-glb-url="/static/models/bhala.glb"' in bhala_html
        assert "data-glb-viewer" in bhala_html

        # Switch to Marathi via /api/language and verify cookie + persistence
        lang_resp = client.post("/api/language", json={"lang": "mr"})
        assert lang_resp.status_code == 200
        assert lang_resp.get_json() == {"ok": True, "lang": "mr"}
        assert "ma_lang=mr" in lang_resp.headers.get("Set-Cookie", "")

        for route in [
            "/",
            "/models",
            "/artifacts",
            "/artifacts/bhala",
            "/artifacts/katar",
            "/warriors",
            "/forts",
            "/battles",
            "/empire",
            "/naval",
            "/administration",
            "/timeline",
            "/about",
        ]:
            resp = client.get(route)
            assert resp.status_code == 200, f"{route} failed in Marathi"
            html = resp.get_data(as_text=True)
            assert '<html lang="mr">' in html
            # Ensure no raw broken keys rendered
            assert "nav.brand" not in html
            assert "filters.all_eras" not in html
            assert "filters.clear" not in html

        # Marathi search works on weapon Marathi names
        mr_search = client.get("/api/search?q=भाला").get_json()
        assert any(r["url"].endswith("/artifacts/bhala") for r in mr_search["results"])

        # Switch back to English cleanly
        en_resp = client.post("/api/language", json={"lang": "en"})
        assert en_resp.status_code == 200
        assert '<html lang="en">' in client.get("/").get_data(as_text=True)

        # Admin bilingual artifact creation, GLB upload, and delete cleanup
        client.post(
            "/admin/login",
            data={
                "username": app.config["DEFAULT_ADMIN_USERNAME"],
                "password": app.config["DEFAULT_ADMIN_PASSWORD"],
            },
            follow_redirects=True,
        )
        client.post(
            "/admin/artifacts/new",
            data={
                "name": "Chilkhhat Helmet",
                "name_mr": "चिलखत शिरस्त्राण",
                "subtitle": "Riveted Iron Helmet",
                "subtitle_mr": "लोखंडी ऐतिहासिक शिरस्त्राण",
                "category": "Shields & Armour",
                "origin_classification": "Maratha-Associated Arms",
                "render_method": "local_glb",
                "existing_local_model": "__keep__",
                "local_model_file": (io.BytesIO(_make_glb_bytes()), "helmet.glb"),
                "short_description": "Protective iron headpiece.",
                "short_description_mr": "संरक्षणात्मक लोखंडी शिरस्त्राण.",
                "primary_photo_file": (io.BytesIO(_make_png_bytes()), "helmet.png"),
                "is_published": "on",
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )

        # Verify Marathi & English versions display properly
        mr_detail = client.get("/artifacts/chilkhhat-helmet?lang=mr").get_data(as_text=True)
        assert "चिलखत शिरस्त्राण" in mr_detail
        assert "संरक्षणात्मक लोखंडी शिरस्त्राण." in mr_detail

        en_detail = client.get("/artifacts/chilkhhat-helmet?lang=en").get_data(as_text=True)
        assert "Chilkhhat Helmet" in en_detail
        assert "Protective iron headpiece." in en_detail

        # Verify Admin AI 3D page loads cleanly in Marathi as well
        bulk_mr = client.get("/admin/ai-3d?lang=mr")
        assert bulk_mr.status_code == 200
        assert "एआय ३डी मॉडेल रूपांतरण" in bulk_mr.get_data(as_text=True)

        # Cleanup created artifact and verify DB deletion works
        with app.app_context():
            created = WeaponArtifact.query.filter_by(slug="chilkhhat-helmet").first()
            assert created is not None
            cid = created.id
        del_resp = client.post(f"/admin/artifacts/{cid}/delete", follow_redirects=True)
        assert del_resp.status_code == 200
        with app.app_context():
            assert db.session.get(WeaponArtifact, cid) is None
