"""Asynchronous AI Image-to-3D generation orchestrator and lifecycle manager."""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
import trimesh
from werkzeug.datastructures import FileStorage

from ai3d.providers import AI3DError, build_provider, download_model_stream
from models import ArtifactGenerationJob, WeaponArtifact, db, utcnow
from security import validate_uploaded_model

logger = logging.getLogger(__name__)

ALLOWED_ANGLE_LABELS = ("front", "left", "right", "side", "back", "top", "closeup", "other")
_ACTIVE_STATUSES = {"pending", "processing"}
_JOB_START_LOCK = threading.Lock()


def _safe_join(root_dir: str, relative_path: str) -> str:
    root_abs = os.path.abspath(root_dir)
    target = os.path.abspath(os.path.join(root_abs, relative_path))
    if os.path.commonpath([root_abs, target]) != root_abs:
        raise AI3DError("Invalid file path detected.")
    return target


def validate_and_inspect_model_file(abs_path: str, model_format: str) -> tuple[int, int, int]:
    """Validate GLB/GLTF structure and verify real 3D mesh geometry via trimesh.

    Returns (file_bytes, vertex_count, face_count).
    """
    if not os.path.isfile(abs_path):
        raise AI3DError("Generated 3D model file is missing on disk.")

    ext = (model_format or os.path.splitext(abs_path)[1].lstrip(".")).lower()
    if ext not in {"glb", "gltf"}:
        raise AI3DError(f"Unsupported generated model format '.{ext}'. Expected GLB or GLTF.")

    file_bytes = os.path.getsize(abs_path)
    with open(abs_path, "rb") as fh:
        fs = FileStorage(stream=fh, filename=f"model.{ext}")
        try:
            validate_uploaded_model(fs, ext)
        except ValueError as exc:
            raise AI3DError(str(exc)) from exc

    vertex_count = 0
    face_count = 0
    try:
        loaded = trimesh.load(abs_path, file_type=ext, force="scene")
        if hasattr(loaded, "geometry") and isinstance(loaded.geometry, dict):
            for geom in loaded.geometry.values():
                if hasattr(geom, "vertices"):
                    vertex_count += int(len(geom.vertices))
                if hasattr(geom, "faces"):
                    face_count += int(len(geom.faces))
        elif hasattr(loaded, "vertices"):
            vertex_count = int(len(loaded.vertices))
            if hasattr(loaded, "faces"):
                face_count = int(len(loaded.faces))
    except Exception as exc:
        raise AI3DError(f"Generated file failed 3D geometry verification: {exc}") from exc

    if vertex_count < 3 or face_count < 1:
        raise AI3DError("Generated file does not contain valid 3D mesh geometry (empty vertices/faces).")

    return file_bytes, vertex_count, face_count


def _resolve_input_image_path(rel_path: str, app) -> str | None:
    """Resolve an artifact image path safely across PHOTO_UPLOAD_FOLDER or static/."""
    clean = (rel_path or "").strip().lstrip("/")
    if not clean:
        return None
    if clean.startswith("uploads/photos/") and app.config.get("PHOTO_UPLOAD_FOLDER"):
        candidate = _safe_join(app.config["PHOTO_UPLOAD_FOLDER"], clean.removeprefix("uploads/photos/"))
        if os.path.isfile(candidate):
            return candidate
    static_root = os.path.join(app.root_path, "static")
    candidate = _safe_join(static_root, clean)
    return candidate if os.path.isfile(candidate) else None


