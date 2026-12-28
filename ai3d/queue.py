"""Smart readiness audit, cost estimation, and rate-limited bulk conversion queue."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import threading
import time
from PIL import Image, UnidentifiedImageError

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

from ai3d.providers import AI3DError, build_provider
from ai3d.service import (
    _JOB_START_LOCK,
    _resolve_input_image_path,
    _resolve_model_disk_path,
    collect_artifact_input_images,
    execute_generation_job,
)
from models import AI3DBulkBatch, ArtifactGenerationJob, WeaponArtifact, db, utcnow

logger = logging.getLogger(__name__)

_ACTIVE_JOB_STATUSES = {"pending", "processing"}
_ACTIVE_BATCH_STATUSES = {"queued", "running"}
_QUEUE_LOCK = threading.Lock()
_LAST_SUBMIT_LOCK = threading.Lock()
_LAST_SUBMIT_TS = 0.0

_VALID_PIL_FORMATS = {"PNG", "JPEG", "WEBP"}


def estimate_conversion_cost(
    provider_name: str,
    count: int,
    geometry_quality: str = "standard",
    enable_pbr: bool = True,
) -> dict:
    """Return transparent approximate API credit and USD estimates per verified pricing docs."""
    name = (provider_name or "tripo").strip().lower()
    n = max(0, int(count or 0))
    if name == "meshy":
        credits_each = 25 if geometry_quality == "detailed" else 20
        total_credits = credits_each * n
        return {
            "provider": "meshy",
            "provider_label": "Meshy AI (API v2)",
            "count": n,
            "credits_per_model": credits_each,
            "total_credits": total_credits,
            "estimated_usd_low": None,
            "estimated_usd_high": None,
            "display_estimate": (
                f"~{total_credits} Meshy credits ({credits_each}/model; requires Pro+ plan credits; failed tasks auto-refund)"
            ),
        }

    # Tripo AI API v3 (~$0.01/credit typical API rate; 15 std / 30 detailed + ~10 PBR)
    base_credits = 30 if geometry_quality == "detailed" else 15
    pbr_credits = 10 if enable_pbr else 0
    credits_each = base_credits + pbr_credits
    total_credits = credits_each * n
    usd_total = round(total_credits * 0.01, 2)
    return {
        "provider": "tripo",
        "provider_label": "Tripo AI (API v3)",
        "count": n,
        "credits_per_model": credits_each,
        "total_credits": total_credits,
        "estimated_usd_low": usd_total,
        "estimated_usd_high": round(usd_total * 1.25, 2),
        "display_estimate": (
            f"~{total_credits} Tripo credits (~${usd_total:.2f} USD est., {credits_each} credits/model; verify live rates in Tripo console)"
        ),
    }


def _has_valid_generated_model(artifact: WeaponArtifact, config) -> bool:
    if artifact.generation_status not in {"completed", "draft"} or not artifact.generated_model_path:
        return False
    disk_path = _resolve_model_disk_path(artifact.generated_model_path, config)
    return bool(disk_path and os.path.isfile(disk_path) and os.path.getsize(disk_path) > 12)


def assess_artifact_readiness(artifact: WeaponArtifact, app) -> dict:
    """Inspect an artifact's existing photograph and AI 3D state before conversion."""
    config = app.config
    has_valid_ai = _has_valid_generated_model(artifact, config)
    max_img_bytes = int(config.get("AI_3D_MAX_IMAGE_BYTES", 20 * 1024 * 1024))

    primary_rel = (artifact.primary_photo_path or "").strip()
    if not primary_rel and artifact.photos:
        primary_rel = (artifact.photos[0].image_path or "").strip()

    img_dims = ""
    img_bytes = 0
    img_error = ""
    img_warning = ""
    img_valid = False

    if not primary_rel:
        img_error = "No artifact photograph uploaded yet."
    else:
        abs_path = _resolve_input_image_path(primary_rel, app)
        if not abs_path:
            img_error = f"Referenced photograph file is missing on disk ({primary_rel})."
        else:
            img_bytes = os.path.getsize(abs_path)
            if img_bytes == 0:
                img_error = "Referenced photograph file is empty (0 bytes)."
            elif img_bytes > max_img_bytes:
                img_error = f"Photograph exceeds maximum allowed size ({max_img_bytes // (1024 * 1024)} MB)."
            else:
                try:
                    with Image.open(abs_path) as im:
                        fmt = (im.format or "").upper()
                        w, h = im.size
                        im.verify()
                    if fmt not in _VALID_PIL_FORMATS:
                        img_error = f"Unsupported image format '{fmt or 'unknown'}'. Use PNG, JPEG, or WebP."
                    else:
                        img_dims = f"{w}×{h}"
                        img_valid = True
                        if min(w, h) < 300:
                            img_warning = f"Low resolution ({img_dims} px) — sharper photo recommended for blade/hilt detail."
                        elif img_bytes < 10 * 1024:
                            img_warning = f"Very small file ({img_bytes / 1024:.1f} KB) — detail may be soft."
                except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
                    img_error = f"Photograph is unreadable or corrupted ({exc})."

    # Determine canonical readiness state
    if artifact.generation_status in {"pending", "processing"}:
        state = artifact.generation_status
        eligible = False
        reason = "Conversion job already active."
    elif has_valid_ai:
        state = "already_converted"
        eligible = False
        reason = "Valid AI-generated 3D model already exists (regenerate explicitly if desired)."
    elif artifact.generation_status in {"failed", "rejected"} and img_valid:
        state = "failed"
        eligible = True
        reason = artifact.generation_error or "Previous model rejected or failed — ready to regenerate."
    elif not primary_rel:
        state = "missing_image"
        eligible = False
        reason = img_error
    elif not img_valid:
        state = "invalid_image"
        eligible = False
        reason = img_error
    else:
        state = "ready"
        eligible = True
        reason = "Photograph validated — ready for AI 3D reconstruction."

    return {
        "artifact_id": artifact.id,
        "name": artifact.name,
        "slug": artifact.slug,
        "category": artifact.category,
        "state": state,
        "eligible": eligible,
        "image_path": primary_rel,
        "image_dims": img_dims,
        "image_size_bytes": img_bytes,
        "image_valid": img_valid,
        "low_res": bool(img_warning),
        "reason": reason,
        "warning": img_warning,
        "has_valid_ai_model": has_valid_ai,
        "ai_status": artifact.generation_status or "none",
        "ai_progress": int(artifact.generation_progress or 0),
        "ai_provider": artifact.generation_provider or "",
        "ai_format": artifact.generated_model_format or "",
        "approved": bool(artifact.generated_model_approved),
        "published": bool(artifact.generated_model_published),
        "existing_source": (
            "ai_glb" if artifact.has_publishable_ai_model
            else "local_glb" if artifact.local_model_path
            else "sketchfab" if artifact.sketchfab_embed_url
            else "none"
        ),
        "photo_count": len(artifact.photos) + (1 if artifact.primary_photo_path and all(p.image_path != artifact.primary_photo_path for p in artifact.photos) else 0),
        "error": artifact.generation_error or "",
    }


