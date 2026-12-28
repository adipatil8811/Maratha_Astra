from datetime import datetime, timezone
import logging
import mimetypes
import os
from flask import Flask, g, jsonify, render_template, request, session
from flask_login import LoginManager
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.exceptions import SecurityError
from werkzeug.middleware.proxy_fix import ProxyFix

from ai3d import recover_interrupted_jobs
from config import Config
from heritage_seed import seed_heritage_database
from i18n import (
    SUPPORTED_LANGUAGES,
    detect_request_lang,
    get_current_lang,
    get_js_bundle,
    loc,
    normalize_lang,
    t,
    t_val,
)
from migrations import run_schema_migrations
from models import AdminUser, db
from routes import admin_bp, public_bp
from routes.admin import register_admin_routes
from routes.public import register_public_routes
from security import InMemoryRateLimiter, sanitize_external_url
from seed_data import seed_database

# Ensure browsers receive standard MIME types for 3D glTF assets.
mimetypes.add_type("model/gltf-binary", ".glb")
mimetypes.add_type("model/gltf+json", ".gltf")

logger = logging.getLogger(__name__)

csrf = CSRFProtect()
login_manager = LoginManager()
login_manager.login_view = "admin.login"
login_manager.login_message = "Please sign in with curator credentials to access the Admin Studio."
login_manager.login_message_category = "info"
login_manager.session_protection = "strong"

_routes_registered = False


@event.listens_for(Engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record):
    """Enforce foreign-key cascades and busy timeout on SQLite connections."""
    module_name = type(dbapi_connection).__module__
    if "sqlite3" in module_name:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()


@login_manager.user_loader
def load_user(user_id):
    try:
        parsed_id = int(user_id)
    except (ValueError, TypeError):
        return None
    return db.session.get(AdminUser, parsed_id)


def _compute_asset_version(static_folder: str) -> str:
    """Compute a lightweight version stamp from CSS/JS mtimes for cache busting."""
    latest = 0
    for sub in ("css", "js"):
        folder = os.path.join(static_folder, sub)
        if not os.path.isdir(folder):
            continue
        for fname in os.listdir(folder):
            if fname.endswith((".css", ".js")):
                try:
                    mtime = int(os.path.getmtime(os.path.join(folder, fname)))
                    if mtime > latest:
                        latest = mtime
                except OSError:
                    continue
    return str(latest or 1)


def _cutout_for(static_folder: str, photo_path: str | None) -> str:
    """Return the background-free version of an artifact photo, if one exists."""
    if not photo_path or not photo_path.startswith("images/artifacts/"):
        return ""
    name = os.path.splitext(os.path.basename(photo_path))[0]
    rel = f"images/cutouts/{name}.webp"
    return rel if os.path.isfile(os.path.join(static_folder, rel)) else ""


def _render_error(code: int, title: str, message: str):
    if request.path.startswith("/api/"):
        return jsonify({"error": title, "status": code, "message": message}), code
    return (
        render_template(
            "error.html",
            error_code=code,
            error_title=title,
            error_message=message,
        ),
        code,
    )