def collect_artifact_input_images(artifact: WeaponArtifact, app, input_mode: str, max_image_bytes: int) -> list[dict]:
    """Gather validated image paths for single-view or multi-view AI reconstruction."""
    candidates: list[dict] = []
    seen_paths: set[str] = set()

    def _add(rel_path: str, angle: str) -> None:
        clean = (rel_path or "").strip().lstrip("/")
        if not clean or clean in seen_paths:
            return
        abs_path = _resolve_input_image_path(clean, app)
        if not abs_path:
            return
        size = os.path.getsize(abs_path)
        if size == 0 or size > max_image_bytes:
            raise AI3DError(
                f"Source photograph '{os.path.basename(clean)}' exceeds the "
                f"{max_image_bytes // (1024 * 1024)} MB provider limit."
            )
        candidates.append({"rel_path": clean, "abs_path": abs_path, "angle": angle})
        seen_paths.add(clean)

    # Always prioritize primary artifact photograph as front view
    if artifact.primary_photo_path:
        _add(artifact.primary_photo_path, "front")

    if input_mode == "multiview":
        preferred_order = ("front", "left", "back", "right", "side", "top", "closeup", "other")
        ordered_photos = sorted(
            artifact.photos,
            key=lambda p: (
                preferred_order.index(p.angle_label) if p.angle_label in preferred_order else 99,
                p.display_order,
                p.id,
            ),
        )
        for photo in ordered_photos:
            _add(photo.image_path, (photo.angle_label or "other").lower())
            if len(candidates) >= 4:
                break
    elif not candidates and artifact.photos:
        _add(artifact.photos[0].image_path, "front")

    if not candidates:
        raise AI3DError("Upload at least one artifact photograph before starting AI 3D generation.")

    return candidates[:4] if input_mode == "multiview" else candidates[:1]


def start_generation_job(
    app,
    artifact: WeaponArtifact,
    provider_name: str | None = None,
    input_mode: str = "single",
    geometry_quality: str = "standard",
    enable_pbr: bool = True,
    user_id: int | None = None,
    spawn_thread: bool = True,
) -> ArtifactGenerationJob:
    """Validate inputs, create an async generation job record, and start background processing."""
    provider = build_provider(provider_name or app.config["AI_3D_PROVIDER"], app.config)
    if not provider.api_key:
        raise AI3DError(
            f"{provider.label} is not configured yet. Add the API key to your server .env file."
        )

    mode = "multiview" if input_mode == "multiview" else "single"
    quality = "detailed" if geometry_quality == "detailed" else "standard"
    max_img_bytes = int(app.config.get("AI_3D_MAX_IMAGE_BYTES", 20 * 1024 * 1024))
    images = collect_artifact_input_images(artifact, app, mode, max_img_bytes)
    if mode == "multiview" and len(images) < 2:
        # Gracefully fall back or inform user honestly if fewer than 2 photos exist
        mode = "single"

    with _JOB_START_LOCK:
        active = ArtifactGenerationJob.query.filter(
            ArtifactGenerationJob.artifact_id == artifact.id,
            ArtifactGenerationJob.status.in_(_ACTIVE_STATUSES),
        ).first()
        if active:
            raise AI3DError(
                f"A 3D generation job (#{active.id}) is already {active.status} for this artifact. "
                "Wait for it to finish before starting another."
            )

        previous_attempts = ArtifactGenerationJob.query.filter_by(artifact_id=artifact.id).count()
        job = ArtifactGenerationJob(
            artifact_id=artifact.id,
            provider=provider.name,
            model_version=provider.model_version,
            status="pending",
            progress=5,
            input_mode=mode,
            geometry_quality=quality,
            enable_pbr=bool(enable_pbr),
            input_images_json=json.dumps(
                [{"path": i["rel_path"], "angle": i["angle"]} for i in images],
                ensure_ascii=False,
            ),
            attempts=previous_attempts + 1,
            created_by_user_id=user_id,
        )
        db.session.add(job)

        # Keep any previously approved/published model visible until the new job is approved
        artifact.generation_status = "pending"
        artifact.generation_provider = provider.name
        artifact.generation_progress = 5
        artifact.generation_error = ""
        artifact.generation_timestamp = utcnow()
        db.session.commit()
        job_id = job.id
        artifact_id = artifact.id

    if spawn_thread:
        worker = threading.Thread(
            target=execute_generation_job,
            args=(app, job_id, artifact_id),
            name=f"ai3d-job-{job_id}",
            daemon=True,
        )
        worker.start()

    return job