def get_bulk_dashboard_snapshot(
    app,
    provider_name: str | None = None,
    geometry_quality: str = "standard",
    enable_pbr: bool = True,
) -> dict:
    """Build complete dashboard metrics, per-artifact readiness rows, batch status, and cost preview."""
    artifacts = WeaponArtifact.query.order_by(WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()).all()
    rows = [assess_artifact_readiness(a, app) for a in artifacts]

    counts = {
        "total": len(rows),
        "already_converted": sum(1 for r in rows if r["state"] == "already_converted"),
        "pending": sum(1 for r in rows if r["state"] == "pending"),
        "processing": sum(1 for r in rows if r["state"] == "processing"),
        "failed": sum(1 for r in rows if r["state"] == "failed"),
        "ready": sum(1 for r in rows if r["state"] == "ready"),
        "missing_image": sum(1 for r in rows if r["state"] == "missing_image"),
        "invalid_image": sum(1 for r in rows if r["state"] == "invalid_image"),
        "approved": sum(1 for r in rows if r["approved"] and r["has_valid_ai_model"]),
        "published": sum(1 for r in rows if r["published"] and r["has_valid_ai_model"]),
        "low_res_warnings": sum(1 for r in rows if r["low_res"]),
        "eligible_total": sum(1 for r in rows if r["eligible"]),
    }

    active_batch = AI3DBulkBatch.query.filter(
        AI3DBulkBatch.status.in_(_ACTIVE_BATCH_STATUSES)
    ).order_by(AI3DBulkBatch.id.desc()).first()
    latest_batch = active_batch or AI3DBulkBatch.query.order_by(AI3DBulkBatch.id.desc()).first()

    batch_info = None
    if latest_batch:
        done_count = latest_batch.completed_items + latest_batch.failed_items + latest_batch.cancelled_items
        pct = int(round((done_count / latest_batch.total_items) * 100)) if latest_batch.total_items else 100
        batch_info = {
            "id": latest_batch.id,
            "provider": latest_batch.provider,
            "geometry_quality": latest_batch.geometry_quality,
            "enable_pbr": bool(latest_batch.enable_pbr),
            "status": latest_batch.status,
            "total_items": latest_batch.total_items,
            "completed_items": latest_batch.completed_items,
            "failed_items": latest_batch.failed_items,
            "skipped_items": latest_batch.skipped_items,
            "cancelled_items": latest_batch.cancelled_items,
            "progress_pct": max(0, min(100, pct)),
            "concurrency_limit": latest_batch.concurrency_limit,
            "estimated_credits": latest_batch.estimated_credits,
            "estimated_cost_note": latest_batch.estimated_cost_note,
            "created_at": latest_batch.created_at.strftime("%Y-%m-%d %H:%M UTC") if latest_batch.created_at else "",
        }

    chosen_provider = (provider_name or app.config.get("AI_3D_PROVIDER") or "tripo").strip().lower()
    estimate_all = estimate_conversion_cost(
        chosen_provider,
        counts["eligible_total"],
        geometry_quality=geometry_quality,
        enable_pbr=enable_pbr,
    )
    estimate_failed = estimate_conversion_cost(
        chosen_provider,
        counts["failed"],
        geometry_quality=geometry_quality,
        enable_pbr=enable_pbr,
    )

    return {
        "counts": counts,
        "rows": rows,
        "latest_batch": batch_info,
        "estimate_all": estimate_all,
        "estimate_failed": estimate_failed,
        "has_active_batch": active_batch is not None,
    }