def create_app(test_config: dict | None = None) -> Flask:
    global _routes_registered
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    if app.config.get("IS_PRODUCTION") and not app.config.get("TESTING"):
        # Trust configured reverse-proxy hops (1 = Render; 2 = Cloudflare + Render) for HTTPS & client IP.
        hops = max(1, int(app.config.get("PROXY_FIX_HOPS", 1)))
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    trusted_hosts = app.config.get("TRUSTED_HOSTS") or []
    if trusted_hosts and not app.config.get("TESTING"):
        app.config["TRUSTED_HOSTS"] = list(trusted_hosts)

    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["MODEL_UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["PHOTO_UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["HERITAGE_UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["GENERATED_MODEL_FOLDER"], exist_ok=True)
    os.makedirs(app.config["GENERATED_MODEL_STAGING_FOLDER"], exist_ok=True)

    # Per-app rate limiters (isolated across tests; single-process in-memory).
    app.extensions["login_limiter"] = InMemoryRateLimiter()
    app.extensions["search_limiter"] = InMemoryRateLimiter()
    app.extensions["tile_limiter"] = InMemoryRateLimiter()
    app.extensions["ai3d_limiter"] = InMemoryRateLimiter()

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    if not _routes_registered:
        register_public_routes(public_bp)
        register_admin_routes(admin_bp)
        _routes_registered = True

    app.register_blueprint(public_bp)
    app.register_blueprint(admin_bp)

    asset_version = _compute_asset_version(app.static_folder or "")

    app.jinja_env.filters["safe_url"] = sanitize_external_url
    app.jinja_env.globals["t"] = t
    app.jinja_env.globals["t_val"] = t_val
    app.jinja_env.globals["loc"] = loc
    app.jinja_env.globals["cutout_for"] = lambda path: _cutout_for(app.static_folder or "", path)

    @app.before_request
    def guard_small_endpoint_payloads():
        # Enforce tighter body limits on lightweight auth/preference endpoints
        # without restricting the 64 MB limit needed for admin GLB uploads.
        if request.method == "POST" and request.path in {"/api/language", "/admin/login"}:
            cl = request.content_length
            if cl is not None and cl > 64 * 1024:
                return _render_error(413, t("error.413_title"), t("error.413_msg"))

    @app.before_request
    def set_request_language():
        lang = detect_request_lang()
        g.lang = lang
        if request.args.get("lang") in SUPPORTED_LANGUAGES:
            session["lang"] = lang

    @app.route("/api/language", methods=["POST"])
    def set_language_api():
        payload = request.get_json(silent=True) or {}
        raw = payload.get("lang") or request.form.get("lang") or "en"
        lang = normalize_lang(raw)
        session["lang"] = lang
        g.lang = lang
        resp = jsonify({"ok": True, "lang": lang})
        resp.set_cookie(
            "ma_lang",
            lang,
            max_age=31536000,
            samesite="Lax",
            httponly=False,
            secure=bool(app.config.get("SESSION_COOKIE_SECURE", False)),
        )
        return resp

    @app.context_processor
    def inject_museum_globals():
        canonical_origin = (app.config.get("SITE_CANONICAL_ORIGIN") or "").rstrip("/")
        if not canonical_origin:
            try:
                canonical_origin = request.url_root.rstrip("/") if request else ""
            except SecurityError:
                canonical_origin = ""
        active_lang = get_current_lang()
        return {
            "museum_title": t("brand.title", lang=active_lang),
            "museum_tagline": t("brand.tagline", lang=active_lang),
            "current_year": datetime.now(timezone.utc).year,
            "asset_version": asset_version,
            "canonical_origin": canonical_origin,
            "current_lang": active_lang,
            "t": t,
            "t_val": t_val,
            "loc": loc,
            "js_i18n": get_js_bundle(active_lang),
        }

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "; ".join([
                "default-src 'self'",
                "script-src 'self'",
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
                "font-src 'self' https://fonts.gstatic.com",
                "img-src 'self' data: blob:",
                "frame-src https://sketchfab.com",
                "connect-src 'self' blob:",
                "worker-src 'self' blob:",
                "object-src 'none'",
                "base-uri 'self'",
                "form-action 'self'",
                "frame-ancestors 'self'",
            ]),
        )

        if request.is_secure or (
            app.config.get("IS_PRODUCTION") and app.config.get("PREFERRED_URL_SCHEME") == "https"
        ):
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )

        if request.path.startswith("/admin"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        elif request.path.startswith("/api/"):
            response.headers.setdefault("X-Robots-Tag", "noindex")
        elif request.path.startswith("/static/") and not request.path.startswith("/static/uploads/"):
            response.headers.setdefault("Cache-Control", "public, max-age=604800")

        return response

    @app.errorhandler(SecurityError)
    def handle_security_error(_exc):
        return (
            "Bad Request: untrusted host header.",
            400,
            {"Content-Type": "text/plain; charset=utf-8"},
        )

    @app.errorhandler(CSRFError)
    def handle_csrf_error(exc):
        return _render_error(400, t("error.csrf_title"), t("error.csrf_msg"))

    @app.errorhandler(400)
    def handle_400(_exc):
        return _render_error(400, t("error.400_title"), t("error.400_msg"))

    @app.errorhandler(403)
    def handle_403(_exc):
        return _render_error(403, t("error.403_title"), t("error.403_msg"))

    @app.errorhandler(404)
    def handle_404(_exc):
        return _render_error(404, t("error.404_title"), t("error.404_msg"))

    @app.errorhandler(413)
    def handle_413(_exc):
        return _render_error(413, t("error.413_title"), t("error.413_msg"))

    @app.errorhandler(429)
    def handle_429(_exc):
        return _render_error(429, t("error.429_title"), t("error.429_msg"))

    @app.errorhandler(500)
    def handle_500(exc):
        db.session.rollback()
        logger.exception("Unhandled server error: %s", exc)
        return _render_error(500, t("error.500_title"), t("error.500_msg"))

    with app.app_context():
        db.create_all()
        run_schema_migrations(db)
        if not app.config.get("TESTING"):
            recover_interrupted_jobs(app)
        if not app.config.get("SKIP_SEED"):
            seed_database()
            seed_heritage_database()

    return app


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

app = create_app()


if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "127.0.0.1")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    app.run(debug=app.config["DEBUG"], host=host, port=port, threaded=True)