def execute_generation_job(
    app,
    job_id: int,
    artifact_id: int,
    submit_pace_fn=None,
) -> str:
    """Execute upload -> submit -> poll -> download -> validate -> stage for one job.

    Returns the final job status string: 'completed', 'failed', or 'cancelled'.
    """
    with app.app_context():
        job = db.session.get(ArtifactGenerationJob, job_id)
        artifact = db.session.get(WeaponArtifact, artifact_id)
        if not job or not artifact:
            return "failed"
        if job.status == "cancelled":
            return "cancelled"

        staging_dir = app.config["GENERATED_MODEL_STAGING_FOLDER"]
        os.makedirs(staging_dir, exist_ok=True)

        try:
            provider = build_provider(job.provider, app.config)
            input_images = []
            for entry in job.input_images:
                rel = entry.get("path") or ""
                abs_path = _resolve_input_image_path(rel, app)
                if abs_path:
                    input_images.append({"rel_path": rel, "abs_path": abs_path, "angle": entry.get("angle", "front")})

            if not input_images:
                raise AI3DError("Source photograph is missing on disk; upload a valid image before converting.")

            if callable(submit_pace_fn):
                submit_pace_fn()

            # Re-check cancellation right before spending provider credits
            db.session.refresh(job)
            if job.status == "cancelled":
                return "cancelled"

            job.status = "processing"
            job.started_at = utcnow()
            job.progress = 10
            artifact.generation_status = "processing"
            artifact.generation_progress = 10
            db.session.commit()

            task_id = provider.submit_job(
                images=input_images,
                input_mode=job.input_mode,
                geometry_quality=job.geometry_quality,
                enable_pbr=job.enable_pbr,
            )
            job.external_task_id = task_id
            job.progress = 20
            artifact.generation_task_id = task_id
            artifact.generation_progress = 20
            db.session.commit()

            poll_interval = max(0.05, float(app.config.get("AI_3D_POLL_INTERVAL_SECONDS", 3)))
            max_wait = max(10, int(app.config.get("AI_3D_JOB_TIMEOUT_SECONDS", 420)))
            deadline = time.monotonic() + max_wait
            result = None

            while time.monotonic() < deadline:
                db.session.refresh(job)
                if job.status == "cancelled":
                    return "cancelled"
                result = provider.poll_job(task_id)
                mapped_progress = max(job.progress, min(92, result.progress or job.progress))
                if result.status == "completed":
                    break
                if result.status == "failed":
                    raise AI3DError(result.error_message or "AI 3D reconstruction failed at provider.")
                job.status = "processing"
                job.progress = mapped_progress
                artifact.generation_status = "processing"
                artifact.generation_progress = mapped_progress
                db.session.commit()
                sleep_for = poll_interval
                if result.retry_after_seconds is not None:
                    sleep_for = max(poll_interval, min(15.0, result.retry_after_seconds))
                time.sleep(sleep_for)
            else:
                raise AI3DError(f"AI 3D generation timed out after {max_wait} seconds.")

            db.session.refresh(job)
            if job.status == "cancelled":
                return "cancelled"

            if not result or not result.model_url:
                raise AI3DError("Provider reported completion but did not provide a GLB/GLTF download URL.")

            ext = "gltf" if result.model_format == "gltf" else "glb"
            filename = f"{artifact.slug}_job{job.id}.{ext}"
            staged_path = _safe_join(staging_dir, filename)
            allowed_hosts = set(app.config.get("AI_3D_ALLOWED_DOWNLOAD_HOSTS", set()))
            max_model_bytes = int(app.config.get("AI_3D_MAX_MODEL_BYTES", 64 * 1024 * 1024))

            job.progress = 94
            artifact.generation_progress = 94
            db.session.commit()

            download_model_stream(
                result.model_url,
                staged_path,
                allowed_suffixes=allowed_hosts,
                max_bytes=max_model_bytes,
                timeout=max(30, int(app.config.get("AI_3D_HTTP_TIMEOUT_SECONDS", 60))),
            )

            try:
                file_bytes, vertex_count, face_count = validate_and_inspect_model_file(staged_path, ext)
            except AI3DError:
                if os.path.exists(staged_path):
                    os.remove(staged_path)
                raise

            # Preserve previously approved & published model on disk until replacement is published.
            now = utcnow()
            rel_staged = f"staging/{filename}"
            job.status = "completed"
            job.progress = 100
            job.output_model_path = rel_staged
            job.output_format = ext
            job.output_file_bytes = file_bytes
            job.vertex_count = vertex_count
            job.face_count = face_count
            job.completed_at = now
            job.error_message = ""

            artifact.generated_model_path = rel_staged
            artifact.generated_model_format = ext
            artifact.generation_status = "completed"
            artifact.generation_provider = provider.name
            artifact.generation_task_id = task_id
            artifact.generation_progress = 100
            artifact.generation_error = ""
            artifact.generation_timestamp = now
            artifact.is_ai_generated = True
            # Explicit curator review required before public visibility
            artifact.generated_model_approved = False
            artifact.generated_model_published = False
            db.session.commit()
            logger.info(
                "AI 3D job #%s completed for artifact '%s' (%s bytes, %s verts, %s faces).",
                job.id,
                artifact.slug,
                file_bytes,
                vertex_count,
                face_count,
            )
            return "completed"
        except Exception as exc:
            db.session.rollback()
            err_text = str(exc)[:1000] if isinstance(exc, AI3DError) else f"Unexpected generation error: {str(exc)[:400]}"
            logger.warning("AI 3D job #%s failed for artifact %s: %s", job_id, artifact_id, err_text)
            job = db.session.get(ArtifactGenerationJob, job_id)
            artifact = db.session.get(WeaponArtifact, artifact_id)
            if job:
                job.status = "failed"
                job.error_message = err_text
                job.completed_at = utcnow()
            if artifact:
                artifact.generation_status = "failed"
                artifact.generation_error = err_text
                artifact.generation_progress = 0
                artifact.generation_timestamp = utcnow()
            db.session.commit()
            return "failed"