def _pace_provider_submit(min_interval: float) -> None:
    """Enforce minimum spacing between provider job submissions across queue threads."""
    global _LAST_SUBMIT_TS
    if min_interval <= 0:
        return
    with _LAST_SUBMIT_LOCK:
        now = time.monotonic()
        wait = (_LAST_SUBMIT_TS + min_interval) - now
        if wait > 0:
            time.sleep(wait)
        _LAST_SUBMIT_TS = time.monotonic()


def enqueue_bulk_conversion(
    app,
    artifact_ids: list[int] | None,
    provider_name: str | None = None,
    input_mode: str = "single",
    geometry_quality: str = "standard",
    enable_pbr: bool = True,
    user_id: int | None = None,
    allow_regenerate: bool = False,
    retry_failed_only: bool = False,
    spawn_thread: bool = True,
) -> tuple[AI3DBulkBatch, list[int], list[dict]]:
    """Queue validated artifacts for rate-limited background AI 3D conversion.

    Returns (batch, queued_job_ids, skipped_reasons).
    """
    provider = build_provider(provider_name or app.config["AI_3D_PROVIDER"], app.config)
    if not provider.api_key:
        raise AI3DError(
            f"{provider.label} is not configured. Add its API key to your server .env before starting conversion."
        )

    mode = "multiview" if input_mode == "multiview" else "single"
    quality = "detailed" if geometry_quality == "detailed" else "standard"
    concurrency = max(1, min(4, int(app.config.get("AI_3D_QUEUE_CONCURRENCY", 2))))
    max_img_bytes = int(app.config.get("AI_3D_MAX_IMAGE_BYTES", 20 * 1024 * 1024))

    with _QUEUE_LOCK, _JOB_START_LOCK:
        if artifact_ids is not None:
            targets = WeaponArtifact.query.filter(WeaponArtifact.id.in_(artifact_ids)).order_by(WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()).all()
        else:
            targets = WeaponArtifact.query.order_by(WeaponArtifact.display_order.asc(), WeaponArtifact.id.asc()).all()

        to_queue: list[tuple[WeaponArtifact, list[dict], str]] = []
        skipped: list[dict] = []

        for art in targets:
            info = assess_artifact_readiness(art, app)
            if retry_failed_only and info["state"] != "failed":
                skipped.append({"id": art.id, "name": art.name, "reason": f"Not failed ({info['state']})"})
                continue
            if info["state"] in _ACTIVE_JOB_STATUSES:
                skipped.append({"id": art.id, "name": art.name, "reason": "Already pending/processing"})
                continue
            if info["state"] == "already_converted" and not allow_regenerate:
                skipped.append({"id": art.id, "name": art.name, "reason": "Already has valid AI 3D model"})
                continue
            if info["state"] in {"missing_image", "invalid_image"}:
                skipped.append({"id": art.id, "name": art.name, "reason": info["reason"]})
                continue

            try:
                imgs = collect_artifact_input_images(art, app, mode, max_img_bytes)
            except AI3DError as exc:
                skipped.append({"id": art.id, "name": art.name, "reason": str(exc)})
                continue
            effective_mode = "multiview" if (mode == "multiview" and len(imgs) >= 2) else "single"
            to_queue.append((art, imgs, effective_mode))

        if not to_queue:
            raise AI3DError("No eligible artifacts found to convert (check missing/invalid images or already converted models).")

        estimate = estimate_conversion_cost(
            provider.name,
            len(to_queue),
            geometry_quality=quality,
            enable_pbr=enable_pbr,
        )
        batch = AI3DBulkBatch(
            provider=provider.name,
            input_mode=mode,
            geometry_quality=quality,
            enable_pbr=bool(enable_pbr),
            allow_regenerate=bool(allow_regenerate),
            concurrency_limit=concurrency,
            status="queued",
            total_items=len(to_queue),
            skipped_items=len(skipped),
            estimated_credits=estimate["total_credits"],
            estimated_cost_note=estimate["display_estimate"],
            created_by_user_id=user_id,
        )
        db.session.add(batch)
        db.session.flush()

        queued_pairs: list[tuple[int, int]] = []
        for art, imgs, effective_mode in to_queue:
            attempts = ArtifactGenerationJob.query.filter_by(artifact_id=art.id).count() + 1
            job = ArtifactGenerationJob(
                artifact_id=art.id,
                batch_id=batch.id,
                provider=provider.name,
                model_version=provider.model_version,
                status="pending",
                progress=5,
                input_mode=effective_mode,
                geometry_quality=quality,
                enable_pbr=bool(enable_pbr),
                input_images_json=json.dumps(
                    [{"path": i["rel_path"], "angle": i["angle"]} for i in imgs],
                    ensure_ascii=False,
                ),
                attempts=attempts,
                created_by_user_id=user_id,
            )
            db.session.add(job)
            db.session.flush()
            art.generation_status = "pending"
            art.generation_provider = provider.name
            art.generation_progress = 5
            art.generation_error = ""
            art.generation_timestamp = utcnow()
            queued_pairs.append((job.id, art.id))

        db.session.commit()
        batch_id = batch.id

    if spawn_thread:
        dispatcher = threading.Thread(
            target=_run_bulk_batch,
            args=(app, batch_id, queued_pairs, concurrency),
            name=f"ai3d-batch-{batch_id}",
            daemon=True,
        )
        dispatcher.start()

    return batch, [jid for jid, _ in queued_pairs], skipped


