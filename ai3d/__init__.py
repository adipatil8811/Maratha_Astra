"""AI Image-to-3D reconstruction subsystem for MARATHA ASTRA."""

from ai3d.providers import (
    AI3DError,
    MeshyV2Provider,
    ProviderTaskResult,
    TripoV3Provider,
    build_provider,
    get_provider_statuses,
)
from ai3d.queue import (
    assess_artifact_readiness,
    cancel_bulk_batch,
    enqueue_bulk_conversion,
    estimate_conversion_cost,
    get_bulk_dashboard_snapshot,
    recover_interrupted_jobs,
)
from ai3d.service import (
    ALLOWED_ANGLE_LABELS,
    approve_and_publish_model,
    approve_generated_model,
    delete_generated_model,
    get_model_management_buckets,
    publish_generated_model,
    reject_generated_model,
    save_generated_as_draft,
    serialize_generation_status,
    stage_manual_glb_model,
    start_generation_job,
    validate_and_inspect_model_file,
)

__all__ = [
    "AI3DError",
    "ALLOWED_ANGLE_LABELS",
    "MeshyV2Provider",
    "ProviderTaskResult",
    "TripoV3Provider",
    "approve_and_publish_model",
    "approve_generated_model",
    "assess_artifact_readiness",
    "build_provider",
    "cancel_bulk_batch",
    "delete_generated_model",
    "enqueue_bulk_conversion",
    "estimate_conversion_cost",
    "get_bulk_dashboard_snapshot",
    "get_model_management_buckets",
    "get_provider_statuses",
    "publish_generated_model",
    "recover_interrupted_jobs",
    "reject_generated_model",
    "save_generated_as_draft",
    "serialize_generation_status",
    "stage_manual_glb_model",
    "start_generation_job",
    "validate_and_inspect_model_file",
]