_run_generation_worker = execute_generation_job


def _resolve_model_disk_path(rel_path: str, config) -> str | None:
    if not rel_path:
        return None
    if rel_path.startswith("staging/"):
        return _safe_join(config["GENERATED_MODEL_STAGING_FOLDER"], rel_path.removeprefix("staging/"))
    if rel_path.startswith("generated_models/"):
        return _safe_join(config["GENERATED_MODEL_FOLDER"], rel_path.removeprefix("generated_models/"))
    return None


def approve_generated_model(artifact: WeaponArtifact, config) -> None:
    if not artifact.generated_model_path or artifact.generation_status not in {"completed", "rejected", "draft"}:
        raise AI3DError("No completed or draft 3D model is available to approve.")
    disk_path = _resolve_model_disk_path(artifact.generated_model_path, config)
    if not disk_path or not os.path.isfile(disk_path):
        raise AI3DError("Generated model file could not be located on disk.")
    artifact.generated_model_approved = True
    if artifact.generation_status in {"rejected", "draft"}:
        artifact.generation_status = "completed"
        artifact.generation_error = ""
    db.session.commit()


def save_generated_as_draft(artifact: WeaponArtifact, config) -> None:
    """Save a staged/generated 3D model explicitly as an unpublished Draft.

    Never overwrites or unpublishes an existing public local_glb/sketchfab viewer.
    """
    if not artifact.generated_model_path:
        raise AI3DError("No generated or staged 3D model is available to save as a draft.")
    disk_path = _resolve_model_disk_path(artifact.generated_model_path, config)
    if not disk_path or not os.path.isfile(disk_path):
        raise AI3DError("Generated model file could not be located on disk.")

    artifact.generation_status = "draft"
    artifact.generated_model_approved = False
    artifact.generated_model_published = False
    artifact.generation_timestamp = utcnow()
    if artifact.render_method == "ai_glb":
        artifact.render_method = "local_glb" if artifact.local_model_path else "sketchfab"
    db.session.commit()


def approve_and_publish_model(artifact: WeaponArtifact, config) -> None:
    """Atomically approve and publish a validated staged/draft GLB in a single DB commit."""
    if not artifact.generated_model_path or artifact.generation_status not in {"completed", "rejected", "draft"}:
        raise AI3DError("No completed or draft 3D model is available to approve and publish.")
    disk_path = _resolve_model_disk_path(artifact.generated_model_path, config)
    if not disk_path or not os.path.isfile(disk_path):
        raise AI3DError("Generated model file could not be located on disk.")
    artifact.generated_model_approved = True
    if artifact.generation_status in {"rejected", "draft"}:
        artifact.generation_status = "completed"
        artifact.generation_error = ""
    publish_generated_model(artifact, config)


