"""Non-destructive, idempotent schema migrations for MARATHA ASTRA.

Adds new columns required for AI Image-to-3D artifact reconstruction to existing
tables without dropping, recreating, or modifying existing rows.
"""

import logging
from sqlalchemy import inspect, text

logger = logging.getLogger(__name__)

# (table_name, column_name, sql_definition_sqlite_and_pg_compatible)
_COLUMN_MIGRATIONS: list[tuple[str, str, str]] = [
    ("weapon_artifacts", "generated_model_path", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "generated_model_format", "VARCHAR(16) NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "generation_status", "VARCHAR(30) NOT NULL DEFAULT 'none'"),
    ("weapon_artifacts", "generation_provider", "VARCHAR(40) NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "generation_task_id", "VARCHAR(160) NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "generation_progress", "INTEGER NOT NULL DEFAULT 0"),
    ("weapon_artifacts", "generation_error", "TEXT NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "generation_timestamp", "DATETIME NULL"),
    ("weapon_artifacts", "is_ai_generated", "BOOLEAN NOT NULL DEFAULT 0"),
    ("weapon_artifacts", "generated_model_approved", "BOOLEAN NOT NULL DEFAULT 0"),
    ("weapon_artifacts", "generated_model_published", "BOOLEAN NOT NULL DEFAULT 0"),
    ("weapon_artifacts", "name_mr", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "subtitle_mr", "VARCHAR(260) NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "short_description_mr", "TEXT NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "historical_description_mr", "TEXT NOT NULL DEFAULT ''"),
    ("weapon_artifacts", "origin_notes_mr", "TEXT NOT NULL DEFAULT ''"),
    ("artifact_photos", "angle_label", "VARCHAR(32) NOT NULL DEFAULT 'other'"),
    ("artifact_generation_jobs", "batch_id", "INTEGER NULL REFERENCES ai3d_bulk_batches(id) ON DELETE SET NULL"),
    ("timeline_events", "latitude", "FLOAT NULL"),
    ("timeline_events", "longitude", "FLOAT NULL"),
    ("timeline_events", "date_display_mr", "VARCHAR(120) NOT NULL DEFAULT ''"),
    ("timeline_events", "title_mr", "VARCHAR(260) NOT NULL DEFAULT ''"),
    ("timeline_events", "summary_mr", "TEXT NOT NULL DEFAULT ''"),
    ("timeline_events", "detailed_description", "TEXT NOT NULL DEFAULT ''"),
    ("timeline_events", "detailed_description_mr", "TEXT NOT NULL DEFAULT ''"),
    ("timeline_events", "location_name_mr", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("timeline_events", "image_path", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("timeline_events", "image_caption", "VARCHAR(280) NOT NULL DEFAULT ''"),
    ("timeline_events", "image_caption_mr", "VARCHAR(280) NOT NULL DEFAULT ''"),
    ("timeline_events", "image_attribution", "VARCHAR(360) NOT NULL DEFAULT ''"),
    ("timeline_events", "image_source_url", "VARCHAR(500) NOT NULL DEFAULT ''"),
    ("historical_periods", "chapter_number", "INTEGER NOT NULL DEFAULT 1"),
    ("historical_periods", "name_mr", "VARCHAR(220) NOT NULL DEFAULT ''"),
    ("historical_periods", "date_range_mr", "VARCHAR(100) NOT NULL DEFAULT ''"),
    ("historical_periods", "summary_mr", "TEXT NOT NULL DEFAULT ''"),
    ("historical_periods", "overview_essay_mr", "TEXT NOT NULL DEFAULT ''"),
    ("historical_periods", "military_doctrine_mr", "TEXT NOT NULL DEFAULT ''"),
    ("historical_periods", "background_image_path", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("historical_periods", "background_caption", "VARCHAR(280) NOT NULL DEFAULT ''"),
    ("historical_periods", "background_caption_mr", "VARCHAR(280) NOT NULL DEFAULT ''"),
    ("historical_periods", "background_attribution", "VARCHAR(360) NOT NULL DEFAULT ''"),
    ("historical_periods", "background_source_url", "VARCHAR(500) NOT NULL DEFAULT ''"),
    ("historical_periods", "is_published", "BOOLEAN NOT NULL DEFAULT 1"),
]


def run_schema_migrations(db) -> list[str]:
    """Ensure all expected columns exist on pre-existing tables. Returns applied migrations."""
    applied: list[str] = []
    engine = db.engine
    dialect = engine.dialect.name
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())

    with engine.begin() as conn:
        for table_name, column_name, col_def in _COLUMN_MIGRATIONS:
            if table_name not in existing_tables:
                continue
            existing_cols = {col["name"] for col in inspector.get_columns(table_name)}
            if column_name in existing_cols:
                continue
            # Adjust boolean default literal for PostgreSQL if ever migrated there.
            sql_def = col_def
            if dialect == "postgresql":
                sql_def = sql_def.replace("BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE")
                sql_def = sql_def.replace("DATETIME NULL", "TIMESTAMP NULL")
            stmt = f"ALTER TABLE {table_name} ADD COLUMN {column_name} {sql_def}"
            conn.execute(text(stmt))
            applied.append(f"{table_name}.{column_name}")
            logger.info("Applied schema migration: %s.%s", table_name, column_name)

    return applied
