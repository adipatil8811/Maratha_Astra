import logging
import os
import secrets
from flask import Response, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import check_password_hash, generate_password_hash

from ai3d import (
    AI3DError,
    ALLOWED_ANGLE_LABELS,
    approve_and_publish_model,
    approve_generated_model,
    cancel_bulk_batch,
    delete_generated_model,
    enqueue_bulk_conversion,
    estimate_conversion_cost,
    get_bulk_dashboard_snapshot,
    get_model_management_buckets,
    get_provider_statuses,
    publish_generated_model,
    reject_generated_model,
    save_generated_as_draft,
    serialize_generation_status,
    stage_manual_glb_model,
    start_generation_job,
)
from ai3d.service import _resolve_model_disk_path
from i18n import t
from models import (
    AdminUser,
    ArtifactGenerationJob,
    ArtifactPhoto,
    Battle,
    Fort,
    HeritageTopic,
    HistoricalDocument,
    HistoricalLocation,
    HistoricalPeriod,
    MediaAsset,
    TimelineEvent,
    Warrior,
    WeaponArtifact,
    db,
)
from security import is_safe_redirect_target, sanitize_external_url
from utils import (
    format_timeline_text,
    normalize_sketchfab_url,
    parse_references_input,
    parse_timeline_input,
    save_uploaded_file,
    slugify,
)

ORIGIN_CHOICES = [
    "Maratha-Associated Arms",
    "Indo-European / Maratha-Adopted Arms",
    "Broader Indian Arms (Used in Maratha History)",
    "Indo-Persian & Deccani Arms",
]

CATEGORY_CHOICES = [
    "Swords & Blades",
    "Daggers & Concealed",
    "Polearms & Spears",
    "Maces & Percussion",
    "Shields & Armour",
    "Bows & Missile Arms",
]

WARRIOR_ROLES = [
    "Rulers",
    "Military Commanders",
    "Naval Leaders",
    "Women in Maratha History",
    "Administrators",
    "Diplomats",
    "Regional Leaders",
]

FORT_TYPES = [
    "Hill Fort (Gad)",
    "Sea Fort (Janjira / Jaladurg)",
    "Coastal Fort",
    "Land Fort (Bhuikot)",
]

CAMPAIGN_TYPES = ["Land Battle", "Siege", "Naval Engagement", "Strategic Campaign"]
LOCATION_TYPES = ["Fort", "Naval Base", "Battlefield", "Historical Capital", "Regional Centre"]
TOPIC_GROUPS = ["empire", "naval", "administration", "culture"]


def _list_existing_local_models() -> list[str]:
    """Discover all .glb/.gltf files under static/models and static/uploads/models."""
    static_root = os.path.join(current_app.root_path, "static")
    found = []
    for sub in ("models", os.path.join("uploads", "models")):
        folder = os.path.join(static_root, sub)
        if not os.path.isdir(folder):
            continue
        for fname in sorted(os.listdir(folder)):
            if fname.lower().endswith((".glb", ".gltf")):
                found.append(f"{sub}/{fname}".replace("\\", "/"))
    return found


def _unique_slug(model_cls, raw_slug: str, fallback_name: str, current_id: int | None) -> str:
    base = slugify(raw_slug or fallback_name)
    candidate = base
    suffix = 2
    while model_cls.query.filter(
        model_cls.slug == candidate,
        model_cls.id != (current_id or -1),
    ).first():
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def _handle_image_upload(
    field_name: str,
    folder_key: str = "HERITAGE_UPLOAD_FOLDER",
    prefix: str = "uploads/heritage",
) -> str:
    file_obj = request.files.get(field_name)
    if file_obj and file_obj.filename:
        return save_uploaded_file(
            file_obj,
            current_app.config[folder_key],
            prefix,
            current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
        )
    return ""


def _parse_int(raw_value: str | None, default: int, field_label: str, min_val: int | None = None, max_val: int | None = None) -> int:
    text = (raw_value or "").strip()
    if not text:
        return default
    try:
        num = int(text)
    except ValueError as exc:
        raise ValueError(f"{field_label} must be a whole number.") from exc
    if min_val is not None and num < min_val:
        raise ValueError(f"{field_label} must be at least {min_val}.")
    if max_val is not None and num > max_val:
        raise ValueError(f"{field_label} must be at most {max_val}.")
    return num


def _parse_optional_int(raw_value: str | None, field_label: str) -> int | None:
    text = (raw_value or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise ValueError(f"{field_label} selection is invalid.") from exc


def _parse_float(raw_value: str | None, field_label: str, min_val: float, max_val: float, required: bool = False) -> float | None:
    text = (raw_value or "").strip()
    if not text:
        if required:
            raise ValueError(f"{field_label} is required.")
        return None
    try:
        num = float(text)
    except ValueError as exc:
        raise ValueError(f"{field_label} must be a valid decimal number.") from exc
    if num < min_val or num > max_val:
        raise ValueError(f"{field_label} must be between {min_val} and {max_val}.")
    return num


def _validate_optional_url(raw_value: str | None, field_label: str) -> str:
    text = (raw_value or "").strip()
    if not text:
        return ""
    cleaned = sanitize_external_url(text)
    if not cleaned:
        raise ValueError(f"{field_label} must be a valid http:// or https:// URL.")
    return cleaned


def _commit_or_flash(error_message: str = "Could not save record due to a database constraint.") -> bool:
    try:
        db.session.commit()
        return True
    except SQLAlchemyError:
        db.session.rollback()
        flash(error_message, "error")
        return False


def _remove_saved_upload_rel(rel_path: str | None) -> None:
    """Safely delete a runtime upload under static/uploads/ without touching seed assets."""
    clean = (rel_path or "").strip().lstrip("/")
    if not clean.startswith("uploads/"):
        return
    folder_map = {
        "uploads/models/": ("MODEL_UPLOAD_FOLDER", "uploads/models/"),
        "uploads/photos/": ("PHOTO_UPLOAD_FOLDER", "uploads/photos/"),
        "uploads/heritage/": ("HERITAGE_UPLOAD_FOLDER", "uploads/heritage/"),
    }
    for prefix, (cfg_key, strip_prefix) in folder_map.items():
        if clean.startswith(prefix):
            root_abs = os.path.abspath(current_app.config[cfg_key])
            full = os.path.abspath(os.path.join(root_abs, clean[len(strip_prefix):]))
            if os.path.commonpath([root_abs, full]) == root_abs and os.path.isfile(full):
                try:
                    os.remove(full)
                except OSError:
                    pass
            return


def _is_upload_referenced(rel_path: str | None) -> bool:
    """Check whether any persisted DB row still references a runtime upload path."""
    clean = (rel_path or "").strip()
    if not clean or not clean.startswith("uploads/"):
        return True
    checks = [
        WeaponArtifact.query.filter((WeaponArtifact.local_model_path == clean) | (WeaponArtifact.primary_photo_path == clean)).first(),
        ArtifactPhoto.query.filter_by(image_path=clean).first(),
        Warrior.query.filter_by(portrait_path=clean).first(),
        Fort.query.filter_by(primary_photo_path=clean).first(),
        Battle.query.filter_by(image_path=clean).first(),
        HistoricalLocation.query.filter_by(photo_path=clean).first(),
        HeritageTopic.query.filter_by(image_path=clean).first(),
        HistoricalDocument.query.filter_by(image_path=clean).first(),
        HistoricalPeriod.query.filter_by(background_image_path=clean).first(),
        TimelineEvent.query.filter_by(image_path=clean).first(),
        MediaAsset.query.filter_by(file_path=clean).first(),
    ]
    return any(hit is not None for hit in checks)


def _cleanup_unreferenced_uploads(paths: list[str]) -> None:
    seen = set()
    for rel in paths:
        if not rel or rel in seen:
            continue
        seen.add(rel)
        if rel.startswith("uploads/") and not _is_upload_referenced(rel):
            _remove_saved_upload_rel(rel)


security_logger = logging.getLogger("maratha.security")
# Dummy scrypt hash generated at startup so failed lookups take comparable time to wrong passwords.
_DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32))


def _client_ip() -> str:
    return (request.remote_addr or "unknown").strip()