def get_model_management_buckets(config) -> dict[str, list[dict]]:
    """Return all artifacts organized into the 6 curator model-management buckets."""
    buckets: dict[str, list[dict]] = {
        "pending": [],
        "generating": [],
        "completed": [],
        "published": [],
        "failed": [],
        "draft": [],
    }
    artifacts = WeaponArtifact.query.order_by(
        WeaponArtifact.generation_timestamp.desc(),
        WeaponArtifact.updated_at.desc(),
        WeaponArtifact.id.desc(),
    ).all()
    for art in artifacts:
        st = (art.generation_status or "none").lower()
        latest = art.generation_jobs[0] if art.generation_jobs else None
        disk_path = _resolve_model_disk_path(art.generated_model_path, config)
        has_file = bool(disk_path and os.path.isfile(disk_path))
        entry = {
            "artifact_id": art.id,
            "name": art.name,
            "slug": art.slug,
            "category": art.category,
            "status": st,
            "progress": int(art.generation_progress or 0),
            "provider": art.generation_provider or "",
            "input_mode": latest.input_mode if latest else "single",
            "task_id": art.generation_task_id or "",
            "model_path": art.generated_model_path or "",
            "model_format": (art.generated_model_format or "").upper(),
            "has_model_file": has_file,
            "approved": bool(art.generated_model_approved),
            "published": bool(art.generated_model_published),
            "is_ai_generated": bool(art.is_ai_generated),
            "vertex_count": latest.vertex_count if latest and latest.status == "completed" else 0,
            "face_count": latest.face_count if latest and latest.status == "completed" else 0,
            "file_bytes": latest.output_file_bytes if latest and latest.status == "completed" else 0,
            "primary_photo_path": art.primary_photo_path or "",
            "error": art.generation_error or "",
            "created_at": latest.created_at.strftime("%Y-%m-%d %H:%M UTC") if (latest and latest.created_at) else "",
            "updated_at": art.generation_timestamp.strftime("%Y-%m-%d %H:%M UTC") if art.generation_timestamp else "",
            "photo_count": len(art.photos) + (1 if art.primary_photo_path and all(p.image_path != art.primary_photo_path for p in art.photos) else 0),
        }
        if st == "pending":
            buckets["pending"].append(entry)
        elif st == "processing":
            buckets["generating"].append(entry)
        elif st == "draft":
            buckets["draft"].append(entry)
        elif st in {"failed", "rejected"}:
            buckets["failed"].append(entry)
        elif art.has_publishable_ai_model and has_file:
            buckets["published"].append(entry)
        elif st == "completed" and has_file:
            buckets["completed"].append(entry)
    return buckets


def reject_generated_model(artifact: WeaponArtifact, config, reason: str = "") -> None:
    """Reject a staged or published AI model without deleting original weapon photographs."""
    if not artifact.generated_model_path:
        raise AI3DError("No AI-generated 3D model is attached to reject.")

    clean_reason = (reason or "").strip()[:500] or (
        "Rejected during curator review — regenerate or upload a corrected GLB."
    )
    artifact.generation_status = "rejected"
    artifact.generation_error = clean_reason
    artifact.generated_model_approved = False
    artifact.generated_model_published = False
    artifact.generation_timestamp = utcnow()
    if artifact.render_method == "ai_glb":
        artifact.render_method = "local_glb" if artifact.local_model_path else "sketchfab"
    db.session.commit()


