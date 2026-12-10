"""Shared pytest fixtures for tests that need an app without MySQL."""

import pytest

from app import create_app
from config import Config


class FakeCursor:
    """DB-API-ish cursor that records SQL and serves queued rows."""

    def __init__(self, db):
        self.db = db
        self.rowcount = 0
        self.lastrowid = 0

    def execute(self, sql, params=()):
        self.db.calls.append((sql, params))
        self.rowcount = 1
        self.lastrowid = self.db.lastrowid
        return self.rowcount

    def fetchone(self):
        if self.db.results:
            return self.db.results.pop(0)
        return None

    def fetchall(self):
        rows = list(self.db.results)
        self.db.results.clear()
        return rows

    def close(self):
        pass


class FakeDB:
    """Stand-in for ``mysql.connection`` used by the app factory tests."""

    def __init__(self):
        self.calls = []
        self.results = []
        self.commit_count = 0
        self.rollback_count = 0
        self.lastrowid = 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1

    def close(self):
        pass


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False
    # Explicit in-memory storage keeps rate limiting identical while avoiding
    # Flask-Limiter's "no storage specified" UserWarning in CI output.
    RATELIMIT_STORAGE_URI = "memory://"


@pytest.fixture
def fake_db():
    return FakeDB()


@pytest.fixture
def app(fake_db):
    fake_db.results = [(1,)]
    return create_app(config_object=TestConfig, fake_db=fake_db)


@pytest.fixture
def client(app, fake_db):
    # Route tests queue their own results; do not leak the factory smoke row.
    fake_db.results.clear()
    fake_db.calls.clear()
    return app.test_client()
