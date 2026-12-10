"""Checks for the free-hosting support files (Render + TiDB Cloud)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_render_blueprint_defines_a_free_python_web_service():
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "type: web" in text
    assert "runtime: python" in text
    assert "plan: free" in text
    assert "pip install -r requirements.txt" in text
    assert 'gunicorn "app:create_app()" --bind 0.0.0.0:$PORT --workers 1' in text
    for key in ("SECRET_KEY", "MYSQLHOST", "MYSQLUSER", "MYSQLPASSWORD", "MYSQLDATABASE"):
        assert f"key: {key}" in text


def test_requirements_include_pure_python_mysql_driver():
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "PyMySQL" in text


def test_ssl_ca_is_forwarded_to_the_mysql_driver(monkeypatch):
    monkeypatch.setenv("MYSQL_SSL_CA", "/etc/ssl/cert.pem")
    # Config reads the environment when its class body is evaluated; execute
    # the module source with the patched environment to check that wiring.
    namespace = {}
    source = (ROOT / "config.py").read_text(encoding="utf-8")
    exec(compile(source, "config.py", "exec"), namespace)
    assert namespace["Config"].MYSQL_CUSTOM_OPTIONS == {
        "ssl": {"ca": "/etc/ssl/cert.pem"}
    }


def test_factory_can_create_tables_from_schema(fake_db):
    from app import create_app
    from config import Config

    class AutoInitConfig(Config):
        AUTO_INIT_DB = True
        RATELIMIT_STORAGE_URI = "memory://"

    create_app(AutoInitConfig, fake_db=fake_db)
    created = [sql for sql, _ in fake_db.calls if "CREATE TABLE IF NOT EXISTS" in sql]
    assert len(created) >= 8


def test_schema_split_ignores_semicolons_in_comments():
    from init_db import schema_statements

    statements = schema_statements()
    assert len(statements) == 8
    assert all(s.startswith("CREATE TABLE IF NOT EXISTS") for s in statements)
