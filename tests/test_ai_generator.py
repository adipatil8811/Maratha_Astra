import io
import json
import os
import time

from PIL import Image
import trimesh

from app import create_app
from heritage_seed import seed_heritage_database
from models import ArtifactGenerationJob, ArtifactPhoto, WeaponArtifact, db
from seed_data import seed_database


def _make_img(fmt="PNG", color=(190, 145, 65), size=(40, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format=fmt)
    return buf.getvalue()


def _make_glb() -> bytes:
    mesh = trimesh.creation.icosphere(subdivisions=1, radius=0.4)
    return trimesh.Scene(mesh).export(file_type="glb")


class _FakeHttpResp:
    def __init__(self, body: str):
        self._data = body.encode("utf-8")
        self.headers = {"Content-Type": "application/json"}

    def read(self, amt=None):
        return self._data if amt is None else self._data[:amt]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _make_app(tmp_path, csrf_enabled=False, meshy_key="msy-test-key-never-leak"):
    db_file = tmp_path / "aigen.db"
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": csrf_enabled,
        "SECRET_KEY": "aigen-test-secret-key-24-chars",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "TestCuratorPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "uploads" / "models"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "uploads" / "photos"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "uploads" / "heritage"),
        "GENERATED_MODEL_FOLDER": str(tmp_path / "static" / "generated_models"),
        "GENERATED_MODEL_STAGING_FOLDER": str(tmp_path / "instance" / "generated_models_staging"),
        "MESHY_API_KEY": meshy_key,
        "TRIPO_API_KEY": "",
        "AI_3D_PROVIDER": "meshy",
        "AI_3D_POLL_INTERVAL_SECONDS": 0.05,
        "AI_3D_JOB_TIMEOUT_SECONDS": 15,
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()
    return app


def test_ai_generator_auth_and_csrf_guards(tmp_path):
    app = _make_app(tmp_path, csrf_enabled=True)
    with app.test_client() as client:
        for method, url in [
            ("GET", "/admin/ai-generator"),
            ("GET", "/admin/ai-generator/models"),
            ("POST", "/admin/ai-generator/validate-images"),
            ("POST", "/admin/ai-generator/upload"),
            ("POST", "/admin/artifacts/1/ai-3d/draft"),
            ("POST", "/admin/artifacts/1/ai-3d/approve-publish"),
        ]:
            resp = client.post(url) if method == "POST" else client.get(url)
            # Without CSRF token, POST returns 400 (CSRF block) OR redirects to login
            if method == "POST":
                assert resp.status_code in {302, 400}
            else:
                assert resp.status_code == 302
                assert "/admin/login" in resp.headers["Location"]


def test_mode_a_single_and_mode_b_multiview_full_workflow(tmp_path, monkeypatch):
    app = _make_app(tmp_path, csrf_enabled=False)
    real_glb = _make_glb()
    seen_posts = []

    def fake_urlopen(req, timeout=60):
        body = req.data.decode("utf-8", errors="ignore") if req.data else ""
        if req.method == "POST":
            seen_posts.append((req.full_url, json.loads(body) if body else {}))
        if req.full_url.endswith("/openapi/v2/image-to-3d"):
            return _FakeHttpResp(json.dumps({"id": "meshy-single-101", "status": "PENDING"}))
        if req.full_url.endswith("/openapi/v2/multi-image-to-3d"):
            return _FakeHttpResp(json.dumps({"id": "meshy-multi-202", "status": "PENDING"}))
        if "/openapi/v2/tasks/meshy-single-101" in req.full_url:
            return _FakeHttpResp(json.dumps({
                "id": "meshy-single-101",
                "status": "SUCCEEDED",
                "progress": 100,
                "output": {"model_urls": {"glb": "https://assets.meshy.ai/out/single.glb"}},
            }))
        if "/openapi/v2/tasks/meshy-multi-202" in req.full_url:
            return _FakeHttpResp(json.dumps({
                "id": "meshy-multi-202",
                "status": "SUCCEEDED",
                "progress": 100,
                "output": {"model_urls": {"glb": "https://assets.meshy.ai/out/multi.glb"}},
            }))
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    def fake_dl(url, dest_path, allowed_suffixes, max_bytes, timeout=90):
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as fh:
            fh.write(real_glb)
        return len(real_glb)

    monkeypatch.setattr("ai3d.providers.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("ai3d.service.download_model_stream", fake_dl)

    with app.test_client() as client:
        client.post(
            "/admin/login",
            data={"username": "admin", "password": "TestCuratorPassword!2026"},
            follow_redirects=True,
        )

        # Page loads with zero API key leak and zero inline JS
        gen_page = client.get("/admin/ai-generator")
        assert gen_page.status_code == 200
        g_html = gen_page.get_data(as_text=True)
        assert "AI 3D Model Generator" in g_html
        assert "Model Management" in g_html
        assert "msy-test-key-never-leak" not in g_html
        assert "<script>" not in g_html

        # Image validation endpoint: rejects fake PNG, accepts real JPG/PNG/WebP
        bad_val = client.post(
            "/admin/ai-generator/validate-images",
            data={"mode": "single", "images": (io.BytesIO(b"not an image"), "spoof.png")},
            content_type="multipart/form-data",
        )
        assert bad_val.status_code == 400
        assert bad_val.get_json()["ok"] is False

        ok_val = client.post(
            "/admin/ai-generator/validate-images",
            data={
                "mode": "multiview",
                "images": [
                    (io.BytesIO(_make_img("JPEG")), "front.jpg"),
                    (io.BytesIO(_make_img("PNG")), "back.png"),
                    (io.BytesIO(_make_img("WEBP")), "left.webp"),
                    (io.BytesIO(_make_img("PNG")), "right.png"),
                    (io.BytesIO(_make_img("PNG")), "top.png"),
                    (io.BytesIO(_make_img("PNG")), "closeup.png"),
                ],
            },
            content_type="multipart/form-data",
        )
        assert ok_val.status_code == 200
        ov = ok_val.get_json()
        assert ov["ok"] is True
        assert ov["count"] == 6
        assert "up to 4 views" in ov["provider_limit_note"]

        # ---------- MODE A: Single Image -> Generate -> Draft -> Approve & Publish ----------
        up_a = client.post(
            "/admin/ai-generator/upload",
            data={
                "mode": "single",
                "name": "Peshkabz Mode A",
                "category": "Daggers & Concealed",
                "origin_classification": "Maratha-Associated Arms",
                "short_description": "Reinforced armor-piercing dagger.",
                "images": (io.BytesIO(_make_img("PNG")), "peshkabz.png"),
                "angles": "front",
            },
            content_type="multipart/form-data",
        )
        assert up_a.status_code == 201
        info_a = up_a.get_json()
        aid_a = info_a["artifact_id"]

        gen_a = client.post(
            info_a["generate_url"],
            data={"ai_provider": "meshy", "ai_input_mode": "single", "ai_geometry_quality": "standard"},
            headers={"Accept": "application/json"},
        )
        assert gen_a.status_code == 202

        st_a = None
        for _ in range(60):
            st_a = client.get(info_a["status_url"]).get_json()
            if st_a["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert st_a["status"] == "completed"
        assert st_a["task_id"] == "meshy-single-101"

        # Save as Draft -> appears in 'draft' bucket, NOT published on public site!
        draft_resp = client.post(info_a["draft_url"], headers={"Accept": "application/json"})
        assert draft_resp.status_code == 200
        assert draft_resp.get_json()["status"]["status"] == "draft"
        buckets_mid = client.get("/admin/ai-generator/models").get_json()["buckets"]
        assert any(x["artifact_id"] == aid_a for x in buckets_mid["draft"])
        assert all(x["artifact_id"] != aid_a for x in buckets_mid["published"])

        # Approve & Publish directly into public Three.js 3D viewer!
        pub_a = client.post(info_a["approve_publish_url"], headers={"Accept": "application/json"})
        assert pub_a.status_code == 200
        pub_data = pub_a.get_json()
        assert pub_data["ok"] is True
        assert pub_data["public_url"] == "/artifacts/peshkabz-mode-a"

        detail_html = client.get(pub_data["public_url"]).get_data(as_text=True)
        assert "data-glb-viewer" in detail_html
        assert "generated_models/" in detail_html
        assert "Reinforced armor-piercing dagger." in detail_html

        buckets_pub = client.get("/admin/ai-generator/models").get_json()["buckets"]
        assert any(x["artifact_id"] == aid_a for x in buckets_pub["published"])

        # ---------- MODE B: Multi-Image (6 views archived, 4 sent to Meshy v2) ----------
        up_b = client.post(
            "/admin/ai-generator/upload",
            data={
                "mode": "multiview",
                "name": "Bhawani Talwar Mode B",
                "category": "Swords & Blades",
                "origin_classification": "Maratha-Associated Arms",
                "short_description": "Six-view archival reconstruction test.",
                "images": [
                    (io.BytesIO(_make_img("JPEG")), "front.jpg"),
                    (io.BytesIO(_make_img("PNG")), "back.png"),
                    (io.BytesIO(_make_img("WEBP")), "left.webp"),
                    (io.BytesIO(_make_img("PNG")), "right.png"),
                    (io.BytesIO(_make_img("PNG")), "top.png"),
                    (io.BytesIO(_make_img("PNG")), "closeup.png"),
                ],
                "angles": ["front", "back", "left", "right", "top", "closeup"],
            },
            content_type="multipart/form-data",
        )
        assert up_b.status_code == 201
        info_b = up_b.get_json()
        aid_b = info_b["artifact_id"]
        assert "up to 4 primary angles" in info_b["provider_limit_note"]

        with app.app_context():
            stored_angles = sorted(p.angle_label for p in ArtifactPhoto.query.filter_by(artifact_id=aid_b).all())
            assert stored_angles == ["back", "closeup", "front", "left", "right", "top"]

        gen_b = client.post(
            info_b["generate_url"],
            data={"ai_provider": "meshy", "ai_input_mode": "multiview", "ai_geometry_quality": "detailed"},
            headers={"Accept": "application/json"},
        )
        assert gen_b.status_code == 202

        st_b = None
        for _ in range(60):
            st_b = client.get(info_b["status_url"]).get_json()
            if st_b["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)
        assert st_b["status"] == "completed"
        assert st_b["task_id"] == "meshy-multi-202"

        mv_call = next(payload for url, payload in seen_posts if url.endswith("/openapi/v2/multi-image-to-3d"))
        assert len(mv_call["image_urls"]) == 4

        # Verify model management buckets & delete draft without removing weapon photos
        buckets_b = client.get("/admin/ai-generator/models").get_json()["buckets"]
        assert any(x["artifact_id"] == aid_b for x in buckets_b["completed"])

        client.post(f"/admin/artifacts/{aid_b}/ai-3d/delete", headers={"Accept": "application/json"})
        with app.app_context():
            assert len(ArtifactPhoto.query.filter_by(artifact_id=aid_b).all()) == 6
            assert db.session.get(WeaponArtifact, aid_b).generation_status == "none"


def test_missing_api_key_never_simulates_3d_model(tmp_path):
    app = _make_app(tmp_path, csrf_enabled=False, meshy_key="")
    with app.test_client() as client:
        client.post(
            "/admin/login",
            data={"username": "admin", "password": "TestCuratorPassword!2026"},
            follow_redirects=True,
        )
        resp = client.post(
            "/admin/artifacts/1/ai-3d/generate",
            data={"ai_provider": "meshy", "ai_input_mode": "single"},
            headers={"Accept": "application/json"},
        )
        assert resp.status_code == 400
        assert "not configured" in resp.get_json()["error"].lower()
        with app.app_context():
            art = db.session.get(WeaponArtifact, 1)
            assert art.generated_model_path == ""