def _run_bulk_batch(app, batch_id: int, job_pairs: list[tuple[int, int]], concurrency: int) -> None:
    """Process batch jobs through a bounded ThreadPoolExecutor respecting provider rate limits."""
    min_interval = max(0.0, float(app.config.get("AI_3D_MIN_SUBMIT_INTERVAL_SECONDS", 1.5)))
    with app.app_context():
        batch = db.session.get(AI3DBulkBatch, batch_id)
        if not batch:
            return
        if batch.status != "cancelled":
            batch.status = "running"
            batch.started_at = utcnow()
            db.session.commit()

    def _run_one(job_id: int, artifact_id: int) -> str:
        return execute_generation_job(
            app,
            job_id,
            artifact_id,
            submit_pace_fn=lambda: _pace_provider_submit(min_interval),
        )

    completed = 0
    failed = 0
    cancelled = 0

    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix=f"ai3d-b{batch_id}") as pool:
        futures = [pool.submit(_run_one, jid, aid) for jid, aid in job_pairs]
        for fut in as_completed(futures):
            try:
                outcome = fut.result()
            except Exception:
                outcome = "failed"
            if outcome == "completed":
                completed += 1
            elif outcome == "cancelled":
                cancelled += 1
            else:
                failed += 1
            with app.app_context():
                b = db.session.get(AI3DBulkBatch, batch_id)
                if b:
                    b.completed_items = completed
                    b.failed_items = failed
                    b.cancelled_items = cancelled
                    db.session.commit()

    with app.app_context():
        b = db.session.get(AI3DBulkBatch, batch_id)
        if b:
            b.completed_items = completed
            b.failed_items = failed
            b.cancelled_items = cancelled
            b.completed_at = utcnow()
            if b.status == "cancelled" or (cancelled > 0 and completed == 0 and failed == 0):
                b.status = "cancelled"
            elif failed > 0:
                b.status = "completed_with_errors"
            else:
                b.status = "completed"
            db.session.commit()
            logger.info(
                "AI 3D bulk batch #%s finished (%s): %s completed, %s failed, %s cancelled.",
                b.id,
                b.status,
                completed,
                failed,
                cancelled,
            )


