from datetime import timedelta
import os
import secrets

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

_PLACEHOLDER_SECRETS = {
    "",
    "change-me-in-production",
    "maratha-astra-museum-dev-key-change-in-prod",
    "secret",
    "dev",
}


def _load_dotenv(path: str) -> None:
    if not os.path.isfile(path):
        return
    with open(path, "r", encoding="utf-8") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                os.environ.setdefault(key, val)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _resolve_secret_key(is_production: bool) -> str:
    env_key = (os.environ.get("SECRET_KEY") or os.environ.get("MARATHA_SECRET_KEY") or "").strip()
    if env_key:
        if is_production and (env_key in _PLACEHOLDER_SECRETS or len(env_key) < 24):
            raise RuntimeError(
                "Production SECRET_KEY/MARATHA_SECRET_KEY must be a unique random string of at least 24 characters."
            )
        return env_key

    if is_production:
        raise RuntimeError(
            "SECRET_KEY (or MARATHA_SECRET_KEY) environment variable must be set in production."
        )

    # Persist a per-instance CSPRNG key in local development so restarts keep sessions valid
    # without embedding any hardcoded secret literal in source code.
    instance_dir = os.path.join(BASE_DIR, "instance")
    os.makedirs(instance_dir, exist_ok=True)
    key_path = os.path.join(instance_dir, ".secret_key")
    if os.path.isfile(key_path):
        with open(key_path, "r", encoding="utf-8") as fh:
            persisted = fh.read().strip()
        if len(persisted) >= 32:
            return persisted

    generated = secrets.token_hex(32)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, generated.encode("utf-8"))
    finally:
        os.close(fd)
    return generated


def _normalize_database_uri(raw_uri: str | None) -> str:
    default_path = os.path.join(BASE_DIR, "instance", "maratha_astra.db")
    uri = (raw_uri or "").strip()
    if not uri:
        return f"sqlite:///{default_path}"
    # Render / legacy Heroku URIs may start with postgres:// which SQLAlchemy 2.x rejects.
    if uri.startswith("postgres://"):
        return "postgresql://" + uri[len("postgres://"):]
    # Flask-SQLAlchemy resolves relative sqlite:/// URIs inside instance_path;
    # rewrite sqlite:///instance/<name> so it never creates instance/instance/<name>.
    if uri.startswith("sqlite:///") and not uri.startswith("sqlite:////") and uri != "sqlite:///:memory:":
        rel_part = uri[len("sqlite:///"):].lstrip("/")
        if rel_part.startswith("instance/"):
            return f"sqlite:///{os.path.join(BASE_DIR, rel_part)}"
    return uri


def _parse_trusted_hosts(raw_hosts: str | None) -> list[str]:
    if not raw_hosts:
        return []
    return [h.strip() for h in raw_hosts.split(",") if h.strip()]


_load_dotenv(os.path.join(BASE_DIR, ".env"))

_IS_PRODUCTION = (
    os.environ.get("MARATHA_ENV", os.environ.get("FLASK_ENV", "")).strip().lower() == "production"
)
_DB_URI = _normalize_database_uri(os.environ.get("DATABASE_URL"))