def stage_manual_glb_model(
    artifact: WeaponArtifact,
    file_storage,
    config,
    user_id: int | None = None,
) -> ArtifactGenerationJob:
    """Validate and stage a curator-uploaded corrected GLB/GLTF into the review pipeline.

    Never auto-approves or auto-publishes; existing photographs and active public models
    remain untouched until the curator explicitly approves and publishes the replacement.
    """
    if not file_storage or not file_storage.filename:
        raise AI3DError("Choose a .glb or .gltf 3D model file to upload.")

    ext = os.path.splitext(file_storage.filename)[1].lstrip(".").lower()
    if ext not in {"glb", "gltf"}:
        raise AI3DError("Only binary .glb or .gltf 3D model files are allowed.")

    staging_dir = config["GENERATED_MODEL_STAGING_FOLDER"]
    os.makedirs(staging_dir, exist_ok=True)
    job = ArtifactGenerationJob(
        artifact_id=artifact.id,
        provider="manual_upload",
        model_version="curator-corrected",
        status="pending",
        progress=50,
        input_mode="manual",
        geometry_quality="custom",
        enable_pbr=True,
        input_images_json=json.dumps(
            [{"path": artifact.primary_photo_path, "angle": "front"}]
            if artifact.primary_photo_path
            else [],
            ensure_ascii=False,
        ),
        attempts=ArtifactGenerationJob.query.filter_by(artifact_id=artifact.id).count() + 1,
        created_by_user_id=user_id,
    )
    db.session.add(job)
    db.session.flush()

    filename = f"{artifact.slug}_manual_job{job.id}.{ext}"
    staged_path = _safe_join(staging_dir, filename)
    try:
        file_storage.stream.seek(0)
        file_storage.save(staged_path)
        file_bytes, vertex_count, face_count = validate_and_inspect_model_file(staged_path, ext)
    except Exception as exc:
        if os.path.exists(staged_path):
            try:
                os.remove(staged_path)
            except OSError:
                pass
        db.session.rollback()
        if isinstance(exc, AI3DError):
            raise
        raise AI3DError(f"Uploaded 3D model failed validation: {exc}") from exc

    # Capture prior staged file path; remove ONLY after DB commit succeeds
    old_staged_disk = None
    if artifact.generated_model_path and artifact.generated_model_path.startswith("staging/"):
        candidate = _resolve_model_disk_path(artifact.generated_model_path, config)
        if candidate and os.path.isfile(candidate) and os.path.abspath(candidate) != os.path.abspath(staged_path):
            old_staged_disk = candidate

    now = utcnow()
    rel_staged = f"staging/{filename}"
    job.status = "completed"
    job.progress = 100
    job.output_model_path = rel_staged
    job.output_format = ext
    job.output_file_bytes = file_bytes
    job.vertex_count = vertex_count
    job.face_count = face_count
    job.completed_at = now
    job.started_at = now
    job.error_message = ""

    artifact.generated_model_path = rel_staged
    artifact.generated_model_format = ext
    artifact.generation_status = "completed"
    artifact.generation_provider = "manual_upload"
    artifact.generation_task_id = f"manual-job-{job.id}"
    artifact.generation_progress = 100
    artifact.generation_error = ""
    artifact.generation_timestamp = now
    artifact.is_ai_generated = False
    # Always require explicit curator review & approval before public visibility
    artifact.generated_model_approved = False
    artifact.generated_model_published = False
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        if os.path.exists(staged_path):
            try:
                os.remove(staged_path)
            except OSError:
                pass
        raise AI3DError(f"Could not save staged 3D model record: {exc}") from exc

    if old_staged_disk and os.path.isfile(old_staged_disk):
        try:
            os.remove(old_staged_disk)
        except OSError:
            logger.warning("Failed to remove superseded staged file: %s", old_staged_disk)
    return job


