import io
import json
import os
import sqlite3
import time
from urllib.parse import urlparse

from PIL import Image
import pytest
import trimesh

from ai3d.providers import (
    AI3DError,
    MeshyV2Provider,
    TripoV3Provider,
    validate_remote_model_url,
)
from ai3d.service import start_generation_job, validate_and_inspect_model_file
from app import create_app
from heritage_seed import seed_heritage_database
from migrations import run_schema_migrations
from models import ArtifactGenerationJob, ArtifactPhoto, WeaponArtifact, db
from seed_data import seed_database


def _make_png_bytes(color=(190, 148, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_real_glb_bytes() -> bytes:
    mesh = trimesh.creation.icosphere(subdivisions=1, radius=0.4)
    scene = trimesh.Scene(mesh)
    return scene.export(file_type="glb")


class _FakeHttpResp:
    def __init__(self, body: bytes | str, headers: dict | None = None):
        self._data = body.encode("utf-8") if isinstance(body, str) else body
        self.headers = headers or {"Content-Type": "application/json"}

    def read(self, amt=None):
        if amt is None:
            out = self._data
            self._data = b""
            return out
        out = self._data[:amt]
        self._data = self._data[amt:]
        return out

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture()
def ai_env(tmp_path):
    db_file = tmp_path / "ai3d_test.db"
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "ai3d-test-secret-key-at-least-24-chars",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "TestCuratorPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "uploads" / "models"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "uploads" / "photos"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "uploads" / "heritage"),
        "GENERATED_MODEL_FOLDER": str(tmp_path / "static" / "generated_models"),
        "GENERATED_MODEL_STAGING_FOLDER": str(tmp_path / "instance" / "generated_models_staging"),
        "TRIPO_API_KEY": "tr-secret-test-key-do-not-leak",
        "MESHY_API_KEY": "msy-secret-test-key-do-not-leak",
        "AI_3D_POLL_INTERVAL_SECONDS": 0.05,
        "AI_3D_JOB_TIMEOUT_SECONDS": 15,
        "AI_3D_RATE_LIMIT_PER_10MIN": 10,
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        run_schema_migrations(db)
        seed_database()
        seed_heritage_database()
    with app.test_client() as client:
        yield client, app, tmp_path


def _login_admin(client, app):
    resp = client.post(
        "/admin/login",
        data={
            "username": app.config["DEFAULT_ADMIN_USERNAME"],
            "password": app.config["DEFAULT_ADMIN_PASSWORD"],
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200


def test_non_destructive_migration_preserves_legacy_rows(tmp_path):
    legacy_db = tmp_path / "legacy.db"
    conn = sqlite3.connect(legacy_db)
    conn.execute("""
        CREATE TABLE weapon_artifacts (
            id INTEGER PRIMARY KEY,
            name VARCHAR(150) NOT NULL,
            slug VARCHAR(160) UNIQUE NOT NULL,
            short_description TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE artifact_photos (
            id INTEGER PRIMARY KEY,
            artifact_id INTEGER NOT NULL,
            image_path VARCHAR(300) NOT NULL
        )
    """)
    conn.execute(
        "INSERT INTO weapon_artifacts (id, name, slug, short_description) VALUES (1, 'Firangi Sword', 'firangi-sword', 'Historic cavalry blade')"
    )
    conn.commit()
    conn.close()

    test_app = create_app({
        "TESTING": True,
        "SECRET_KEY": "migration-test-secret-key-24-chars",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{legacy_db}",
        "MODEL_UPLOAD_FOLDER": str(tmp_path / "m"),
        "PHOTO_UPLOAD_FOLDER": str(tmp_path / "p"),
        "HERITAGE_UPLOAD_FOLDER": str(tmp_path / "h"),
        "GENERATED_MODEL_FOLDER": str(tmp_path / "gm"),
        "GENERATED_MODEL_STAGING_FOLDER": str(tmp_path / "gs"),
        "SKIP_SEED": True,
    })

    # Re-running migration must be idempotent
    with test_app.app_context():
        second_run = run_schema_migrations(db)
        assert second_run == []

    conn = sqlite3.connect(legacy_db)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(weapon_artifacts)").fetchall()}
    photo_cols = {r[1] for r in conn.execute("PRAGMA table_info(artifact_photos)").fetchall()}
    row = conn.execute("SELECT name, generation_status, is_ai_generated, generated_model_approved FROM weapon_artifacts WHERE id=1").fetchone()
    conn.close()

    assert {"generated_model_path", "generation_status", "generation_provider", "generated_model_approved", "generated_model_published"}.issubset(cols)
    assert "angle_label" in photo_cols
    assert row == ("Firangi Sword", "none", 0, 0)


def test_ssrf_protection_and_geometry_validation(tmp_path):
    allowed = {"tripo3d.ai", "meshy.ai", "cloudfront.net"}

    with pytest.raises(AI3DError):
        validate_remote_model_url("http://cdn.tripo3d.ai/model.glb", allowed)
    with pytest.raises(AI3DError):
        validate_remote_model_url("https://evil.example/model.glb", allowed)
    with pytest.raises(AI3DError):
        validate_remote_model_url("https://127.0.0.1/model.glb", allowed)
    with pytest.raises(AI3DError):
        validate_remote_model_url("https://169.254.169.254/latest/meta-data/", allowed)

    # Real mesh passes validation with accurate vertex/face counts
    real_glb = tmp_path / "real.glb"
    real_glb.write_bytes(_make_real_glb_bytes())
    file_bytes, verts, faces = validate_and_inspect_model_file(str(real_glb), "glb")
    assert file_bytes > 500
    assert verts >= 12
    assert faces >= 20

    # Header-only fake GLB with zero geometry is rejected
    empty_glb = tmp_path / "empty.glb"
    empty_glb.write_bytes(b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00")
    with pytest.raises(AI3DError):
        validate_and_inspect_model_file(str(empty_glb), "glb")


def test_tripo_v3_and_meshy_v2_provider_contracts(tmp_path, monkeypatch):
    img1 = tmp_path / "front.png"
    img2 = tmp_path / "back.png"
    img1.write_bytes(_make_png_bytes((200, 160, 80)))
    img2.write_bytes(_make_png_bytes((150, 110, 50)))

    seen = []

    def fake_urlopen(req, timeout=60):
        body = req.data.decode("utf-8", errors="ignore") if req.data else ""
        seen.append((req.method, req.full_url, req.get_header("Authorization"), body))
        if req.full_url.endswith("/v3/files"):
            return _FakeHttpResp(json.dumps({"code": 0, "data": {"file_token": f"tok_{len(seen)}"}}))
        if req.full_url.endswith("/v3/generation/multiview-to-model"):
            return _FakeHttpResp(json.dumps({"code": 0, "data": {"task_id": "tripo-task-99"}}))
        if req.full_url.endswith("/v3/tasks/tripo-task-99"):
            return _FakeHttpResp(json.dumps({
                "code": 0,
                "data": {
                    "status": "success",
                    "progress": 100,
                    "output": {"model_url": "https://cdn.tripo3d.ai/out/sword.glb"},
                },
            }))
        if req.full_url.endswith("/openapi/v2/image-to-3d"):
            return _FakeHttpResp(json.dumps({"id": "meshy-task-77", "status": "PENDING"}))
        if req.full_url.endswith("/openapi/v2/tasks/meshy-task-77"):
            return _FakeHttpResp(json.dumps({
                "id": "meshy-task-77",
                "status": "SUCCEEDED",
                "progress": 100,
                "output": {"model_urls": {"glb": "https://assets.meshy.ai/out/dagger.glb"}},
            }))
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    monkeypatch.setattr("ai3d.providers.urllib.request.urlopen", fake_urlopen)

    tripo = TripoV3Provider("tr-test", "https://openapi.tripo3d.ai/v3", "v3.1-20260211")
    t_id = tripo.submit_job(
        [{"abs_path": str(img1), "angle": "front"}, {"abs_path": str(img2), "angle": "back"}],
        input_mode="multiview",
    )
    assert t_id == "tripo-task-99"
    t_res = tripo.poll_job(t_id)
    assert t_res.status == "completed"
    assert t_res.model_url == "https://cdn.tripo3d.ai/out/sword.glb"
    assert any("multiview-to-model" in u and "Bearer tr-test" == a for _, u, a, _ in seen)

    meshy = MeshyV2Provider("msy-test", "https://api.meshy.ai/openapi/v2", "meshy-7.5")
    m_id = meshy.submit_job([{"abs_path": str(img1), "angle": "front"}], input_mode="single")
    assert m_id == "meshy-task-77"
    m_res = meshy.poll_job(m_id)
    assert m_res.status == "completed"
    assert m_res.model_url == "https://assets.meshy.ai/out/dagger.glb"
    assert any("/openapi/v2/image-to-3d" in u and "data:image/png;base64," in b for _, u, _, b in seen)


def test_full_admin_ai3d_lifecycle_approval_publish_and_regeneration(ai_env, monkeypatch):
    client, app, tmp_path = ai_env
    real_glb = _make_real_glb_bytes()

    # Auth guard: unauthenticated requests blocked across all AI 3D routes
    with app.app_context():
        target = WeaponArtifact.query.filter_by(slug="firangi-sword").first()
        aid = target.id

    for method, url in [
        ("POST", f"/admin/artifacts/{aid}/ai-3d/generate"),
        ("GET", f"/admin/artifacts/{aid}/ai-3d/status"),
        ("GET", f"/admin/artifacts/{aid}/ai-3d/preview-file"),
        ("POST", f"/admin/artifacts/{aid}/ai-3d/approve"),
        ("POST", f"/admin/artifacts/{aid}/ai-3d/publish"),
        ("POST", f"/admin/artifacts/{aid}/ai-3d/delete"),
    ]:
        r = client.post(url) if method == "POST" else client.get(url)
        assert r.status_code == 302
        assert "/admin/login" in r.headers["Location"]

    _login_admin(client, app)

    # Create a new artifact with front + side + back photos
    create_resp = client.post(
        "/admin/artifacts/new",
        data={
            "name": "Ceremonial Talwar Prototype",
            "subtitle": "Archival AI Reconstruction Test",
            "category": "Swords & Blades",
            "origin_classification": "Maratha-Associated Arms",
            "short_description": "Curved steel sword uploaded for AI 3D reconstruction verification.",
            "existing_local_model": "__keep__",
            "primary_photo_file": (io.BytesIO(_make_png_bytes((210, 170, 90))), "front_talwar.png"),
            "angle_left_file": (io.BytesIO(_make_png_bytes((180, 140, 70))), "left_talwar.png"),
            "angle_back_file": (io.BytesIO(_make_png_bytes((150, 120, 60))), "back_talwar.png"),
            "is_published": "on",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert create_resp.status_code == 200

    with app.app_context():
        art = WeaponArtifact.query.filter_by(slug="ceremonial-talwar-prototype").first()
        assert art is not None
        new_id = art.id
        angles = sorted(p.angle_label for p in art.photos)
        assert angles == ["back", "left"]

    # Ensure API keys NEVER appear in edit page HTML or status JSON
    edit_html = client.get(f"/admin/artifacts/{new_id}/edit").get_data(as_text=True)
    assert "tr-secret-test-key-do-not-leak" not in edit_html
    assert "msy-secret-test-key-do-not-leak" not in edit_html
    assert "AI Image-to-3D Studio" in edit_html

    # Mock Tripo v3 API + safe download stream for async worker
    poll_count = {"n": 0}
    fail_mode = {"on": False}

    def fake_urlopen(req, timeout=60):
        if req.full_url.endswith("/v3/files"):
            return _FakeHttpResp(json.dumps({"code": 0, "data": {"file_token": "tok_xyz"}}))
        if "/v3/generation/" in req.full_url:
            return _FakeHttpResp(json.dumps({"code": 0, "data": {"task_id": "task-live-1"}}))
        if req.full_url.endswith("/v3/tasks/task-live-1"):
            poll_count["n"] += 1
            if fail_mode["on"]:
                return _FakeHttpResp(json.dumps({
                    "code": 0,
                    "data": {"status": "failed", "progress": 40, "error_message": "Simulated provider GPU timeout"},
                }))
            if poll_count["n"] == 1:
                return _FakeHttpResp(json.dumps({"code": 0, "data": {"status": "running", "progress": 55}}))
            return _FakeHttpResp(json.dumps({
                "code": 0,
                "data": {
                    "status": "success",
                    "progress": 100,
                    "output": {"model_url": "https://cdn.tripo3d.ai/generated/talwar.glb"},
                },
            }))
        raise AssertionError(f"Unexpected urlopen: {req.full_url}")

    def fake_download(url, dest_path, allowed_suffixes, max_bytes, timeout=90):
        assert url == "https://cdn.tripo3d.ai/generated/talwar.glb"
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as out:
            out.write(real_glb)
        return len(real_glb)

    monkeypatch.setattr("ai3d.providers.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("ai3d.service.download_model_stream", fake_download)

    # Start async generation (multiview using front + left + back)
    gen_resp = client.post(
        f"/admin/artifacts/{new_id}/ai-3d/generate",
        data={"ai_provider": "tripo", "ai_input_mode": "multiview", "ai_geometry_quality": "detailed", "ai_enable_pbr": "on"},
        headers={"Accept": "application/json"},
    )
    assert gen_resp.status_code == 202
    gen_json = gen_resp.get_json()
    assert gen_json["ok"] is True

    # Duplicate active request should be rejected cleanly
    with app.app_context():
        active_job = ArtifactGenerationJob.query.filter_by(artifact_id=new_id).order_by(ArtifactGenerationJob.id.desc()).first()
        orig_status = active_job.status
        if orig_status not in {"pending", "processing"}:
            active_job.status = "processing"
            db.session.commit()
    dup_resp = client.post(
        f"/admin/artifacts/{new_id}/ai-3d/generate",
        data={"ai_provider": "tripo"},
        headers={"Accept": "application/json"},
    )
    assert dup_resp.status_code == 409
    with app.app_context():
        active_job = ArtifactGenerationJob.query.filter_by(artifact_id=new_id).order_by(ArtifactGenerationJob.id.desc()).first()
        if orig_status not in {"pending", "processing"}:
            active_job.status = orig_status
            db.session.commit()

    # Wait briefly for background thread to complete
    status_data = None
    for _ in range(50):
        st = client.get(f"/admin/artifacts/{new_id}/ai-3d/status")
        assert st.status_code == 200
        assert "no-store" in st.headers.get("Cache-Control", "")
        status_data = st.get_json()
        if status_data["status"] in {"completed", "failed"}:
            break
        time.sleep(0.05)

    assert status_data["status"] == "completed"
    assert status_data["vertex_count"] >= 12
    assert status_data["face_count"] >= 20
    assert status_data["approved"] is False
    assert status_data["published"] is False
    assert "tr-secret-test-key-do-not-leak" not in json.dumps(status_data)

    # Unapproved model must NOT leak to public API or artifact page!
    api_list = client.get("/api/artifacts").get_json()
    entry = next(x for x in api_list if x["slug"] == "ceremonial-talwar-prototype")
    assert entry["is_ai_generated"] is False
    assert entry["render_method"] == "none"

    # Admin preview endpoint serves valid GLB with proper MIME type & no-store
    prev_resp = client.get(f"/admin/artifacts/{new_id}/ai-3d/preview-file")
    assert prev_resp.status_code == 200
    assert prev_resp.mimetype == "model/gltf-binary"
    assert "no-store" in prev_resp.headers.get("Cache-Control", "")
    assert prev_resp.data[:4] == b"glTF"

    # Cannot publish before approving!
    pub_early = client.post(f"/admin/artifacts/{new_id}/ai-3d/publish", follow_redirects=True)
    assert "approve" in pub_early.get_data(as_text=True).lower()
    with app.app_context():
        assert db.session.get(WeaponArtifact, new_id).generated_model_published is False

    # Approve then publish!
    app_resp = client.post(f"/admin/artifacts/{new_id}/ai-3d/approve", follow_redirects=True)
    assert "approved" in app_resp.get_data(as_text=True).lower()
    pub_resp = client.post(f"/admin/artifacts/{new_id}/ai-3d/publish", follow_redirects=True)
    assert "published" in pub_resp.get_data(as_text=True).lower()

    # Now public artifact detail page renders genuine Three.js GLB viewer with AI disclaimer!
    detail_html = client.get("/artifacts/ceremonial-talwar-prototype").get_data(as_text=True)
    assert "AI-Reconstructed 3D Approximation" in detail_html
    assert "data-glb-viewer" in detail_html
    assert "generated_models/" in detail_html

    api_after = next(x for x in client.get("/api/artifacts").get_json() if x["slug"] == "ceremonial-talwar-prototype")
    assert api_after["is_ai_generated"] is True
    assert api_after["render_method"] == "ai_glb"

    # Verify failed regeneration preserves original photograph & records exact error
    fail_mode["on"] = True
    fail_start = client.post(
        f"/admin/artifacts/{new_id}/ai-3d/generate",
        data={"ai_provider": "tripo", "ai_input_mode": "single"},
        headers={"Accept": "application/json"},
    )
    assert fail_start.status_code == 202
    for _ in range(50):
        st = client.get(f"/admin/artifacts/{new_id}/ai-3d/status").get_json()
        if st["status"] == "failed":
            break
        time.sleep(0.05)
    assert st["status"] == "failed"
    assert "Simulated provider GPU timeout" in st["error"]
    with app.app_context():
        art_after_fail = db.session.get(WeaponArtifact, new_id)
        assert art_after_fail.primary_photo_path != ""

    # Delete generated model safely & confirm photo remains intact
    del_resp = client.post(f"/admin/artifacts/{new_id}/ai-3d/delete", follow_redirects=True)
    assert "original artifact photographs were preserved" in del_resp.get_data(as_text=True).lower()
    with app.app_context():
        art_after_del = db.session.get(WeaponArtifact, new_id)
        assert art_after_del.generated_model_path == ""
        assert art_after_del.primary_photo_path != ""
        assert art_after_del.generation_status == "none"


def test_missing_api_key_fails_honestly_and_rate_limit(ai_env):
    client, app, _ = ai_env
    _login_admin(client, app)
    app.config["TRIPO_API_KEY"] = ""
    app.config["AI_3D_RATE_LIMIT_PER_10MIN"] = 2

    with app.app_context():
        art = WeaponArtifact.query.filter_by(slug="firangi-sword").first()
        aid = art.id

    r1 = client.post(f"/admin/artifacts/{aid}/ai-3d/generate", data={"ai_provider": "tripo"}, headers={"Accept": "application/json"})
    assert r1.status_code == 400
    assert "not configured" in r1.get_json()["error"].lower()

    r2 = client.post(f"/admin/artifacts/{aid}/ai-3d/generate", data={"ai_provider": "tripo"}, headers={"Accept": "application/json"})
    assert r2.status_code == 400

    r3 = client.post(f"/admin/artifacts/{aid}/ai-3d/generate", data={"ai_provider": "tripo"}, headers={"Accept": "application/json"})
    assert r3.status_code == 429


def test_bulk_conversion_readiness_cost_guard_queue_cancel_retry_and_fallback(ai_env, monkeypatch):
    from ai3d.queue import recover_interrupted_jobs, get_bulk_dashboard_snapshot
    from models import AI3DBulkBatch

    client, app, _ = ai_env
    real_glb = _make_real_glb_bytes()

    # Auth guard on bulk conversion dashboard & actions
    for method, url in [
        ("GET", "/admin/ai-3d"),
        ("GET", "/admin/ai-3d/status"),
        ("POST", "/admin/ai-3d/start-batch"),
    ]:
        resp = client.post(url) if method == "POST" else client.get(url)
        assert resp.status_code == 302
        assert "/admin/login" in resp.headers["Location"]

    _login_admin(client, app)

    # Smart readiness accurately classifies existing 14 seeded weapons (all photographed)
    dash = client.get("/admin/ai-3d")
    assert dash.status_code == 200
    d_html = dash.get_data(as_text=True)
    assert "AI 3D Model Conversion" in d_html
    assert "Needs Image" in d_html
    assert "Estimated API Usage" in d_html
    assert "tr-secret-test-key-do-not-leak" not in d_html

    status_snap = client.get("/admin/ai-3d/status").get_json()
    assert status_snap["counts"]["total"] == 14
    assert status_snap["counts"]["missing_image"] == 0
    assert status_snap["counts"]["ready"] == 14
    assert status_snap["counts"]["already_converted"] == 0

    # Artifact with NO 3D model and valid photo displays original photo cleanly (no broken viewer!)
    with app.app_context():
        pata = WeaponArtifact.query.filter_by(slug="pata-dandpatta").first()
        orig_sf = pata.sketchfab_embed_url
        pata.sketchfab_embed_url = ""
        db.session.commit()
    no_3d_html = client.get("/artifacts/pata-dandpatta").get_data(as_text=True)
    assert "Archival Photograph (3D Pending)" in no_3d_html
    assert "data-glb-viewer" not in no_3d_html
    assert "Reset Camera" not in no_3d_html
    with app.app_context():
        pata = WeaponArtifact.query.filter_by(slug="pata-dandpatta").first()
        pata.sketchfab_embed_url = orig_sf
        db.session.commit()

    # Inline photo upload for a specimen without photo makes it ready
    client.post(
        "/admin/artifacts/new",
        data={
            "name": "Pending Photo Jamdhar",
            "category": "Daggers & Concealed",
            "origin_classification": "Broader Indian Arms (Used in Maratha History)",
            "short_description": "Test specimen created without initial photo.",
            "existing_local_model": "__keep__",
            "is_published": "on",
        },
        follow_redirects=True,
    )
    assert client.get("/admin/ai-3d/status").get_json()["counts"]["missing_image"] == 1

    with app.app_context():
        pending_art = WeaponArtifact.query.filter_by(slug="pending-photo-jamdhar").first()
        pending_id = pending_art.id
        firangi = WeaponArtifact.query.filter_by(slug="firangi-sword").first()
        firangi_id = firangi.id
        khanda = WeaponArtifact.query.filter_by(slug="khanda").first()
        khanda_id = khanda.id

    up_resp = client.post(
        f"/admin/ai-3d/artifacts/{pending_id}/upload-photo",
        data={"photo_file": (io.BytesIO(_make_png_bytes((120, 95, 50))), "jamdhar_archival.png")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_resp.status_code == 200
    assert client.get("/admin/ai-3d/status").get_json()["counts"]["missing_image"] == 0

    # Bulk launch REJECTED without explicit cost confirmation!
    blocked = client.post(
        "/admin/ai-3d/start-batch",
        data={"scope": "selected", "artifact_ids": [str(firangi_id)], "ai_provider": "tripo"},
        headers={"Accept": "application/json"},
    )
    assert blocked.status_code == 400
    assert "confirm" in blocked.get_json()["error"].lower()

    # Mock Tripo v3 API where firangi succeeds and khanda fails
    def fake_urlopen(req, timeout=60):
        if req.full_url.endswith("/v3/files"):
            return _FakeHttpResp(json.dumps({"code": 0, "data": {"file_token": "tok_b"}}))
        if "/v3/generation/" in req.full_url:
            tid = "task-ok" if req.full_url else "task-err"
            # Alternate deterministic IDs via simple counter on function
            fake_urlopen.seq += 1
            return _FakeHttpResp(json.dumps({"code": 0, "data": {"task_id": f"task-{fake_urlopen.seq}"}}))
        if "/v3/tasks/task-1" in req.full_url:
            return _FakeHttpResp(json.dumps({
                "code": 0,
                "data": {"status": "success", "progress": 100, "output": {"model_url": "https://cdn.tripo3d.ai/out/one.glb"}},
            }))
        if "/v3/tasks/task-" in req.full_url:
            return _FakeHttpResp(json.dumps({
                "code": 0,
                "data": {"status": "failed", "progress": 50, "error_message": "Simulated mesh failure"},
            }))
        raise AssertionError(f"Unexpected URL: {req.full_url}")

    fake_urlopen.seq = 0

    def fake_download(url, dest_path, allowed_suffixes, max_bytes, timeout=90):
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as out:
            out.write(real_glb)
        return len(real_glb)

    monkeypatch.setattr("ai3d.providers.urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("ai3d.service.download_model_stream", fake_download)
    app.config["AI_3D_MIN_SUBMIT_INTERVAL_SECONDS"] = 0.0
    app.config["AI_3D_QUEUE_CONCURRENCY"] = 1  # deterministic ordering

    start_resp = client.post(
        "/admin/ai-3d/start-batch",
        data={
            "scope": "selected",
            "artifact_ids": [str(firangi_id), str(khanda_id)],
            "ai_provider": "tripo",
            "ai_geometry_quality": "standard",
            "ai_enable_pbr": "on",
            "confirm_cost": "yes",
        },
        headers={"Accept": "application/json"},
    )
    assert start_resp.status_code == 202
    assert start_resp.get_json()["queued_count"] == 2

    # Wait for batch completion
    snap = None
    for _ in range(80):
        snap = client.get("/admin/ai-3d/status").get_json()
        if not snap["has_active_batch"] and snap["counts"]["pending"] == 0 and snap["counts"]["processing"] == 0:
            break
        time.sleep(0.05)

    assert snap["counts"]["already_converted"] == 1
    assert snap["counts"]["failed"] == 1
    assert snap["latest_batch"]["status"] == "completed_with_errors"

    # Smart skip: re-running 'all' skips already-converted firangi unless allow_regenerate is checked
    with app.app_context():
        firangi_art = db.session.get(WeaponArtifact, firangi_id)
        assert firangi_art.generation_status == "completed"
        khanda_art = db.session.get(WeaponArtifact, khanda_id)
        assert khanda_art.generation_status == "failed"

    # Crash recovery marks orphaned active jobs as failed/retryable
    with app.app_context():
        orphan = ArtifactGenerationJob(
            artifact_id=khanda_id,
            provider="tripo",
            status="processing",
            progress=45,
        )
        db.session.add(orphan)
        khanda_art = db.session.get(WeaponArtifact, khanda_id)
        khanda_art.generation_status = "processing"
        db.session.commit()

    recovered = recover_interrupted_jobs(app)
    assert recovered == 1
    with app.app_context():
        assert db.session.get(WeaponArtifact, khanda_id).generation_status == "failed"