class Config:
    IS_PRODUCTION = _IS_PRODUCTION
    DEBUG = _env_bool("FLASK_DEBUG", False) and not _IS_PRODUCTION
    TESTING = False

    SECRET_KEY = _resolve_secret_key(_IS_PRODUCTION)

    # Host-header validation (set comma-separated hosts in prod, e.g. marathaastra.in,www.marathaastra.in)
    TRUSTED_HOSTS = _parse_trusted_hosts(os.environ.get("TRUSTED_HOSTS"))
    # Reverse-proxy hop count: 1 for Render directly, 2 behind Cloudflare + Render.
    PROXY_FIX_HOPS = max(0, min(4, int(os.environ.get("PROXY_FIX_HOPS", "1"))))

    SQLALCHEMY_DATABASE_URI = _DB_URI
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = (
        {"connect_args": {"timeout": 15}}
        if _DB_URI.startswith("sqlite")
        else {
            "pool_pre_ping": True,
            "pool_recycle": 300,
        }
    )

    MAX_CONTENT_LENGTH = 64 * 1024 * 1024  # 64 MB for local GLB/GLTF models & high-res photos
    SEND_FILE_MAX_AGE_DEFAULT = 86400  # Cache static assets for 24 hours

    # Session & Cookie Hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env_bool("SESSION_COOKIE_SECURE", _IS_PRODUCTION)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    PREFERRED_URL_SCHEME = os.environ.get("PREFERRED_URL_SCHEME", "https" if _IS_PRODUCTION else "http")
    WTF_CSRF_TIME_LIMIT = 3600

    UPLOAD_ROOT = os.path.join(BASE_DIR, "static", "uploads")
    MODEL_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "models")
    PHOTO_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "photos")
    HERITAGE_UPLOAD_FOLDER = os.path.join(UPLOAD_ROOT, "heritage")

    # Separate storage for AI-reconstructed 3D assets:
    # - Staging (unapproved/unpublished) kept outside /static/ for strict auth isolation.
    # - Published models placed in static/generated_models/ with long browser cache headers.
    GENERATED_MODEL_FOLDER = os.path.join(BASE_DIR, "static", "generated_models")
    GENERATED_MODEL_STAGING_FOLDER = os.path.join(BASE_DIR, "instance", "generated_models_staging")

    ALLOWED_MODEL_EXTENSIONS = {"glb", "gltf"}
    ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}

    # AI Image-to-3D Provider Configuration (Server-Side Only)
    AI_3D_PROVIDER = os.environ.get("AI_3D_PROVIDER", "tripo").strip().lower()
    TRIPO_API_KEY = os.environ.get("TRIPO_API_KEY", "").strip()
    TRIPO_API_BASE_URL = os.environ.get("TRIPO_API_BASE_URL", "https://openapi.tripo3d.ai/v3").rstrip("/")
    TRIPO_MODEL_VERSION = os.environ.get("TRIPO_MODEL_VERSION", "v3.1-20260211").strip()

    MESHY_API_KEY = os.environ.get("MESHY_API_KEY", "").strip()
    MESHY_API_BASE_URL = os.environ.get("MESHY_API_BASE_URL", "https://api.meshy.ai/openapi/v2").rstrip("/")
    MESHY_MODEL_VERSION = os.environ.get("MESHY_MODEL_VERSION", "meshy-7.5").strip()

    AI_3D_POLL_INTERVAL_SECONDS = float(os.environ.get("AI_3D_POLL_INTERVAL_SECONDS", "3"))
    AI_3D_JOB_TIMEOUT_SECONDS = int(os.environ.get("AI_3D_JOB_TIMEOUT_SECONDS", "420"))
    AI_3D_HTTP_TIMEOUT_SECONDS = int(os.environ.get("AI_3D_HTTP_TIMEOUT_SECONDS", "60"))
    AI_3D_MAX_MODEL_BYTES = int(os.environ.get("AI_3D_MAX_MODEL_BYTES", str(64 * 1024 * 1024)))
    AI_3D_MAX_IMAGE_BYTES = int(os.environ.get("AI_3D_MAX_IMAGE_BYTES", str(20 * 1024 * 1024)))
    AI_3D_RATE_LIMIT_PER_10MIN = int(os.environ.get("AI_3D_RATE_LIMIT_PER_10MIN", "10"))
    AI_3D_QUEUE_CONCURRENCY = max(1, min(4, int(os.environ.get("AI_3D_QUEUE_CONCURRENCY", "2"))))
    AI_3D_MIN_SUBMIT_INTERVAL_SECONDS = max(
        0.0, float(os.environ.get("AI_3D_MIN_SUBMIT_INTERVAL_SECONDS", "1.5"))
    )
    AI_3D_ALLOWED_DOWNLOAD_HOSTS = {
        "tripo3d.ai",
        "tripo3d.com",
        "meshy.ai",
        "amazonaws.com",
        "cloudfront.net",
        "r2.cloudflarestorage.com",
        "storage.googleapis.com",
    }

    DEFAULT_ADMIN_USERNAME = os.environ.get("MARATHA_ADMIN_USER", "admin")
    DEFAULT_ADMIN_PASSWORD = os.environ.get("MARATHA_ADMIN_PASSWORD", "")
    RESET_ADMIN_PASSWORD = _env_bool("MARATHA_RESET_ADMIN_PASSWORD", False)

    # Login brute-force protection & proxy limits
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", "8"))
    LOGIN_LOCKOUT_SECONDS = int(os.environ.get("LOGIN_LOCKOUT_SECONDS", "900"))
    TILE_MAX_BYTES = 2 * 1024 * 1024
    TILE_CACHE_MAX_FILES = int(os.environ.get("TILE_CACHE_MAX_FILES", "2000"))

    CARTO_API_KEY = os.environ.get("CARTO_API_KEY", "")
    SITE_CANONICAL_ORIGIN = os.environ.get("SITE_CANONICAL_ORIGIN", "").rstrip("/")