def cancel_bulk_batch(batch_id: int) -> int:
    """Cancel still-pending jobs in a batch without losing completed models or breaking in-flight calls."""
    with _QUEUE_LOCK:
        batch = db.session.get(AI3DBulkBatch, batch_id)
        if not batch:
            raise AI3DError("Bulk conversion batch not found.")

        pending_jobs = ArtifactGenerationJob.query.filter_by(batch_id=batch.id, status="pending").all()
        cancelled_count = 0
        for job in pending_jobs:
            job.status = "cancelled"
            job.error_message = "Cancelled by curator before submission."
            job.completed_at = utcnow()
            art = db.session.get(WeaponArtifact, job.artifact_id)
            if art and art.generation_status == "pending":
                art.generation_status = "completed" if art.has_publishable_ai_model else ("failed" if art.generation_error else "none")
                art.generation_progress = 100 if art.has_publishable_ai_model else 0
            cancelled_count += 1

        batch.status = "cancelled"
        batch.cancelled_items = (batch.cancelled_items or 0) + cancelled_count
        db.session.commit()
        return cancelled_count


def _job_timestamp_utc(job: ArtifactGenerationJob) -> datetime:
    ts = job.started_at or job.created_at or utcnow()
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def recover_interrupted_jobs(app) -> int:
    """Mark orphaned pending/processing jobs safely across single- or multi-worker deployments.

    When multiple worker processes share the database, an advisory file lock ensures a newly
    starting worker never cancels another live worker's active job; only stale jobs past
    (AI_3D_JOB_TIMEOUT_SECONDS + 120s) are recovered while sibling workers are alive.
    """
    recovered = 0
    is_sole_worker = True
    lock_fh = None
    if fcntl is not None and not app.config.get("TESTING"):
        os.makedirs(app.instance_path, exist_ok=True)
        lock_path = os.path.join(app.instance_path, ".ai3d_worker.lock")
        try:
            lock_fh = open(lock_path, "a+")
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                is_sole_worker = True
            except BlockingIOError:
                is_sole_worker = False
            # Keep a shared lock held for the lifetime of this worker process.
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_SH)
            app.extensions["ai3d_worker_lock_fh"] = lock_fh
        except OSError:
            is_sole_worker = False
            if lock_fh:
                try:
                    lock_fh.close()
                except OSError:
                    pass

    stale_cutoff = utcnow() - timedelta(
        seconds=max(120, int(app.config.get("AI_3D_JOB_TIMEOUT_SECONDS", 420)) + 120)
    )
    msg = "Job interrupted by server restart — click Retry to run again."

    with _QUEUE_LOCK, app.app_context():
        orphans = ArtifactGenerationJob.query.filter(
            ArtifactGenerationJob.status.in_(_ACTIVE_JOB_STATUSES)
        ).all()
        for job in orphans:
            if not is_sole_worker and _job_timestamp_utc(job) > stale_cutoff:
                continue
            job.status = "failed"
            job.error_message = msg
            job.completed_at = utcnow()
            art = db.session.get(WeaponArtifact, job.artifact_id)
            if art and art.generation_status in _ACTIVE_JOB_STATUSES:
                art.generation_status = "failed"
                art.generation_error = msg
                art.generation_progress = 0
            recovered += 1

        if is_sole_worker:
            active_batches = AI3DBulkBatch.query.filter(
                AI3DBulkBatch.status.in_(_ACTIVE_BATCH_STATUSES)
            ).all()
            for b in active_batches:
                b.status = "completed_with_errors"
                b.completed_at = utcnow()
            touched_batches = bool(active_batches)
        else:
            touched_batches = False

        if recovered or touched_batches:
            db.session.commit()
            logger.info("Recovered %s interrupted AI 3D jobs after startup (sole_worker=%s).", recovered, is_sole_worker)
    return recovered