def register_admin_routes(bp):
    @bp.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("admin.dashboard"))

        if request.method == "POST":
            username = (request.form.get("username") or "").strip()[:80]
            password = request.form.get("password") or ""
            limiter = current_app.extensions["login_limiter"]
            max_attempts = int(current_app.config.get("LOGIN_MAX_ATTEMPTS", 8))
            window_s = int(current_app.config.get("LOGIN_LOCKOUT_SECONDS", 900))
            ip_addr = _client_ip()
            ip_key = f"login_ip:{ip_addr}"
            acct_key = f"login_acct:{ip_addr}:{username.lower()}"

            blocked_ip, retry_ip = limiter.is_blocked(ip_key, max_attempts * 2, window_s)
            blocked_acct, retry_acct = limiter.is_blocked(acct_key, max_attempts, window_s)
            if blocked_ip or blocked_acct:
                retry_after = max(retry_ip, retry_acct)
                security_logger.warning(
                    "LOGIN_LOCKED user=%r ip=%s retry_after=%ss", username, ip_addr, retry_after
                )
                flash(
                    t("flash.login_locked", mins=max(1, retry_after // 60)),
                    "error",
                )
                return render_template("admin/login.html"), 429, {"Retry-After": str(retry_after)}

            user = AdminUser.query.filter_by(username=username).first()
            if user:
                password_ok = user.check_password(password)
            else:
                check_password_hash(_DUMMY_PASSWORD_HASH, password)
                password_ok = False

            if user and password_ok:
                limiter.clear(acct_key)
                saved_lang = session.get("lang")
                session.clear()
                if saved_lang:
                    session["lang"] = saved_lang
                session.permanent = True
                login_user(user)
                security_logger.info("LOGIN_SUCCESS user=%r ip=%s", user.username, ip_addr)
                flash(t("flash.login_welcome", name=user.display_name), "success")
                next_url = request.args.get("next")
                if is_safe_redirect_target(next_url):
                    return redirect(next_url)
                return redirect(url_for("admin.dashboard"))

            limiter.record(ip_key, window_s)
            limiter.record(acct_key, window_s)
            security_logger.warning("LOGIN_FAILURE user=%r ip=%s", username, ip_addr)
            flash(t("flash.login_invalid"), "error")

        return render_template("admin/login.html")

    @bp.route("/logout", methods=["POST"])
    @login_required
    def logout():
        username = current_user.username
        ip_addr = _client_ip()
        logout_user()
        saved_lang = session.get("lang")
        session.clear()
        if saved_lang:
            session["lang"] = saved_lang
        security_logger.info("LOGOUT user=%r ip=%s", username, ip_addr)
        flash(t("flash.logout"), "info")
        return redirect(url_for("public.models_exhibition"))

    @bp.route("/security", methods=["GET", "POST"])
    @login_required
    def security_settings():
        if request.method == "POST":
            current_pw = request.form.get("current_password") or ""
            new_pw = request.form.get("new_password") or ""
            confirm_pw = request.form.get("confirm_password") or ""

            if not current_user.check_password(current_pw):
                security_logger.warning(
                    "PASSWORD_CHANGE_FAILED user=%r ip=%s reason=wrong_current",
                    current_user.username,
                    _client_ip(),
                )
                flash(t("flash.pw_wrong"), "error")
            elif len(new_pw) < 12:
                flash(t("flash.pw_short"), "error")
            elif new_pw != confirm_pw:
                flash(t("flash.pw_mismatch"), "error")
            elif current_user.check_password(new_pw):
                flash(t("flash.pw_same"), "error")
            else:
                current_user.set_password(new_pw)
                if _commit_or_flash("Could not update password. Please try again."):
                    user_obj = current_user._get_current_object()
                    saved_lang = session.get("lang")
                    session.clear()
                    if saved_lang:
                        session["lang"] = saved_lang
                    session.permanent = True
                    login_user(user_obj)
                    security_logger.info(
                        "PASSWORD_CHANGED user=%r ip=%s", user_obj.username, _client_ip()
                    )
                    flash(t("flash.pw_updated"), "success")
                    return redirect(url_for("admin.security_settings"))

        return render_template("admin/security.html")

    # ---------------- Weapons Dashboard & CRUD ----------------

    @bp.route("/")
    @login_required
    def dashboard():
        artifacts = WeaponArtifact.query.order_by(
            WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()
        ).all()
        stats = {
            "total": len(artifacts),
            "published": sum(1 for a in artifacts if a.is_published),
            "sketchfab": sum(1 for a in artifacts if a.active_render_method == "sketchfab"),
            "local_glb": sum(1 for a in artifacts if a.active_render_method in {"local_glb", "ai_glb"}),
            "ai_generated": sum(1 for a in artifacts if a.has_publishable_ai_model),
            "photos": ArtifactPhoto.query.count(),
            "warriors": Warrior.query.count(),
            "forts": Fort.query.count(),
            "battles": Battle.query.count(),
            "timeline": TimelineEvent.query.count(),
            "locations": HistoricalLocation.query.count(),
            "media": MediaAsset.query.count(),
        }
        return render_template("admin/dashboard.html", artifacts=artifacts, stats=stats)

    @bp.route("/artifacts/new", methods=["GET", "POST"])
    @login_required
    def create_artifact():
        if request.method == "POST":
            artifact = WeaponArtifact()
            ok = _populate_and_save_artifact(artifact, is_new=True)
            if ok:
                if request.form.get("start_ai_generation") == "on":
                    try:
                        _trigger_ai_generation_for_artifact(artifact)
                        flash(
                            f"Exhibit '{artifact.name}' saved and AI 3D reconstruction queued.",
                            "success",
                        )
                    except AI3DError as exc:
                        flash(
                            f"Exhibit '{artifact.name}' saved, but AI 3D generation could not start: {exc}",
                            "info",
                        )
                    return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id))
                flash(t("flash.created_exhibit", name=artifact.name), "success")
                return redirect(url_for("admin.dashboard"))

        return render_template(
            "admin/artifact_form.html",
            artifact=None,
            origin_choices=ORIGIN_CHOICES,
            category_choices=CATEGORY_CHOICES,
            existing_models=_list_existing_local_models(),
            ai_providers=get_provider_statuses(current_app.config),
            default_ai_provider=current_app.config.get("AI_3D_PROVIDER", "tripo"),
            angle_choices=ALLOWED_ANGLE_LABELS,
            ai_status=None,
        )

    @bp.route("/artifacts/<int:artifact_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_artifact(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        if request.method == "POST":
            ok = _populate_and_save_artifact(artifact, is_new=False)
            if ok:
                flash(t("flash.updated_exhibit", name=artifact.name), "success")
                return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id))

        preview_url = url_for("admin.ai3d_preview_file", artifact_id=artifact.id)
        all_artifacts = WeaponArtifact.query.order_by(
            WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()
        ).all()
        return render_template(
            "admin/artifact_form.html",
            artifact=artifact,
            all_artifacts=all_artifacts,
            origin_choices=ORIGIN_CHOICES,
            category_choices=CATEGORY_CHOICES,
            existing_models=_list_existing_local_models(),
            ai_providers=get_provider_statuses(current_app.config),
            default_ai_provider=current_app.config.get("AI_3D_PROVIDER", "tripo"),
            angle_choices=ALLOWED_ANGLE_LABELS,
            ai_status=serialize_generation_status(artifact, preview_url=preview_url),
        )

    @bp.route("/artifacts/<int:artifact_id>/delete", methods=["POST"])
    @login_required
    def delete_artifact(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        name = artifact.name
        owned_gen_path = _resolve_model_disk_path(artifact.generated_model_path, current_app.config)
        candidate_uploads = [artifact.local_model_path, artifact.primary_photo_path] + [
            p.image_path for p in artifact.photos
        ]
        # Clear any lingering job output paths belonging exclusively to this artifact
        job_model_paths = [
            _resolve_model_disk_path(j.output_model_path, current_app.config)
            for j in artifact.generation_jobs
            if j.output_model_path
        ]
        db.session.delete(artifact)
        if _commit_or_flash("Could not delete weapon exhibit."):
            for gen_disk in {p for p in [owned_gen_path, *job_model_paths] if p}:
                if os.path.isfile(gen_disk):
                    try:
                        os.remove(gen_disk)
                    except OSError:
                        pass
            _cleanup_unreferenced_uploads(candidate_uploads)
            flash(t("flash.deleted_exhibit", name=name), "info")
        return redirect(url_for("admin.dashboard"))

    @bp.route("/artifacts/<int:artifact_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_artifact_publish(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        artifact.is_published = not artifact.is_published
        if _commit_or_flash():
            flash(f"'{artifact.name}' is now {'Published' if artifact.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.dashboard"))

    @bp.route("/artifacts/<int:artifact_id>/render-method", methods=["POST"])
    @login_required
    def switch_render_method(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        method = (request.form.get("render_method") or "").strip()
        if method not in {"sketchfab", "local_glb", "ai_glb"}:
            flash("Invalid 3D rendering method.", "error")
            return redirect(url_for("admin.dashboard"))

        if method == "sketchfab" and not artifact.sketchfab_embed_url:
            flash(f"Cannot switch '{artifact.name}' to Sketchfab without a Sketchfab embed URL.", "error")
            return redirect(url_for("admin.dashboard"))
        if method == "local_glb" and not artifact.local_model_path:
            flash(f"Cannot switch '{artifact.name}' to Local GLB without a GLB/GLTF model file.", "error")
            return redirect(url_for("admin.dashboard"))
        if method == "ai_glb" and not artifact.has_publishable_ai_model:
            flash(f"Cannot switch '{artifact.name}' to AI-Generated 3D until the model is approved and published.", "error")
            return redirect(url_for("admin.dashboard"))

        artifact.render_method = method
        if _commit_or_flash():
            flash(f"Updated '{artifact.name}' preferred 3D renderer to {method}.", "success")
        return redirect(url_for("admin.dashboard"))

    # ---------------- AI Image-to-3D Reconstruction Endpoints ----------------

    def _trigger_ai_generation_for_artifact(artifact: WeaponArtifact):
        limiter = current_app.extensions["ai3d_limiter"]
        limit = int(current_app.config.get("AI_3D_RATE_LIMIT_PER_10MIN", 10))
        allowed, retry_after = limiter.check(f"ai3d:{current_user.id}", limit=limit, window_seconds=600)
        if not allowed:
            raise AI3DError(
                f"AI 3D generation rate limit reached. Wait {max(1, retry_after)} seconds and retry."
            )
        provider_name = (request.form.get("ai_provider") or current_app.config.get("AI_3D_PROVIDER", "tripo")).strip().lower()
        input_mode = (request.form.get("ai_input_mode") or "single").strip().lower()
        geometry_quality = (request.form.get("ai_geometry_quality") or "standard").strip().lower()
        enable_pbr = request.form.get("ai_enable_pbr", "on") == "on"
        return start_generation_job(
            app=current_app._get_current_object(),
            artifact=artifact,
            provider_name=provider_name,
            input_mode=input_mode,
            geometry_quality=geometry_quality,
            enable_pbr=enable_pbr,
            user_id=current_user.id,
        )

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/generate", methods=["POST"])
    @login_required
    def ai3d_generate(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        wants_json = "application/json" in (request.headers.get("Accept") or "")
        try:
            job = _trigger_ai_generation_for_artifact(artifact)
        except AI3DError as exc:
            if wants_json:
                status_code = 409 if "already" in str(exc).lower() else 429 if "rate limit" in str(exc).lower() else 400
                return jsonify({"ok": False, "error": str(exc)}), status_code
            flash(str(exc), "error")
            return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id))

        if wants_json:
            preview_url = url_for("admin.ai3d_preview_file", artifact_id=artifact.id)
            return jsonify({
                "ok": True,
                "job_id": job.id,
                "status": serialize_generation_status(artifact, preview_url=preview_url),
            }), 202

        flash(
            f"AI 3D generation job #{job.id} started ({job.provider.upper()}, {job.input_mode}). "
            "You may stay on this page to watch live progress.",
            "success",
        )
        if request.form.get("return_to") == "bulk":
            return redirect(url_for("admin.ai3d_dashboard"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/status", methods=["GET"])
    @login_required
    def ai3d_status(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        preview_url = url_for("admin.ai3d_preview_file", artifact_id=artifact.id)
        resp = jsonify(serialize_generation_status(artifact, preview_url=preview_url))
        resp.headers["Cache-Control"] = "no-store, private"
        return resp

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/preview-file", methods=["GET"])
    @login_required
    def ai3d_preview_file(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        disk_path = _resolve_model_disk_path(artifact.generated_model_path, current_app.config)
        if not disk_path or not os.path.isfile(disk_path):
            abort(404)
        ext = (artifact.generated_model_format or os.path.splitext(disk_path)[1].lstrip(".")).lower()
        mimetype = "model/gltf+json" if ext == "gltf" else "model/gltf-binary"
        resp = send_file(disk_path, mimetype=mimetype, conditional=False)
        resp.headers["Cache-Control"] = "no-store, private"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/approve", methods=["POST"])
    @login_required
    def ai3d_approve(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        try:
            approve_generated_model(artifact, current_app.config)
            flash("AI-generated 3D model approved. Click 'Publish Model' to make it live for visitors.", "success")
        except AI3DError as exc:
            flash(str(exc), "error")
        if request.form.get("return_to") == "bulk":
            return redirect(url_for("admin.ai3d_dashboard"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/reject", methods=["POST"])
    @login_required
    def ai3d_reject(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        reason = (request.form.get("reject_reason") or "").strip()
        try:
            reject_generated_model(artifact, current_app.config, reason=reason)
            flash("3D model rejected and held back from visitors. Regenerate or upload a corrected GLB.", "info")
        except AI3DError as exc:
            flash(str(exc), "error")
        if request.form.get("return_to") == "bulk":
            return redirect(url_for("admin.ai3d_dashboard"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/upload-glb", methods=["POST"])
    @login_required
    def ai3d_upload_glb(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        model_file = request.files.get("corrected_glb_file")
        try:
            job = stage_manual_glb_model(
                artifact,
                model_file,
                current_app.config,
                user_id=current_user.id,
            )
            flash(
                f"Corrected {job.output_format.upper()} uploaded to staging ({job.vertex_count} verts, "
                f"{job.face_count} faces). Preview and approve before publishing.",
                "success",
            )
        except AI3DError as exc:
            flash(str(exc), "error")
        if request.form.get("return_to") == "bulk":
            return redirect(url_for("admin.ai3d_dashboard"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/publish", methods=["POST"])
    @login_required
    def ai3d_publish(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        try:
            publish_generated_model(artifact, current_app.config)
            flash(f"AI-generated 3D model published as the active viewer for '{artifact.name}'.", "success")
        except AI3DError as exc:
            flash(str(exc), "error")
        if request.form.get("return_to") == "bulk":
            return redirect(url_for("admin.ai3d_dashboard"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/draft", methods=["POST"])
    @login_required
    def ai3d_save_draft(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        wants_json = "application/json" in (request.headers.get("Accept") or "")
        try:
            save_generated_as_draft(artifact, current_app.config)
        except AI3DError as exc:
            if wants_json:
                return jsonify({"ok": False, "error": str(exc)}), 400
            flash(str(exc), "error")
            return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

        if wants_json:
            return jsonify({
                "ok": True,
                "status": serialize_generation_status(
                    artifact,
                    preview_url=url_for("admin.ai3d_preview_file", artifact_id=artifact.id),
                ),
            })
        flash(f"3D model for '{artifact.name}' saved as an unpublished draft.", "info")
        if request.form.get("return_to") == "generator":
            return redirect(url_for("admin.ai_generator_page"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/approve-publish", methods=["POST"])
    @login_required
    def ai3d_approve_and_publish(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        wants_json = "application/json" in (request.headers.get("Accept") or "")
        try:
            approve_and_publish_model(artifact, current_app.config)
        except AI3DError as exc:
            if wants_json:
                return jsonify({"ok": False, "error": str(exc)}), 400
            flash(str(exc), "error")
            if request.form.get("return_to") == "generator":
                return redirect(url_for("admin.ai_generator_page"))
            return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

        public_url = url_for("public.artifact_detail", slug=artifact.slug)
        if wants_json:
            return jsonify({
                "ok": True,
                "artifact_id": artifact.id,
                "slug": artifact.slug,
                "public_url": public_url,
                "status": serialize_generation_status(
                    artifact,
                    preview_url=url_for("admin.ai3d_preview_file", artifact_id=artifact.id),
                ),
            })
        flash(
            f"3D model approved and published directly to the public 3D viewer for '{artifact.name}'.",
            "success",
        )
        if request.form.get("return_to") == "generator":
            return redirect(url_for("admin.ai_generator_page"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    @bp.route("/artifacts/<int:artifact_id>/ai-3d/delete", methods=["POST"])
    @login_required
    def ai3d_delete(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        wants_json = "application/json" in (request.headers.get("Accept") or "")
        try:
            delete_generated_model(artifact, current_app.config)
        except AI3DError as exc:
            if wants_json:
                return jsonify({"ok": False, "error": str(exc)}), 500
            flash(str(exc), "error")
            return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")
        if wants_json:
            return jsonify({"ok": True, "artifact_id": artifact.id})
        flash("AI-generated 3D model deleted. Original artifact photographs were preserved.", "info")
        next_view = request.form.get("return_to") or ""
        if next_view == "bulk":
            return redirect(url_for("admin.ai3d_dashboard"))
        if next_view == "generator":
            return redirect(url_for("admin.ai_generator_page"))
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio")

    # ---------------- Dedicated AI 3D Model Generator Studio ----------------

    @bp.route("/ai-generator", methods=["GET"])
    @login_required
    def ai_generator_page():
        all_artifacts = WeaponArtifact.query.order_by(
            WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()
        ).all()
        buckets = get_model_management_buckets(current_app.config)
        default_provider = current_app.config.get("AI_3D_PROVIDER", "meshy")
        if default_provider not in {"meshy", "tripo"}:
            default_provider = "tripo"
        return render_template(
            "admin/ai_generator.html",
            all_artifacts=all_artifacts,
            category_choices=CATEGORY_CHOICES,
            origin_choices=ORIGIN_CHOICES,
            angle_choices=ALLOWED_ANGLE_LABELS,
            ai_providers=get_provider_statuses(current_app.config),
            default_provider=default_provider,
            buckets=buckets,
            max_image_mb=max(1, int(current_app.config.get("AI_3D_MAX_IMAGE_BYTES", 20 * 1024 * 1024)) // (1024 * 1024)),
        )

    @bp.route("/ai-generator/models", methods=["GET"])
    @login_required
    def ai_generator_models_api():
        buckets = get_model_management_buckets(current_app.config)
        counts = {k: len(v) for k, v in buckets.items()}
        resp = jsonify({"ok": True, "counts": counts, "buckets": buckets})
        resp.headers["Cache-Control"] = "no-store, private"
        return resp

    @bp.route("/ai-generator/validate-images", methods=["POST"])
    @login_required
    def ai_generator_validate_images():
        from PIL import Image, UnidentifiedImageError
        from security import validate_uploaded_image

        files = request.files.getlist("images")
        if not files:
            return jsonify({"ok": False, "error": "Select at least one JPG, JPEG, PNG, or WebP photograph.", "results": []}), 400

        mode = (request.form.get("mode") or "single").strip().lower()
        max_allowed = 6 if mode == "multiview" else 1
        max_bytes = int(current_app.config.get("AI_3D_MAX_IMAGE_BYTES", 20 * 1024 * 1024))
        allowed_exts = current_app.config["ALLOWED_IMAGE_EXTENSIONS"]

        results = []
        all_valid = True
        for idx, f_obj in enumerate(files[:6]):
            fname = (f_obj.filename or "").strip()
            ext = fname.rsplit(".", 1)[1].lower() if "." in fname else ""
            if not fname or ext not in allowed_exts:
                results.append({"index": idx, "filename": fname, "valid": False, "error": "Unsupported format. Use JPG, JPEG, PNG, or WebP."})
                all_valid = False
                continue

            f_obj.stream.seek(0, os.SEEK_END)
            size_bytes = f_obj.stream.tell()
            f_obj.stream.seek(0)
            if size_bytes == 0:
                results.append({"index": idx, "filename": fname, "valid": False, "error": "File is empty (0 bytes)."})
                all_valid = False
                continue
            if size_bytes > max_bytes:
                results.append({"index": idx, "filename": fname, "valid": False, "error": f"File exceeds {max_bytes // (1024 * 1024)} MB limit."})
                all_valid = False
                continue

            try:
                validate_uploaded_image(f_obj, ext)
                f_obj.stream.seek(0)
                with Image.open(f_obj.stream) as im:
                    w, h = im.size
                f_obj.stream.seek(0)
            except (ValueError, UnidentifiedImageError, OSError) as exc:
                results.append({"index": idx, "filename": fname, "valid": False, "error": str(exc)})
                all_valid = False
                continue

            warning = f"Low resolution ({w}x{h}px) — higher resolution recommended." if min(w, h) < 300 else ""
            results.append({
                "index": idx,
                "filename": fname,
                "valid": True,
                "width": w,
                "height": h,
                "size_bytes": size_bytes,
                "warning": warning,
            })

        if len(files) > max_allowed:
            all_valid = False
        return jsonify({
            "ok": all_valid,
            "mode": mode,
            "count": len(results),
            "provider_limit_note": (
                "All 4–6 reference views are archived on the weapon record. Meshy AI v2 and Tripo AI v3 accept up to 4 views per API call (front, left, back, right prioritized)."
                if mode == "multiview" and len(files) > 4
                else ""
            ),
            "results": results,
        }), (200 if all_valid else 400)

    @bp.route("/ai-generator/upload", methods=["POST"])
    @login_required
    def ai_generator_upload():
        mode = "multiview" if (request.form.get("mode") or "single").strip().lower() == "multiview" else "single"
        target_id_raw = (request.form.get("artifact_id") or "").strip()
        files = [f for f in request.files.getlist("images") if f and f.filename]
        angles = request.form.getlist("angles")

        if not files:
            return jsonify({"ok": False, "error": "Upload at least one valid weapon photograph."}), 400
        if mode == "single" and len(files) > 1:
            files = files[:1]
        if mode == "multiview":
            if len(files) < 2:
                return jsonify({"ok": False, "error": "Multi-Image mode requires at least 2 angles (4–6 recommended)."}), 400
            if len(files) > 6:
                return jsonify({"ok": False, "error": "Multi-Image mode supports up to 6 photographs per submission."}), 400

        artifact = None
        if target_id_raw:
            try:
                tid = int(target_id_raw)
            except ValueError:
                return jsonify({"ok": False, "error": "Invalid weapon selection."}), 400
            artifact = db.session.get(WeaponArtifact, tid)
            if not artifact:
                return jsonify({"ok": False, "error": "Selected weapon record not found."}), 404
        else:
            name = (request.form.get("name") or "").strip()
            short_desc = (request.form.get("short_description") or "").strip()
            if not name:
                return jsonify({"ok": False, "error": "Weapon name is required when creating a new exhibit."}), 400
            if not short_desc:
                short_desc = f"Historical {name} prepared for interactive 3D museum exhibition."
            category = (request.form.get("category") or CATEGORY_CHOICES[0]).strip()
            if category not in CATEGORY_CHOICES:
                category = CATEGORY_CHOICES[0]
            origin = (request.form.get("origin_classification") or ORIGIN_CHOICES[0]).strip()
            if origin not in ORIGIN_CHOICES:
                origin = ORIGIN_CHOICES[0]
            artifact = WeaponArtifact(
                name=name,
                slug=_unique_slug(WeaponArtifact, "", name, None),
                category=category,
                origin_classification=origin,
                short_description=short_desc[:300],
                historical_description=short_desc,
                render_method="sketchfab",
                is_published=True,
                is_featured=False,
            )
            db.session.add(artifact)
            db.session.flush()

        saved_paths = []
        allowed_img_exts = current_app.config["ALLOWED_IMAGE_EXTENSIONS"]
        max_img_bytes = int(current_app.config.get("AI_3D_MAX_IMAGE_BYTES", 20 * 1024 * 1024))
        for idx, f_obj in enumerate(files):
            f_obj.stream.seek(0, os.SEEK_END)
            fsize = f_obj.stream.tell()
            f_obj.stream.seek(0)
            if fsize == 0 or fsize > max_img_bytes:
                db.session.rollback()
                return jsonify({"ok": False, "error": f"Image '{f_obj.filename}' must be between 1 byte and {max_img_bytes // (1024 * 1024)} MB."}), 400
            try:
                rel_path = save_uploaded_file(
                    f_obj,
                    current_app.config["PHOTO_UPLOAD_FOLDER"],
                    "uploads/photos",
                    allowed_img_exts,
                )
            except ValueError as exc:
                db.session.rollback()
                return jsonify({"ok": False, "error": str(exc)}), 400

            angle = (angles[idx] if idx < len(angles) else ("front" if idx == 0 else "other")).strip().lower()
            if angle not in ALLOWED_ANGLE_LABELS:
                angle = "front" if idx == 0 else "other"

            if idx == 0 and (angle == "front" or not artifact.primary_photo_path):
                artifact.primary_photo_path = rel_path
                if not artifact.primary_photo_attribution:
                    artifact.primary_photo_attribution = "Museum Curatorial Upload"
            elif target_id_raw:
                # Avoid overwriting an already-archived primary front photo unless idx==0 is front
                pass

            db.session.add(
                ArtifactPhoto(
                    artifact_id=artifact.id,
                    image_path=rel_path,
                    angle_label=angle,
                    caption=f"{angle.capitalize()} view of {artifact.name}",
                    attribution=artifact.primary_photo_attribution or "Museum Curatorial Upload",
                    display_order=len(artifact.photos) + idx + 1,
                )
            )
            saved_paths.append({"path": rel_path, "angle": angle})

        # Update optional metadata if supplied for an existing artifact
        if target_id_raw:
            new_cat = (request.form.get("category") or "").strip()
            new_desc = (request.form.get("short_description") or "").strip()
            if new_cat in CATEGORY_CHOICES:
                artifact.category = new_cat
            if new_desc:
                artifact.historical_description = artifact.historical_description or new_desc

        if not _commit_or_flash("Could not save uploaded weapon photographs."):
            for item in saved_paths:
                _remove_saved_upload_rel(item.get("path"))
            return jsonify({"ok": False, "error": "Database error while saving uploaded images."}), 500

        return jsonify({
            "ok": True,
            "artifact_id": artifact.id,
            "name": artifact.name,
            "slug": artifact.slug,
            "mode": mode,
            "uploaded_images": saved_paths,
            "provider_limit_note": (
                "All uploaded reference views are archived. Official Meshy v2 / Tripo v3 APIs accept up to 4 primary angles per call (front, left, back, right prioritized)."
                if mode == "multiview" and len(saved_paths) > 4
                else ""
            ),
            "edit_url": url_for("admin.edit_artifact", artifact_id=artifact.id) + "#ai-3d-studio",
            "status_url": url_for("admin.ai3d_status", artifact_id=artifact.id),
            "generate_url": url_for("admin.ai3d_generate", artifact_id=artifact.id),
            "draft_url": url_for("admin.ai3d_save_draft", artifact_id=artifact.id),
            "approve_publish_url": url_for("admin.ai3d_approve_and_publish", artifact_id=artifact.id),
            "preview_file_url": url_for("admin.ai3d_preview_file", artifact_id=artifact.id),
            "public_url": url_for("public.artifact_detail", slug=artifact.slug),
        }), 201

    # ---------------- Bulk AI 3D Model Conversion Dashboard ----------------

    @bp.route("/ai-3d", methods=["GET"])
    @login_required
    def ai3d_dashboard():
        default_provider = current_app.config.get("AI_3D_PROVIDER", "tripo")
        snapshot = get_bulk_dashboard_snapshot(
            current_app._get_current_object(),
            provider_name=default_provider,
            geometry_quality="standard",
            enable_pbr=True,
        )
        return render_template(
            "admin/ai3d_conversion.html",
            snapshot=snapshot,
            ai_providers=get_provider_statuses(current_app.config),
            default_provider=default_provider,
            queue_concurrency=current_app.config.get("AI_3D_QUEUE_CONCURRENCY", 2),
            min_submit_interval=current_app.config.get("AI_3D_MIN_SUBMIT_INTERVAL_SECONDS", 1.5),
            estimate_tripo_std=estimate_conversion_cost("tripo", snapshot["counts"]["eligible_total"], "standard", True),
            estimate_tripo_det=estimate_conversion_cost("tripo", snapshot["counts"]["eligible_total"], "detailed", True),
            estimate_meshy_std=estimate_conversion_cost("meshy", snapshot["counts"]["eligible_total"], "standard", True),
            estimate_meshy_det=estimate_conversion_cost("meshy", snapshot["counts"]["eligible_total"], "detailed", True),
        )

    @bp.route("/ai-3d/status", methods=["GET"])
    @login_required
    def ai3d_bulk_status():
        provider_name = (request.args.get("provider") or current_app.config.get("AI_3D_PROVIDER", "tripo")).strip().lower()
        quality = (request.args.get("quality") or "standard").strip().lower()
        enable_pbr = request.args.get("pbr", "1") != "0"
        snapshot = get_bulk_dashboard_snapshot(
            current_app._get_current_object(),
            provider_name=provider_name,
            geometry_quality=quality,
            enable_pbr=enable_pbr,
        )
        resp = jsonify(snapshot)
        resp.headers["Cache-Control"] = "no-store, private"
        return resp

    @bp.route("/ai-3d/start-batch", methods=["POST"])
    @login_required
    def ai3d_start_batch():
        wants_json = "application/json" in (request.headers.get("Accept") or "")
        scope = (request.form.get("scope") or "selected").strip().lower()
        provider_name = (request.form.get("ai_provider") or current_app.config.get("AI_3D_PROVIDER", "tripo")).strip().lower()
        input_mode = (request.form.get("ai_input_mode") or "single").strip().lower()
        geometry_quality = (request.form.get("ai_geometry_quality") or "standard").strip().lower()
        enable_pbr = request.form.get("ai_enable_pbr", "on") == "on"
        allow_regenerate = request.form.get("allow_regenerate") == "on"
        confirmed = request.form.get("confirm_cost") == "yes"

        if not confirmed:
            msg = "Please review the estimated API usage/cost and confirm before starting a bulk AI conversion batch."
            if wants_json:
                return jsonify({"ok": False, "error": msg}), 400
            flash(msg, "error")
            return redirect(url_for("admin.ai3d_dashboard"))

        artifact_ids: list[int] | None = None
        retry_failed_only = False
        if scope == "selected":
            artifact_ids = [int(x) for x in request.form.getlist("artifact_ids") if x.isdigit()]
            if not artifact_ids:
                msg = "Select at least one artifact checkbox to convert."
                if wants_json:
                    return jsonify({"ok": False, "error": msg}), 400
                flash(msg, "error")
                return redirect(url_for("admin.ai3d_dashboard"))
        elif scope == "retry_failed":
            retry_failed_only = True
        elif scope != "all":
            msg = "Invalid conversion scope requested."
            if wants_json:
                return jsonify({"ok": False, "error": msg}), 400
            flash(msg, "error")
            return redirect(url_for("admin.ai3d_dashboard"))

        try:
            batch, queued_ids, skipped = enqueue_bulk_conversion(
                app=current_app._get_current_object(),
                artifact_ids=artifact_ids,
                provider_name=provider_name,
                input_mode=input_mode,
                geometry_quality=geometry_quality,
                enable_pbr=enable_pbr,
                user_id=current_user.id,
                allow_regenerate=allow_regenerate,
                retry_failed_only=retry_failed_only,
            )
        except AI3DError as exc:
            if wants_json:
                return jsonify({"ok": False, "error": str(exc)}), 400
            flash(str(exc), "error")
            return redirect(url_for("admin.ai3d_dashboard"))

        if wants_json:
            return jsonify({
                "ok": True,
                "batch_id": batch.id,
                "queued_count": len(queued_ids),
                "skipped_count": len(skipped),
                "estimated_credits": batch.estimated_credits,
            }), 202

        flash(
            f"Bulk conversion batch #{batch.id} started: {len(queued_ids)} queued "
            f"({len(skipped)} skipped). Processing safely at concurrency {batch.concurrency_limit}.",
            "success",
        )
        return redirect(url_for("admin.ai3d_dashboard"))

    @bp.route("/ai-3d/batches/<int:batch_id>/cancel", methods=["POST"])
    @login_required
    def ai3d_cancel_batch(batch_id):
        try:
            cancelled = cancel_bulk_batch(batch_id)
            flash(f"Batch #{batch_id} cancelled ({cancelled} pending jobs removed; completed and in-flight jobs preserved).", "info")
        except AI3DError as exc:
            flash(str(exc), "error")
        return redirect(url_for("admin.ai3d_dashboard"))

    @bp.route("/ai-3d/artifacts/<int:artifact_id>/upload-photo", methods=["POST"])
    @login_required
    def ai3d_upload_photo(artifact_id):
        artifact = db.get_or_404(WeaponArtifact, artifact_id)
        file_obj = request.files.get("photo_file")
        if not file_obj or not file_obj.filename:
            flash("Choose a PNG, JPEG, or WebP photograph to upload.", "error")
            return redirect(url_for("admin.ai3d_dashboard"))

        try:
            saved_path = save_uploaded_file(
                file_obj,
                current_app.config["PHOTO_UPLOAD_FOLDER"],
                "uploads/photos",
                current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
            )
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("admin.ai3d_dashboard"))

        artifact.primary_photo_path = saved_path
        attribution = (request.form.get("attribution") or "").strip() or artifact.primary_photo_attribution or "Museum Curatorial Upload"
        artifact.primary_photo_attribution = attribution
        db.session.add(
            ArtifactPhoto(
                artifact_id=artifact.id,
                image_path=saved_path,
                angle_label="front",
                caption=f"Primary archival photo of {artifact.name}",
                attribution=attribution,
                display_order=1,
            )
        )
        if _commit_or_flash("Could not save uploaded photograph."):
            flash(f"Photograph uploaded for '{artifact.name}'. It is now ready for AI 3D conversion.", "success")
        else:
            _remove_saved_upload_rel(saved_path)
        return redirect(url_for("admin.ai3d_dashboard"))

    @bp.route("/photos/<int:photo_id>/replace", methods=["POST"])
    @login_required
    def replace_photo(photo_id):
        photo = db.get_or_404(ArtifactPhoto, photo_id)
        artifact_id = photo.artifact_id
        old_path = photo.image_path
        file_obj = request.files.get("replacement_photo")
        if not file_obj or not file_obj.filename:
            flash("Choose a PNG, JPEG, or WebP photograph to replace this view.", "error")
            return redirect(url_for("admin.edit_artifact", artifact_id=artifact_id))
        try:
            saved_path = save_uploaded_file(
                file_obj,
                current_app.config["PHOTO_UPLOAD_FOLDER"],
                "uploads/photos",
                current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
            )
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("admin.edit_artifact", artifact_id=artifact_id))

        photo.image_path = saved_path
        angle_label = (request.form.get("angle_label") or photo.angle_label or "other").strip().lower()
        if angle_label in ALLOWED_ANGLE_LABELS:
            photo.angle_label = angle_label
        new_caption = (request.form.get("caption") or "").strip()
        if new_caption:
            photo.caption = new_caption
        if _commit_or_flash("Could not replace reference photograph."):
            _cleanup_unreferenced_uploads([old_path])
            flash("Reference photograph replaced cleanly.", "success")
        else:
            _remove_saved_upload_rel(saved_path)
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact_id))

    @bp.route("/photos/<int:photo_id>/delete", methods=["POST"])
    @login_required
    def delete_photo(photo_id):
        photo = db.get_or_404(ArtifactPhoto, photo_id)
        artifact_id = photo.artifact_id
        old_path = photo.image_path
        db.session.delete(photo)
        if _commit_or_flash():
            _cleanup_unreferenced_uploads([old_path])
            flash("Gallery photograph removed.", "info")
        return redirect(url_for("admin.edit_artifact", artifact_id=artifact_id))

    # ---------------- Warriors Management (with Related Entities) ----------------

    @bp.route("/warriors")
    @login_required
    def list_warriors():
        items = Warrior.query.order_by(Warrior.display_order.asc(), Warrior.id.asc()).all()
        return render_template("admin/section_list.html", section="warriors", title="Warriors & Rulers", items=items)

    @bp.route("/warriors/new", methods=["GET", "POST"])
    @login_required
    def create_warrior():
        return _warrior_form(None)

    @bp.route("/warriors/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_warrior(item_id):
        return _warrior_form(db.get_or_404(Warrior, item_id))

    @bp.route("/warriors/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_warrior_publish(item_id):
        w = db.get_or_404(Warrior, item_id)
        w.is_published = not w.is_published
        if _commit_or_flash():
            flash(f"'{w.name}' is now {'Published' if w.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_warriors"))

    @bp.route("/warriors/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_warrior(item_id):
        w = db.get_or_404(Warrior, item_id)
        name = w.name
        old_portrait = w.portrait_path
        # Clear non-cascading nullable FK references before deleting under SQLite foreign_keys=ON.
        TimelineEvent.query.filter_by(warrior_id=w.id).update({"warrior_id": None})
        db.session.delete(w)
        if _commit_or_flash("Could not delete personality record."):
            _cleanup_unreferenced_uploads([old_portrait])
            flash(f"Deleted personality '{name}'.", "info")
        return redirect(url_for("admin.list_warriors"))

    # ---------------- Forts Management ----------------

    @bp.route("/forts")
    @login_required
    def list_forts():
        items = Fort.query.order_by(Fort.display_order.asc(), Fort.id.asc()).all()
        return render_template("admin/section_list.html", section="forts", title="Forts of the Empire", items=items)

    @bp.route("/forts/new", methods=["GET", "POST"])
    @login_required
    def create_fort():
        return _fort_form(None)

    @bp.route("/forts/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_fort(item_id):
        return _fort_form(db.get_or_404(Fort, item_id))

    @bp.route("/forts/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_fort_publish(item_id):
        f = db.get_or_404(Fort, item_id)
        f.is_published = not f.is_published
        if _commit_or_flash():
            flash(f"'{f.name}' is now {'Published' if f.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_forts"))

    @bp.route("/forts/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_fort(item_id):
        f = db.get_or_404(Fort, item_id)
        name = f.name
        old_photo = f.primary_photo_path
        # Clear non-cascading nullable FK references before deleting under SQLite foreign_keys=ON.
        Battle.query.filter_by(fort_id=f.id).update({"fort_id": None})
        TimelineEvent.query.filter_by(fort_id=f.id).update({"fort_id": None})
        HistoricalLocation.query.filter_by(fort_id=f.id).update({"fort_id": None})
        db.session.delete(f)
        if _commit_or_flash("Could not delete fort record."):
            _cleanup_unreferenced_uploads([old_photo])
            flash(f"Removed fort '{name}'.", "info")
        return redirect(url_for("admin.list_forts"))

    # ---------------- Battles Management ----------------

    @bp.route("/battles")
    @login_required
    def list_battles():
        items = Battle.query.order_by(Battle.year.asc(), Battle.display_order.asc()).all()
        return render_template("admin/section_list.html", section="battles", title="Battles & Campaigns", items=items)

    @bp.route("/battles/new", methods=["GET", "POST"])
    @login_required
    def create_battle():
        return _battle_form(None)

    @bp.route("/battles/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_battle(item_id):
        return _battle_form(db.get_or_404(Battle, item_id))

    @bp.route("/battles/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_battle_publish(item_id):
        b = db.get_or_404(Battle, item_id)
        b.is_published = not b.is_published
        if _commit_or_flash():
            flash(f"'{b.name}' is now {'Published' if b.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_battles"))

    @bp.route("/battles/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_battle(item_id):
        b = db.get_or_404(Battle, item_id)
        name = b.name
        old_img = b.image_path
        # Clear non-cascading nullable FK references before deleting under SQLite foreign_keys=ON.
        TimelineEvent.query.filter_by(battle_id=b.id).update({"battle_id": None})
        HistoricalLocation.query.filter_by(battle_id=b.id).update({"battle_id": None})
        db.session.delete(b)
        if _commit_or_flash("Could not delete battle record."):
            _cleanup_unreferenced_uploads([old_img])
            flash(f"Removed battle '{name}'.", "info")
        return redirect(url_for("admin.list_battles"))

    # ---------------- Timeline Management ----------------

    @bp.route("/timeline")
    @login_required
    def list_timeline():
        items = TimelineEvent.query.order_by(TimelineEvent.year.asc(), TimelineEvent.display_order.asc()).all()
        return render_template("admin/section_list.html", section="timeline", title="Historical Timeline", items=items)

    @bp.route("/timeline/new", methods=["GET", "POST"])
    @login_required
    def create_timeline():
        return _timeline_form(None)

    @bp.route("/timeline/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_timeline(item_id):
        return _timeline_form(db.get_or_404(TimelineEvent, item_id))

    @bp.route("/timeline/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_timeline_publish(item_id):
        ev = db.get_or_404(TimelineEvent, item_id)
        ev.is_published = not ev.is_published
        if _commit_or_flash():
            flash(f"'{ev.title}' is now {'Published' if ev.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_timeline"))

    @bp.route("/timeline/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_timeline(item_id):
        ev = db.get_or_404(TimelineEvent, item_id)
        old_img = ev.image_path
        db.session.delete(ev)
        if _commit_or_flash():
            _cleanup_unreferenced_uploads([old_img])
            flash("Timeline event deleted.", "info")
        return redirect(url_for("admin.list_timeline"))

    # ---------------- Chronicle Chapters Management ----------------

    @bp.route("/chapters")
    @login_required
    def list_chapters():
        items = HistoricalPeriod.query.order_by(
            HistoricalPeriod.chapter_number.asc(),
            HistoricalPeriod.display_order.asc(),
            HistoricalPeriod.start_year.asc(),
        ).all()
        return render_template("admin/section_list.html", section="chapters", title="Chronicle Chapters", items=items)

    @bp.route("/chapters/new", methods=["GET", "POST"])
    @login_required
    def create_chapter():
        return _chapter_form(None)

    @bp.route("/chapters/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_chapter(item_id):
        return _chapter_form(db.get_or_404(HistoricalPeriod, item_id))

    @bp.route("/chapters/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_chapter_publish(item_id):
        p = db.get_or_404(HistoricalPeriod, item_id)
        p.is_published = not p.is_published
        if _commit_or_flash():
            flash(f"Chapter '{p.name}' is now {'Published' if p.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_chapters"))

    @bp.route("/chapters/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_chapter(item_id):
        p = db.get_or_404(HistoricalPeriod, item_id)
        name = p.name
        old_img = p.background_image_path
        # Clear nullable FKs before deletion under SQLite foreign_keys=ON.
        Warrior.query.filter_by(period_id=p.id).update({"period_id": None})
        Battle.query.filter_by(period_id=p.id).update({"period_id": None})
        TimelineEvent.query.filter_by(period_id=p.id).update({"period_id": None})
        db.session.delete(p)
        if _commit_or_flash("Could not delete chapter."):
            _cleanup_unreferenced_uploads([old_img])
            flash(f"Removed chapter '{name}'.", "info")
        return redirect(url_for("admin.list_chapters"))

    # ---------------- Heritage Map Locations ----------------

    @bp.route("/locations")
    @login_required
    def list_locations():
        items = HistoricalLocation.query.order_by(HistoricalLocation.id.asc()).all()
        return render_template("admin/section_list.html", section="locations", title="Heritage Map Locations", items=items)

    @bp.route("/locations/new", methods=["GET", "POST"])
    @login_required
    def create_location():
        return _location_form(None)

    @bp.route("/locations/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_location(item_id):
        return _location_form(db.get_or_404(HistoricalLocation, item_id))

    @bp.route("/locations/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_location_publish(item_id):
        loc = db.get_or_404(HistoricalLocation, item_id)
        loc.is_published = not loc.is_published
        if _commit_or_flash():
            flash(f"'{loc.name}' is now {'Published' if loc.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_locations"))

    @bp.route("/locations/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_location(item_id):
        loc = db.get_or_404(HistoricalLocation, item_id)
        old_photo = loc.photo_path
        db.session.delete(loc)
        if _commit_or_flash():
            _cleanup_unreferenced_uploads([old_photo])
            flash("Location deleted.", "info")
        return redirect(url_for("admin.list_locations"))

    # ---------------- Empire / Naval / Administration Topics ----------------

    @bp.route("/topics")
    @login_required
    def list_topics():
        items = HeritageTopic.query.order_by(HeritageTopic.section_group.asc(), HeritageTopic.display_order.asc()).all()
        return render_template("admin/section_list.html", section="topics", title="Empire, Naval & Administration Essays", items=items)

    @bp.route("/topics/new", methods=["GET", "POST"])
    @login_required
    def create_topic():
        return _topic_form(None)

    @bp.route("/topics/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_topic(item_id):
        return _topic_form(db.get_or_404(HeritageTopic, item_id))

    @bp.route("/topics/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_topic_publish(item_id):
        t = db.get_or_404(HeritageTopic, item_id)
        t.is_published = not t.is_published
        if _commit_or_flash():
            flash(f"'{t.title}' is now {'Published' if t.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_topics"))

    @bp.route("/topics/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_topic(item_id):
        t = db.get_or_404(HeritageTopic, item_id)
        old_img = t.image_path
        db.session.delete(t)
        if _commit_or_flash():
            _cleanup_unreferenced_uploads([old_img])
            flash("Heritage topic removed.", "info")
        return redirect(url_for("admin.list_topics"))

    # ---------------- Historical Documents & Media Library ----------------

    @bp.route("/documents")
    @login_required
    def list_documents():
        items = HistoricalDocument.query.order_by(HistoricalDocument.display_order.asc()).all()
        return render_template("admin/section_list.html", section="documents", title="Historical Documents & Seals", items=items)

    @bp.route("/documents/new", methods=["GET", "POST"])
    @login_required
    def create_document():
        return _document_form(None)

    @bp.route("/documents/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_document(item_id):
        return _document_form(db.get_or_404(HistoricalDocument, item_id))

    @bp.route("/documents/<int:item_id>/toggle-publish", methods=["POST"])
    @login_required
    def toggle_document_publish(item_id):
        d = db.get_or_404(HistoricalDocument, item_id)
        d.is_published = not d.is_published
        if _commit_or_flash():
            flash(f"'{d.title}' is now {'Published' if d.is_published else 'Unpublished'}.", "info")
        return redirect(url_for("admin.list_documents"))

    @bp.route("/documents/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_document(item_id):
        d = db.get_or_404(HistoricalDocument, item_id)
        old_img = d.image_path
        db.session.delete(d)
        if _commit_or_flash():
            _cleanup_unreferenced_uploads([old_img])
            flash("Historical document removed.", "info")
        return redirect(url_for("admin.list_documents"))

    @bp.route("/media")
    @login_required
    def list_media():
        items = MediaAsset.query.order_by(MediaAsset.subject_type.asc(), MediaAsset.display_order.asc()).all()
        return render_template("admin/section_list.html", section="media", title="Archival Image & Media Library", items=items)

    @bp.route("/media/new", methods=["GET", "POST"])
    @login_required
    def create_media():
        return _media_form(None)

    @bp.route("/media/<int:item_id>/edit", methods=["GET", "POST"])
    @login_required
    def edit_media(item_id):
        return _media_form(db.get_or_404(MediaAsset, item_id))

    @bp.route("/media/<int:item_id>/delete", methods=["POST"])
    @login_required
    def delete_media(item_id):
        m = db.get_or_404(MediaAsset, item_id)
        old_file = m.file_path
        db.session.delete(m)
        if _commit_or_flash():
            _cleanup_unreferenced_uploads([old_file])
            flash("Media asset removed.", "info")
        return redirect(url_for("admin.list_media"))


# ---------------------------------------------------------------------------
# Form Handlers
# ---------------------------------------------------------------------------

def _populate_and_save_artifact(artifact: WeaponArtifact, is_new: bool) -> bool:
    name = (request.form.get("name") or "").strip()
    short_desc = (request.form.get("short_description") or "").strip()
    if not name or not short_desc:
        flash(t("flash.weapon_required"), "error")
        return False

    try:
        model_source_url = _validate_optional_url(request.form.get("model_source_url"), "Model Source URL")
        display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", min_val=0, max_val=99999)
    except ValueError as exc:
        flash(str(exc), "error")
        return False

    existing_local = (request.form.get("existing_local_model") or "").strip()
    if existing_local not in {"__keep__", ""}:
        allowed_models = set(_list_existing_local_models())
        if existing_local not in allowed_models:
            flash("Selected local 3D model path is not recognized in the archive.", "error")
            return False

    raw_sketchfab = (request.form.get("sketchfab_embed_url") or "").strip()
    normalized_sf = ""
    if raw_sketchfab:
        normalized_sf = normalize_sketchfab_url(raw_sketchfab)
        if not normalized_sf:
            flash("Provided Sketchfab URL could not be parsed as a valid Sketchfab model or embed URL.", "error")
            return False

    artifact.name = name
    artifact.slug = _unique_slug(WeaponArtifact, request.form.get("slug") or "", name, artifact.id)
    artifact.subtitle = (request.form.get("subtitle") or "").strip()
    artifact.category = (request.form.get("category") or "Swords & Blades").strip()
    artifact.origin_classification = (request.form.get("origin_classification") or ORIGIN_CHOICES[2]).strip()
    artifact.origin_notes = (request.form.get("origin_notes") or "").strip()
    artifact.era = (request.form.get("era") or "17th – 18th Century CE").strip()
    artifact.region = (request.form.get("region") or "Deccan & Western India").strip()
    artifact.materials = (request.form.get("materials") or "").strip()
    artifact.dimensions = (request.form.get("dimensions") or "").strip()
    artifact.short_description = short_desc
    artifact.historical_description = (request.form.get("historical_description") or "").strip()
    artifact.name_mr = (request.form.get("name_mr") or "").strip()
    artifact.subtitle_mr = (request.form.get("subtitle_mr") or "").strip()
    artifact.short_description_mr = (request.form.get("short_description_mr") or "").strip()
    artifact.historical_description_mr = (request.form.get("historical_description_mr") or "").strip()
    artifact.origin_notes_mr = (request.form.get("origin_notes_mr") or "").strip()

    preferred = (request.form.get("render_method") or "sketchfab").strip()
    if preferred in {"sketchfab", "local_glb"}:
        artifact.render_method = preferred
    elif preferred == "ai_glb" and artifact.has_publishable_ai_model:
        artifact.render_method = "ai_glb"
    elif not artifact.render_method:
        artifact.render_method = "sketchfab"
    artifact.sketchfab_embed_url = normalized_sf

    if existing_local != "__keep__":
        artifact.local_model_path = existing_local

    newly_uploaded_files: list[str] = []
    glb_file = request.files.get("local_model_file")
    if glb_file and glb_file.filename:
        try:
            saved_glb = save_uploaded_file(
                glb_file,
                current_app.config["MODEL_UPLOAD_FOLDER"],
                "uploads/models",
                current_app.config["ALLOWED_MODEL_EXTENSIONS"],
            )
            newly_uploaded_files.append(saved_glb)
            artifact.local_model_path = saved_glb
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "error")
            return False

    artifact.model_attribution = (request.form.get("model_attribution") or "").strip()
    artifact.model_source_url = model_source_url
    artifact.model_license = (request.form.get("model_license") or "").strip()

    try:
        uploaded_photo = _handle_image_upload("primary_photo_file", "PHOTO_UPLOAD_FOLDER", "uploads/photos")
        if uploaded_photo:
            newly_uploaded_files.append(uploaded_photo)
            artifact.primary_photo_path = uploaded_photo
    except ValueError as exc:
        db.session.rollback()
        for rel in newly_uploaded_files:
            _remove_saved_upload_rel(rel)
        flash(str(exc), "error")
        return False

    artifact.primary_photo_attribution = (request.form.get("primary_photo_attribution") or "").strip()
    artifact.historical_references = parse_references_input(request.form.get("historical_references") or "")
    artifact.display_order = display_order
    artifact.is_featured = request.form.get("is_featured") == "on"
    artifact.is_published = request.form.get("is_published") == "on"

    if is_new:
        db.session.add(artifact)
    db.session.flush()

    # Optional multi-angle photographs for AI Image-to-3D reconstruction
    angle_uploads = [
        ("angle_left_file", "left", "Left side view"),
        ("angle_right_file", "right", "Right side view"),
        ("angle_back_file", "back", "Back view"),
        ("angle_top_file", "top", "Top view"),
    ]
    for field_name, angle_tag, label in angle_uploads:
        f_obj = request.files.get(field_name)
        if not f_obj or not f_obj.filename:
            continue
        try:
            saved_angle = save_uploaded_file(
                f_obj,
                current_app.config["PHOTO_UPLOAD_FOLDER"],
                "uploads/photos",
                current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
            )
            newly_uploaded_files.append(saved_angle)
            db.session.add(
                ArtifactPhoto(
                    artifact_id=artifact.id,
                    image_path=saved_angle,
                    angle_label=angle_tag,
                    caption=f"{label} of {artifact.name}",
                    attribution=artifact.primary_photo_attribution or "Museum Curatorial Upload",
                    display_order=len(artifact.photos) + 1,
                )
            )
        except ValueError as exc:
            db.session.rollback()
            for rel in newly_uploaded_files:
                _remove_saved_upload_rel(rel)
            flash(str(exc), "error")
            return False

    gallery_file = request.files.get("gallery_photo_file")
    if gallery_file and gallery_file.filename:
        try:
            saved_gallery = save_uploaded_file(
                gallery_file,
                current_app.config["PHOTO_UPLOAD_FOLDER"],
                "uploads/photos",
                current_app.config["ALLOWED_IMAGE_EXTENSIONS"],
            )
            newly_uploaded_files.append(saved_gallery)
            angle_label = (request.form.get("gallery_photo_angle") or "other").strip().lower()
            if angle_label not in ALLOWED_ANGLE_LABELS:
                angle_label = "other"
            caption = (request.form.get("gallery_photo_caption") or "").strip() or f"Photograph of {artifact.name}"
            attribution = (
                (request.form.get("gallery_photo_attribution") or "").strip()
                or artifact.primary_photo_attribution
                or "Museum Curatorial Upload"
            )
            db.session.add(
                ArtifactPhoto(
                    artifact_id=artifact.id,
                    image_path=saved_gallery,
                    angle_label=angle_label,
                    caption=caption,
                    attribution=attribution,
                    display_order=len(artifact.photos) + 1,
                )
            )
        except ValueError as exc:
            db.session.rollback()
            for rel in newly_uploaded_files:
                _remove_saved_upload_rel(rel)
            flash(str(exc), "error")
            return False

    if not _commit_or_flash("Could not save weapon exhibit. Please verify all fields and try again."):
        for rel in newly_uploaded_files:
            _remove_saved_upload_rel(rel)
        return False
    return True


def _warrior_form(warrior: Warrior | None):
    if request.method == "POST":
        w = warrior or Warrior()
        name = (request.form.get("name") or "").strip()
        intro = (request.form.get("introduction") or "").strip()
        if not name or not intro:
            flash("Personality name and introduction are required.", "error")
        else:
            try:
                period_id = _parse_optional_int(request.form.get("period_id"), "Historical Period")
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                portrait_source_url = _validate_optional_url(request.form.get("portrait_source_url"), "Portrait Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            w.name = name
            w.slug = _unique_slug(Warrior, request.form.get("slug") or "", name, w.id)
            w.historical_title = (request.form.get("historical_title") or "").strip()
            w.role_category = (request.form.get("role_category") or "Military Commanders").strip()
            w.role_tags = (request.form.get("role_tags") or w.role_category).strip()
            w.birth_date = (request.form.get("birth_date") or "").strip()
            w.death_date = (request.form.get("death_date") or "").strip()
            w.birth_place = (request.form.get("birth_place") or "").strip()
            w.lineage_family = (request.form.get("lineage_family") or "").strip()
            w.era_label = (request.form.get("era_label") or "").strip()
            w.period_id = period_id
            w.portrait_authenticity = (request.form.get("portrait_authenticity") or "").strip()
            w.portrait_attribution = (request.form.get("portrait_attribution") or "").strip()
            w.portrait_source_url = portrait_source_url
            if uploaded:
                w.portrait_path = uploaded

            w.introduction = intro
            w.biography = (request.form.get("biography") or "").strip()
            w.military_contributions = (request.form.get("military_contributions") or "").strip()
            w.historical_achievements = (request.form.get("historical_achievements") or "").strip()
            w.historical_significance = (request.form.get("historical_significance") or "").strip()
            w.legacy = (request.form.get("legacy") or "").strip()
            w.historiography_notes = (request.form.get("historiography_notes") or "").strip()
            w.life_timeline_json = parse_timeline_input(request.form.get("life_timeline") or "")
            w.references_json = parse_references_input(request.form.get("references_text") or "")
            w.display_order = display_order
            w.is_featured = request.form.get("is_featured") == "on"
            w.is_published = request.form.get("is_published") == "on"

            if warrior is None:
                db.session.add(w)

            with db.session.no_autoflush:
                battle_ids = [int(x) for x in request.form.getlist("battle_ids") if x.isdigit()]
                fort_ids = [int(x) for x in request.form.getlist("fort_ids") if x.isdigit()]
                weapon_ids = [int(x) for x in request.form.getlist("weapon_ids") if x.isdigit()]
                w.battles = Battle.query.filter(Battle.id.in_(battle_ids)).all() if battle_ids else []
                w.forts = Fort.query.filter(Fort.id.in_(fort_ids)).all() if fort_ids else []
                w.weapons = WeaponArtifact.query.filter(WeaponArtifact.id.in_(weapon_ids)).all() if weapon_ids else []

            if _commit_or_flash("Could not save personality profile."):
                flash(f"Saved personality profile '{w.name}'.", "success")
                return redirect(url_for("admin.list_warriors"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="warriors",
        item=warrior,
        periods=HistoricalPeriod.query.order_by(HistoricalPeriod.start_year.asc()).all(),
        all_battles=Battle.query.order_by(Battle.year.asc()).all(),
        all_forts=Fort.query.order_by(Fort.name.asc()).all(),
        all_weapons=WeaponArtifact.query.order_by(WeaponArtifact.name.asc()).all(),
        role_choices=WARRIOR_ROLES,
        timeline_text=format_timeline_text(warrior.life_timeline) if warrior else "",
        refs_text=warrior.formatted_references_text() if warrior else "",
    )


def _fort_form(fort: Fort | None):
    if request.method == "POST":
        f = fort or Fort()
        name = (request.form.get("name") or "").strip()
        bg = (request.form.get("historical_background") or "").strip()
        if not name or not bg:
            flash("Fort name and historical background are required.", "error")
        else:
            try:
                lat = _parse_float(request.form.get("coordinates_lat"), "Latitude", -90.0, 90.0)
                lng = _parse_float(request.form.get("coordinates_lng"), "Longitude", -180.0, 180.0)
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                photo_source_url = _validate_optional_url(request.form.get("primary_photo_source_url"), "Photo Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            f.name = name
            f.slug = _unique_slug(Fort, request.form.get("slug") or "", name, f.id)
            f.marathi_name = (request.form.get("marathi_name") or "").strip()
            f.fort_type = (request.form.get("fort_type") or FORT_TYPES[0]).strip()
            f.district_region = (request.form.get("district_region") or "").strip()
            f.elevation = (request.form.get("elevation") or "").strip()
            f.coordinates_lat = lat
            f.coordinates_lng = lng
            f.architectural_details = (request.form.get("architectural_details") or "").strip()
            f.historical_background = bg
            f.strategic_importance = (request.form.get("strategic_importance") or "").strip()
            f.important_events = (request.form.get("important_events") or "").strip()
            f.historiography_notes = (request.form.get("historiography_notes") or "").strip()
            f.timeline_json = parse_timeline_input(request.form.get("timeline_text") or "")
            f.references_json = parse_references_input(request.form.get("references_text") or "")
            f.primary_photo_attribution = (request.form.get("primary_photo_attribution") or "").strip()
            f.primary_photo_source_url = photo_source_url
            if uploaded:
                f.primary_photo_path = uploaded
            f.display_order = display_order
            f.is_featured = request.form.get("is_featured") == "on"
            f.is_published = request.form.get("is_published") == "on"
            if fort is None:
                db.session.add(f)
            if _commit_or_flash("Could not save fort record."):
                flash(f"Saved fort '{f.name}'.", "success")
                return redirect(url_for("admin.list_forts"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="forts",
        item=fort,
        fort_types=FORT_TYPES,
        timeline_text=format_timeline_text(fort.timeline_list) if fort else "",
        refs_text=fort.formatted_references_text() if fort else "",
    )


def _battle_form(battle: Battle | None):
    if request.method == "POST":
        b = battle or Battle()
        name = (request.form.get("name") or "").strip()
        bg = (request.form.get("historical_background") or "").strip()
        if not name or not bg:
            flash("Battle name and historical background are required.", "error")
        else:
            try:
                year = _parse_int(request.form.get("year"), 1659, "Year", 1000, 2200)
                lat = _parse_float(request.form.get("coordinates_lat"), "Latitude", -90.0, 90.0)
                lng = _parse_float(request.form.get("coordinates_lng"), "Longitude", -180.0, 180.0)
                period_id = _parse_optional_int(request.form.get("period_id"), "Historical Period")
                fort_id = _parse_optional_int(request.form.get("fort_id"), "Primary Fort")
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                image_source_url = _validate_optional_url(request.form.get("image_source_url"), "Visual Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            b.name = name
            b.slug = _unique_slug(Battle, request.form.get("slug") or "", name, b.id)
            b.date_display = (request.form.get("date_display") or str(year)).strip()
            b.year = year
            b.location_name = (request.form.get("location_name") or "").strip()
            b.campaign_type = (request.form.get("campaign_type") or CAMPAIGN_TYPES[0]).strip()
            b.coordinates_lat = lat
            b.coordinates_lng = lng
            b.period_id = period_id
            b.fort_id = fort_id
            b.involved_powers = (request.form.get("involved_powers") or "").strip()
            b.historical_background = bg
            b.outcome = (request.form.get("outcome") or "").strip()
            b.strategic_significance = (request.form.get("strategic_significance") or "").strip()
            b.historiography_notes = (request.form.get("historiography_notes") or "").strip()
            b.image_authenticity = (request.form.get("image_authenticity") or "Historical Location Photograph").strip()
            b.image_attribution = (request.form.get("image_attribution") or "").strip()
            b.image_source_url = image_source_url
            if uploaded:
                b.image_path = uploaded
            b.references_json = parse_references_input(request.form.get("references_text") or "")
            b.display_order = display_order
            b.is_featured = request.form.get("is_featured") == "on"
            b.is_published = request.form.get("is_published") == "on"
            if battle is None:
                db.session.add(b)
            if _commit_or_flash("Could not save campaign record."):
                flash(f"Saved campaign '{b.name}'.", "success")
                return redirect(url_for("admin.list_battles"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="battles",
        item=battle,
        periods=HistoricalPeriod.query.order_by(HistoricalPeriod.start_year.asc()).all(),
        all_forts=Fort.query.order_by(Fort.name.asc()).all(),
        campaign_types=CAMPAIGN_TYPES,
        refs_text=battle.formatted_references_text() if battle else "",
    )


def _chapter_form(chapter: HistoricalPeriod | None):
    if request.method == "POST":
        p = chapter or HistoricalPeriod()
        old_img = p.background_image_path
        name = (request.form.get("name") or "").strip()
        summary = (request.form.get("summary") or "").strip()
        if not name or not summary:
            flash("Chapter title and summary are required.", "error")
        else:
            try:
                chapter_number = _parse_int(request.form.get("chapter_number"), 1, "Chapter Number", 1, 99)
                start_year = _parse_int(request.form.get("start_year"), 1630, "Start Year", 1000, 2200)
                end_year = _parse_int(request.form.get("end_year"), 1649, "End Year", 1000, 2200)
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                source_url = _validate_optional_url(request.form.get("background_source_url"), "Image Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            p.slug = _unique_slug(HistoricalPeriod, request.form.get("slug") or "", name, p.id)
            p.chapter_number = chapter_number
            p.name = name
            p.name_mr = (request.form.get("name_mr") or "").strip()
            p.date_range = (request.form.get("date_range") or f"{start_year} – {end_year} CE").strip()
            p.date_range_mr = (request.form.get("date_range_mr") or "").strip()
            p.start_year = start_year
            p.end_year = end_year
            p.summary = summary
            p.summary_mr = (request.form.get("summary_mr") or "").strip()
            p.overview_essay = (request.form.get("overview_essay") or "").strip()
            p.overview_essay_mr = (request.form.get("overview_essay_mr") or "").strip()
            p.military_doctrine = (request.form.get("military_doctrine") or "").strip()
            p.military_doctrine_mr = (request.form.get("military_doctrine_mr") or "").strip()
            p.background_caption = (request.form.get("background_caption") or "").strip()
            p.background_caption_mr = (request.form.get("background_caption_mr") or "").strip()
            p.background_attribution = (request.form.get("background_attribution") or "").strip()
            p.background_source_url = source_url
            p.references_json = parse_references_input(request.form.get("references_text") or "")
            p.display_order = display_order
            p.is_published = request.form.get("is_published") == "on"
            if uploaded:
                p.background_image_path = uploaded

            if chapter is None:
                db.session.add(p)
            if _commit_or_flash("Could not save chapter."):
                if uploaded and old_img and old_img != uploaded:
                    _cleanup_unreferenced_uploads([old_img])
                flash(f"Saved chapter '{p.name}'.", "success")
                return redirect(url_for("admin.list_chapters"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="chapters",
        item=chapter,
        refs_text=chapter.formatted_references_text() if chapter else "",
    )


def _timeline_form(ev: TimelineEvent | None):
    if request.method == "POST":
        t = ev or TimelineEvent()
        old_img = t.image_path
        title = (request.form.get("title") or "").strip()
        summary = (request.form.get("summary") or "").strip()
        if not title or not summary:
            flash("Event title and summary are required.", "error")
        else:
            try:
                year = _parse_int(request.form.get("year"), 1674, "Year", 1000, 2200)
                period_id = _parse_optional_int(request.form.get("period_id"), "Period")
                warrior_id = _parse_optional_int(request.form.get("warrior_id"), "Linked Personality")
                battle_id = _parse_optional_int(request.form.get("battle_id"), "Linked Battle")
                fort_id = _parse_optional_int(request.form.get("fort_id"), "Linked Fort")
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                lat = _parse_float(request.form.get("latitude"), "Latitude", -90.0, 90.0, required=False)
                lng = _parse_float(request.form.get("longitude"), "Longitude", -180.0, 180.0, required=False)
                img_source_url = _validate_optional_url(request.form.get("image_source_url"), "Image Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            t.year = year
            t.date_display = (request.form.get("date_display") or str(year)).strip()
            t.date_display_mr = (request.form.get("date_display_mr") or "").strip()
            t.title = title
            t.title_mr = (request.form.get("title_mr") or "").strip()
            t.category = (request.form.get("category") or "Political & Coronation").strip()
            t.summary = summary
            t.summary_mr = (request.form.get("summary_mr") or "").strip()
            t.detailed_description = (request.form.get("detailed_description") or "").strip()
            t.detailed_description_mr = (request.form.get("detailed_description_mr") or "").strip()
            t.certainty_level = (request.form.get("certainty_level") or "Documented Historical Fact").strip()
            t.location_name = (request.form.get("location_name") or "").strip()
            t.location_name_mr = (request.form.get("location_name_mr") or "").strip()
            t.latitude = lat
            t.longitude = lng
            t.image_caption = (request.form.get("image_caption") or "").strip()
            t.image_caption_mr = (request.form.get("image_caption_mr") or "").strip()
            t.image_attribution = (request.form.get("image_attribution") or "").strip()
            t.image_source_url = img_source_url
            if uploaded:
                t.image_path = uploaded
            t.period_id = period_id
            t.warrior_id = warrior_id
            t.battle_id = battle_id
            t.fort_id = fort_id
            t.references_json = parse_references_input(request.form.get("references_text") or "")
            t.display_order = display_order
            t.is_published = request.form.get("is_published") == "on"
            if ev is None:
                db.session.add(t)
            if _commit_or_flash("Could not save timeline event."):
                if uploaded and old_img and old_img != uploaded:
                    _cleanup_unreferenced_uploads([old_img])
                flash(f"Saved timeline event '{t.title}'.", "success")
                return redirect(url_for("admin.list_timeline"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="timeline",
        item=ev,
        periods=HistoricalPeriod.query.order_by(HistoricalPeriod.chapter_number.asc(), HistoricalPeriod.start_year.asc()).all(),
        all_warriors=Warrior.query.order_by(Warrior.name.asc()).all(),
        all_battles=Battle.query.order_by(Battle.name.asc()).all(),
        all_forts=Fort.query.order_by(Fort.name.asc()).all(),
        refs_text=ev.formatted_references_text() if ev else "",
    )


def _location_form(loc: HistoricalLocation | None):
    if request.method == "POST":
        m = loc or HistoricalLocation()
        name = (request.form.get("name") or "").strip()
        sig = (request.form.get("significance") or "").strip()
        if not name or not sig:
            flash("Location name and significance are required.", "error")
        else:
            try:
                lat = _parse_float(request.form.get("latitude"), "Latitude", -90.0, 90.0, required=True)
                lng = _parse_float(request.form.get("longitude"), "Longitude", -180.0, 180.0, required=True)
                fort_id = _parse_optional_int(request.form.get("fort_id"), "Linked Fort")
                battle_id = _parse_optional_int(request.form.get("battle_id"), "Linked Battle")
                photo_source_url = _validate_optional_url(request.form.get("photo_source_url"), "Photo Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            m.name = name
            m.slug = _unique_slug(HistoricalLocation, request.form.get("slug") or "", name, m.id)
            m.location_type = (request.form.get("location_type") or LOCATION_TYPES[0]).strip()
            m.modern_region = (request.form.get("modern_region") or "").strip()
            m.latitude = lat
            m.longitude = lng
            m.significance = sig
            m.associated_personalities_text = (request.form.get("associated_personalities_text") or "").strip()
            m.related_events_text = (request.form.get("related_events_text") or "").strip()
            m.fort_id = fort_id
            m.battle_id = battle_id
            m.photo_attribution = (request.form.get("photo_attribution") or "").strip()
            m.photo_source_url = photo_source_url
            if uploaded:
                m.photo_path = uploaded
            m.references_json = parse_references_input(request.form.get("references_text") or "")
            m.is_published = request.form.get("is_published") == "on"
            if loc is None:
                db.session.add(m)
            if _commit_or_flash("Could not save map location."):
                flash(f"Saved map location '{m.name}'.", "success")
                return redirect(url_for("admin.list_locations"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="locations",
        item=loc,
        location_types=LOCATION_TYPES,
        all_forts=Fort.query.order_by(Fort.name.asc()).all(),
        all_battles=Battle.query.order_by(Battle.name.asc()).all(),
        refs_text=loc.formatted_references_text() if loc else "",
    )


def _topic_form(topic: HeritageTopic | None):
    if request.method == "POST":
        t = topic or HeritageTopic()
        title = (request.form.get("title") or "").strip()
        content = (request.form.get("content") or "").strip()
        if not title or not content:
            flash("Topic title and content are required.", "error")
        else:
            try:
                section_group = (request.form.get("section_group") or "empire").strip()
                if section_group not in TOPIC_GROUPS:
                    raise ValueError("Invalid section group selected.")
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                image_source_url = _validate_optional_url(request.form.get("image_source_url"), "Image Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            t.section_group = section_group
            t.title = title
            t.slug = _unique_slug(HeritageTopic, request.form.get("slug") or "", title, t.id)
            t.subtitle = (request.form.get("subtitle") or "").strip()
            t.summary = (request.form.get("summary") or content[:220]).strip()
            t.content = content
            t.historiography_notes = (request.form.get("historiography_notes") or "").strip()
            t.image_authenticity = (request.form.get("image_authenticity") or "Archival Visual").strip()
            t.image_attribution = (request.form.get("image_attribution") or "").strip()
            t.image_source_url = image_source_url
            if uploaded:
                t.image_path = uploaded
            t.references_json = parse_references_input(request.form.get("references_text") or "")
            t.display_order = display_order
            t.is_published = request.form.get("is_published") == "on"
            if topic is None:
                db.session.add(t)
            if _commit_or_flash("Could not save heritage topic."):
                flash(f"Saved heritage topic '{t.title}'.", "success")
                return redirect(url_for("admin.list_topics"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="topics",
        item=topic,
        topic_groups=TOPIC_GROUPS,
        refs_text=topic.formatted_references_text() if topic else "",
    )


def _document_form(doc: HistoricalDocument | None):
    if request.method == "POST":
        d = doc or HistoricalDocument()
        title = (request.form.get("title") or "").strip()
        summary = (request.form.get("summary") or "").strip()
        if not title or not summary:
            flash("Document title and summary are required.", "error")
        else:
            try:
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                image_source_url = _validate_optional_url(request.form.get("image_source_url"), "Image Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            d.title = title
            d.slug = _unique_slug(HistoricalDocument, request.form.get("slug") or "", title, d.id)
            d.date_display = (request.form.get("date_display") or "").strip()
            d.issuer = (request.form.get("issuer") or "").strip()
            d.language_script = (request.form.get("language_script") or "").strip()
            d.document_type = (request.form.get("document_type") or "Royal Edict").strip()
            d.summary = summary
            d.historical_context = (request.form.get("historical_context") or "").strip()
            d.historiography_notes = (request.form.get("historiography_notes") or "").strip()
            d.image_authenticity = (request.form.get("image_authenticity") or "Archival Manuscript").strip()
            d.image_attribution = (request.form.get("image_attribution") or "").strip()
            d.image_source_url = image_source_url
            if uploaded:
                d.image_path = uploaded
            d.references_json = parse_references_input(request.form.get("references_text") or "")
            d.display_order = display_order
            d.is_published = request.form.get("is_published") == "on"
            if doc is None:
                db.session.add(d)
            if _commit_or_flash("Could not save document record."):
                flash(f"Saved document '{d.title}'.", "success")
                return redirect(url_for("admin.list_documents"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template(
        "admin/heritage_form.html",
        section="documents",
        item=doc,
        refs_text=doc.formatted_references_text() if doc else "",
    )


def _media_form(asset: MediaAsset | None):
    if request.method == "POST":
        m = asset or MediaAsset()
        title = (request.form.get("title") or "").strip()
        if not title:
            flash("Image title is required.", "error")
        else:
            try:
                display_order = _parse_int(request.form.get("display_order"), 100, "Display Order", 0, 99999)
                source_url = _validate_optional_url(request.form.get("source_url"), "Source URL")
                uploaded = _handle_image_upload("image_file")
            except ValueError as exc:
                flash(str(exc), "error")
                return redirect(request.url)

            m.title = title
            m.subject_type = (request.form.get("subject_type") or "weapon").strip()
            m.subject_slug = (request.form.get("subject_slug") or "").strip()
            m.authenticity_type = (request.form.get("authenticity_type") or "Original Historical Photograph").strip()
            m.creator_institution = (request.form.get("creator_institution") or "").strip()
            m.license = (request.form.get("license") or "").strip()
            m.attribution = (request.form.get("attribution") or "").strip()
            m.source_url = source_url
            m.caption = (request.form.get("caption") or "").strip()
            m.is_placeholder = request.form.get("is_placeholder") == "on"
            if uploaded:
                m.file_path = uploaded
            m.display_order = display_order
            if asset is None:
                db.session.add(m)
            if _commit_or_flash("Could not save media record."):
                flash(f"Saved media record '{m.title}'.", "success")
                return redirect(url_for("admin.list_media"))
            elif uploaded:
                _remove_saved_upload_rel(uploaded)

    return render_template("admin/heritage_form.html", section="media", item=asset)
