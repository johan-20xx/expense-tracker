from datetime import timedelta

import pytest

import db
from app import create_app
from config import Config


def test_create_app_uses_fake_db(app):
    with app.app_context():
        assert db.query_one("SELECT 1") == (1,)


@pytest.mark.filterwarnings(
    "ignore:Using the in-memory storage for tracking rate limits:UserWarning"
)
def test_missing_secret_key_generates_key_and_warns(capsys):
    app = create_app(config_object=Config)
    assert len(app.config["SECRET_KEY"]) >= 32
    assert "SECRET_KEY" in capsys.readouterr().err


def test_core_index_redirects_to_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_test_config_has_expected_defaults(app):
    assert app.config["WTF_CSRF_ENABLED"] is False
    assert app.config["PAGE_SIZE"] == 20
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_SECURE"] is False
    assert app.config["PERMANENT_SESSION_LIFETIME"] == timedelta(hours=12)


def test_db_helpers_use_fake_db(app, fake_db):
    fake_db.results = [(1, "a"), (2, "b")]
    with app.app_context():
        assert db.query("SELECT * FROM t") == [(1, "a"), (2, "b")]
        fake_db.lastrowid = 7
        assert db.execute("INSERT INTO t VALUES (%s)", ("x",)) == 7
    assert ("SELECT * FROM t", ()) in fake_db.calls
    assert ("INSERT INTO t VALUES (%s)", ("x",)) in fake_db.calls
    assert fake_db.commit_count == 1