def publish_generated_model(artifact: WeaponArtifact, config) -> None:
    if not artifact.generated_model_approved:
        raise AI3DError("Approve the AI-generated 3D model before publishing it to visitors.")
    if not artifact.generated_model_path:
        raise AI3DError("No generated 3D model file is attached to this artifact.")

    src_to_remove = None
    copied_dst = None
    if artifact.generated_model_path.startswith("staging/"):
        filename = artifact.generated_model_path.removeprefix("staging/")
        src = _safe_join(config["GENERATED_MODEL_STAGING_FOLDER"], filename)
        dst_dir = config["GENERATED_MODEL_FOLDER"]
        os.makedirs(dst_dir, exist_ok=True)
        dst = _safe_join(dst_dir, filename)
        if not os.path.isfile(src):
            raise AI3DError("Staged AI model file is missing; please regenerate.")
        shutil.copy2(src, dst)
        copied_dst = dst
        src_to_remove = src
        artifact.generated_model_path = f"generated_models/{filename}"
        latest_job = artifact.generation_jobs[0] if artifact.generation_jobs else None
        if latest_job and latest_job.output_model_path == f"staging/{filename}":
            latest_job.output_model_path = artifact.generated_model_path

    artifact.generated_model_published = True
    artifact.is_ai_generated = artifact.generation_provider != "manual_upload"
    artifact.render_method = "ai_glb"
    if not artifact.model_attribution:
        if artifact.generation_provider == "manual_upload":
            provider_label = "Curator-Uploaded Corrected 3D Model"
            artifact.model_attribution = provider_label
        else:
            provider_label = "Tripo AI" if artifact.generation_provider == "tripo" else "Meshy AI" if artifact.generation_provider == "meshy" else "AI Reconstruction"
            artifact.model_attribution = (
                f"AI-Reconstructed 3D Approximation generated from archival photograph via {provider_label}"
            )
    if not artifact.model_license:
        artifact.model_license = (
            "Museum Curatorial Upload"
            if artifact.generation_provider == "manual_upload"
            else "AI-Generated Asset (Verify Provider Plan Rights)"
        )
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        if copied_dst and os.path.isfile(copied_dst):
            try:
                os.remove(copied_dst)
            except OSError:
                pass
        raise AI3DError(f"Could not commit published 3D model state: {exc}") from exc

    if src_to_remove and os.path.isfile(src_to_remove):
        try:
            os.remove(src_to_remove)
        except OSError:
            logger.warning("Failed to remove staged file after publish: %s", src_to_remove)


def delete_generated_model(artifact: WeaponArtifact, config) -> None:
    disk_path = _resolve_model_disk_path(artifact.generated_model_path, config) if artifact.generated_model_path else None

    artifact.generated_model_path = ""
    artifact.generated_model_format = ""
    artifact.generation_status = "none"
    artifact.generation_provider = ""
    artifact.generation_task_id = ""
    artifact.generation_progress = 0
    artifact.generation_error = ""
    artifact.generation_timestamp = None
    artifact.is_ai_generated = False
    artifact.generated_model_approved = False
    artifact.generated_model_published = False

    if artifact.render_method == "ai_glb":
        if artifact.local_model_path:
            artifact.render_method = "local_glb"
        elif artifact.sketchfab_embed_url:
            artifact.render_method = "sketchfab"
        else:
            artifact.render_method = "none"
    try:
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        raise AI3DError(f"Could not delete generated model record: {exc}") from exc

    if disk_path and os.path.isfile(disk_path):
        try:
            os.remove(disk_path)
        except OSError:
            logger.warning("Failed to remove generated model file: %s", disk_path)


def serialize_generation_status(artifact: WeaponArtifact, preview_url: str = "") -> dict:
    latest = artifact.generation_jobs[0] if artifact.generation_jobs else None
    return {
        "artifact_id": artifact.id,
        "status": artifact.generation_status or "none",
        "progress": int(artifact.generation_progress or 0),
        "provider": artifact.generation_provider or "",
        "task_id": artifact.generation_task_id or "",
        "model_format": artifact.generated_model_format or "",
        "has_model": bool(artifact.generated_model_path),
        "approved": bool(artifact.generated_model_approved),
        "published": bool(artifact.generated_model_published),
        "approved_model_path": artifact.generated_model_path if artifact.has_publishable_ai_model else "",
        "error": artifact.generation_error or "",
        "timestamp": artifact.generation_timestamp.isoformat() if artifact.generation_timestamp else "",
        "updated_at": artifact.updated_at.isoformat() if artifact.updated_at else "",
        "preview_url": preview_url if artifact.generated_model_path else "",
        "file_bytes": latest.output_file_bytes if latest and latest.status == "completed" else 0,
        "vertex_count": latest.vertex_count if latest and latest.status == "completed" else 0,
        "face_count": latest.face_count if latest and latest.status == "completed" else 0,
        "input_mode": latest.input_mode if latest else "single",
    }
