"""Local production-shaped startup tests; external services are not exercised."""

import logging

from fastapi.testclient import TestClient

from app.api import main as api_main
from app.cache import manager as cache_manager
from app.config.settings import Settings
from app.database import manager as db_manager


def test_compose_database_url_builds_async_engine_without_connecting(monkeypatch):
    monkeypatch.setenv("DATABASE__PATH", "postgresql://db.invalid:5432/platform")
    settings = Settings()
    monkeypatch.setattr(db_manager, "settings", settings)
    monkeypatch.setattr(db_manager.DatabaseManager, "_instance", None)
    engine = db_manager.DatabaseManager().engine
    assert engine.url.drivername == "postgresql+asyncpg"
    assert engine.url.host == "db.invalid"
    assert engine.url.database == "platform"


def test_documented_dotenv_values_load_in_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    for name in ("DATABASE__PATH", "DB_PATH", "REDIS_URL", "TELEGRAM_MINI_APP_URL"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text(
        "DATABASE__PATH=data/dotenv.sqlite3\n"
        "REDIS_URL=redis://cache.invalid:6379/3\n"
        "TELEGRAM_MINI_APP_URL=https://app.invalid/mini-app/\n"
        "POSTGRES_PASSWORD=unused-placeholder\n",
        encoding="utf-8",
    )
    settings = Settings()
    assert settings.database.path == "data/dotenv.sqlite3"
    assert settings.database.redis_url == "redis://cache.invalid:6379/3"
    assert settings.telegram.mini_app_url == "https://app.invalid/mini-app/"
    monkeypatch.setenv("DATABASE__PATH", "data/environment.sqlite3")
    assert Settings().database.path == "data/environment.sqlite3"


def test_api_full_lifespan_with_info_level_and_real_sqlite(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("DATABASE__PATH", str(tmp_path / "startup.sqlite3"))
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEBUG", "true")
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.setenv("SENTRY_DSN", "")
    monkeypatch.setenv("TELEGRAM_MINI_APP_URL", "https://app.invalid/mini-app/")
    settings = Settings()
    monkeypatch.setattr(api_main, "settings", settings)
    monkeypatch.setattr(db_manager, "settings", settings)
    monkeypatch.setattr(db_manager, "_db_manager", None)
    monkeypatch.setattr(db_manager.DatabaseManager, "_instance", None)
    monkeypatch.setattr(cache_manager, "_cache_manager", None)
    monkeypatch.setattr(cache_manager.CacheManager, "_instance", None)

    with caplog.at_level(logging.INFO), TestClient(api_main.create_app()) as client:
        assert client.get("/health/live").json()["status"] == "alive"
        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["checks"]["database"]["status"] == "healthy"
        assert client.get("/api/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert db_manager.get_db_manager().engine.echo is False
        preflight = client.options(
            "/health/live",
            headers={
                "Origin": "https://app.invalid",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.headers["access-control-allow-origin"] == "https://app.invalid"

    assert db_manager.get_db_manager()._engine is None
    assert "API server starting" in caplog.text
    assert "API server shutting down" in caplog.text
