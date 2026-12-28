"""Security hardening and production-readiness regression tests."""

import pytest

from app import create_app
from config import _normalize_database_uri, _parse_trusted_hosts
from heritage_seed import seed_heritage_database
from models import db
from seed_data import seed_database


def test_database_uri_and_trusted_hosts_helpers():
    assert (
        _normalize_database_uri("postgres://user:pass@host:5432/dbname")
        == "postgresql://user:pass@host:5432/dbname"
    )
    assert (
        _normalize_database_uri("postgresql://user:pass@host:5432/dbname")
        == "postgresql://user:pass@host:5432/dbname"
    )
    assert _parse_trusted_hosts("marathaastra.in, www.marathaastra.in , ") == [
        "marathaastra.in",
        "www.marathaastra.in",
    ]
    assert _parse_trusted_hosts("") == []


def test_production_rejects_short_admin_password(tmp_path):
    db_file = tmp_path / "prod_pw.db"
    app = create_app({
        "TESTING": True,
        "IS_PRODUCTION": True,
        "SECRET_KEY": "a" * 32,
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "short",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        with pytest.raises(RuntimeError, match="at least 12 characters"):
            seed_database()


def test_security_headers_payload_guard_and_seo_metadata(tmp_path):
    db_file = tmp_path / "sec_hardening.db"
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SECRET_KEY": "sec-hardening-test-key-at-least-24-chars",
        "DEFAULT_ADMIN_USERNAME": "admin",
        "DEFAULT_ADMIN_PASSWORD": "StrongTestPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()

    with app.test_client() as client:
        home = client.get("/")
        assert home.status_code == 200
        assert home.headers.get("X-Permitted-Cross-Domain-Policies") == "none"
        assert home.headers.get("Cross-Origin-Opener-Policy") == "same-origin"
        assert "loading=\"lazy\"" in home.get_data(as_text=True)

        # Lightweight endpoint rejects oversized body (>64 KB) without affecting GLB upload limit
        big_resp = client.post(
            "/api/language",
            data="x" * (70 * 1024),
            content_type="application/json",
        )
        assert big_resp.status_code == 413

        big_login = client.post(
            "/admin/login",
            data={"username": "admin", "password": "x" * (70 * 1024)},
        )
        assert big_login.status_code == 413

        # Unique meta descriptions & Open Graph tags
        home_html = home.get_data(as_text=True)
        assert 'property="og:locale" content="en_IN"' in home_html
        assert 'property="og:locale:alternate" content="mr_IN"' in home_html
        assert 'property="og:image:width" content="1200"' in home_html
        assert 'property="og:image:height" content="630"' in home_html
        assert 'property="og:image:alt"' in home_html
        assert 'name="twitter:image:alt"' in home_html

        home_mr = client.get("/?lang=mr").get_data(as_text=True)
        assert 'property="og:locale" content="mr_IN"' in home_mr
        assert 'property="og:locale:alternate" content="en_IN"' in home_mr

        w_html = client.get("/warriors/chhatrapati-shivaji-maharaj").get_data(as_text=True)
        assert 'property="og:type" content="profile"' in w_html
        assert 'property="og:image:width"' not in w_html

        login_html = client.get("/admin/login").get_data(as_text=True)
        assert "Curator sign-in portal" in login_html

        d_html = client.get("/artifacts/bhala").get_data(as_text=True)
        v_html = client.get("/artifacts/bhala/3d").get_data(as_text=True)
        assert 'property="og:type" content="article"' in d_html
        assert "Interactive 3D specimen viewer for" in v_html
        assert "Interactive 3D specimen viewer for" not in d_html

        # Marathi search finds warriors & battles
        w_search = client.get("/api/search?q=हंबीरराव").get_json()
        assert any(r["url"] == "/warriors/hambirrao-mohite" for r in w_search["results"])
        b_search = client.get("/api/search?q=वाईची").get_json()
        assert any(r["url"] == "/battles/battle-of-wai" for r in b_search["results"])


def test_trusted_hosts_blocks_spoofed_host(tmp_path):
    db_file = tmp_path / "host_test.db"
    app = create_app({
        "TESTING": False,
        "DEBUG": False,
        "TRUSTED_HOSTS": ["marathaastra.in", "www.marathaastra.in"],
        "SECRET_KEY": "trusted-hosts-test-key-at-least-24-chars",
        "DEFAULT_ADMIN_PASSWORD": "StrongTestPassword!2026",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
        "SKIP_SEED": True,
    })
    with app.app_context():
        db.create_all()
        seed_database()
        seed_heritage_database()

    with app.test_client() as client:
        ok = client.get("/health", headers={"Host": "marathaastra.in"})
        assert ok.status_code == 200

        blocked = client.get("/health", headers={"Host": "evil.onrender.com"})
        assert blocked.status_code == 400
