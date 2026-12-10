"""Route-level security tests for the auth blueprint."""

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import bcrypt
import pytest

import blueprints.auth as auth


@pytest.fixture(autouse=True)
def _realistic_stored_hash(monkeypatch):
    """Turn the brief's placeholder password column into a real bcrypt digest.

    The brief queues ``(1, "u", "e", "hash", ...)``, but ``bcrypt.checkpw``
    rejects the literal string ``"hash"`` as an invalid salt.  Only that exact
    placeholder is swapped for a real digest of ``"p"`` at the DB boundary;
    production code still verifies every stored hash with bcrypt.
    """
    original = auth.query_one

    def query_one(sql, params=()):
        row = original(sql, params)
        if row and len(row) > 3 and row[3] == "hash":
            digest = bcrypt.hashpw(b"p", bcrypt.gensalt()).decode("utf-8")
            return (*row[:3], digest, *row[4:])
        return row

    monkeypatch.setattr(auth, "query_one", query_one)


def _digest(password="p"):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


# --- Tests from the brief (kept verbatim, with ruling R3's /recurring allowance)


def test_csrf_token_required(app, client, fake_db):
    app.config["WTF_CSRF_ENABLED"] = True
    fake_db.results = [(1, "u", "e", "hash", "₹", "light")]
    r = client.post("/login", data={"email": "e", "password": "p"})
    assert r.status_code == 400


def test_auth_required_on_all_data_routes(client):
    # R3: now that /recurring is registered, every data route must strictly
    # bounce anonymous visitors to the login page (no 404 allowance).
    for path in ["/dashboard", "/income", "/budget", "/goals", "/profile", "/export", "/recurring"]:
        r = client.get(path)
        assert r.status_code == 302
        assert r.headers["Location"].endswith("/login")


def test_login_regenerates_session(client, fake_db):
    fake_db.results = [(1, "u", "e", "hash", "₹", "light")]
    with client.session_transaction() as s:
        s["user_id"] = 999
    client.post("/login", data={"email": "e", "password": "p"})
    with client.session_transaction() as s:
        assert s["user_id"] == 1


# --- Edge cases


def test_login_with_valid_hash_sets_session(client, fake_db):
    fake_db.results = [(1, "u", "e", _digest("correct"), "₹", "light")]
    r = client.post("/login", data={"email": "e", "password": "correct"})
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/dashboard")
    with client.session_transaction() as s:
        assert s["user_id"] == 1
        assert s["username"] == "u"


def test_successful_login_sets_twelve_hour_session_cookie(client, fake_db):
    fake_db.results = [(1, "u", "e", _digest("correct"), "₹", "light")]
    r = client.post("/login", data={"email": "e", "password": "correct"})
    assert r.status_code == 302

    cookie = r.headers["Set-Cookie"]
    # Flask emits either Max-Age or Expires (this version emits Expires) for a
    # permanent session; both must express the configured 12-hour lifetime.
    max_age = re.search(r"Max-Age=(\d+)", cookie)
    if max_age:
        assert abs(int(max_age.group(1)) - 12 * 60 * 60) < 60
    expires = re.search(r"Expires=([^;]+)", cookie)
    assert expires, cookie
    delta = parsedate_to_datetime(expires.group(1)) - datetime.now(timezone.utc)
    assert abs(delta.total_seconds() - 12 * 60 * 60) < 120


def test_login_rejects_wrong_password(client, fake_db):
    fake_db.results = [(1, "u", "e", _digest("correct"), "₹", "light")]
    r = client.post("/login", data={"email": "e", "password": "wrong"})
    assert r.status_code == 200
    assert b"Invalid email or password." in r.data
    with client.session_transaction() as s:
        assert s.get("user_id") != 1


def test_login_requires_nonempty_fields(client, fake_db):
    assert client.post("/login", data={"email": "", "password": ""}).status_code == 200
    assert not [sql for sql, _ in fake_db.calls if "FROM users" in sql]


def test_register_stores_bcrypt_hash(client, fake_db):
    r = client.post(
        "/register",
        data={"username": "new user", "email": "a@b.com", "password": "strongpass"},
    )
    assert r.status_code == 302
    inserts = [(sql, params) for sql, params in fake_db.calls if "INSERT INTO users" in sql]
    assert inserts
    _, params = inserts[-1]
    assert params[0] == "new user" and params[1] == "a@b.com"
    assert bcrypt.checkpw(b"strongpass", params[2].encode("utf-8"))
    assert fake_db.commit_count == 1


def test_register_rejects_bad_email_and_short_password(client, fake_db):
    r = client.post(
        "/register",
        data={"username": "u", "email": "not-an-email", "password": "short"},
    )
    assert r.status_code == 200
    assert b"valid email" in r.data
    assert b"at least 8" in r.data
    assert not [sql for sql, _ in fake_db.calls if "INSERT INTO users" in sql]


def test_logout_is_post_only_and_clears_session(client):
    with client.session_transaction() as s:
        s["user_id"] = 1
    assert client.get("/logout").status_code == 405
    r = client.post("/logout")
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert "user_id" not in s


def test_login_is_rate_limited_by_ip_when_anonymous(client):
    responses = [
        client.post("/login", data={"email": "e", "password": "wrong"})
        for _ in range(11)
    ]
    statuses = [r.status_code for r in responses]
    assert all(status < 429 for status in statuses[:10])
    assert statuses[10] == 429
    # A throttled login re-renders the login form with an error, not a bare 429.
    assert b'action="/login"' in responses[10].data
    assert b"Too many attempts" in responses[10].data


def test_rate_limit_key_uses_session_user(client):
    with client.session_transaction() as s:
        s["user_id"] = 42
    statuses = [
        client.post("/login", data={"email": "e", "password": "wrong"}).status_code
        for _ in range(11)
    ]
    assert all(status < 429 for status in statuses[:10])
    assert statuses[10] == 429

    # The anonymous IP bucket is independent of the logged-in user's bucket.
    with client.session_transaction() as s:
        s.clear()
    assert client.post("/login", data={"email": "e", "password": "wrong"}).status_code == 200


def test_csrf_token_rendered_in_auth_forms(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    for path in ("/login", "/register"):
        assert b'name="csrf_token"' in client.get(path).data


def test_logout_form_requires_csrf_token(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    with client.session_transaction() as s:
        s["user_id"] = 1
    assert client.post("/logout").status_code == 400
    with client.session_transaction() as s:
        assert s["user_id"] == 1  # failed CSRF must not log the user out

    token = re.search(
        rb'name="csrf_token" value="([^"]+)"', client.get("/login").data
    ).group(1)
    r = client.post("/logout", data={"csrf_token": token.decode()})
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert "user_id" not in s


def test_profile_update_is_validated_and_scoped(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [
        (1, "old", "e", _digest("p"), "₹", "light"),
        ("$", "dark"),  # get_settings() on the rendered response
    ]
    r = client.post(
        "/profile",
        data={"action": "update", "username": "new name", "currency": "$", "theme": "dark"},
    )
    assert r.status_code == 200
    updates = [(sql, params) for sql, params in fake_db.calls if "UPDATE users SET username" in sql]
    assert updates
    _, params = updates[-1]
    assert "new name" in params and params[-1] == 1


def test_profile_rejects_invalid_theme(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [
        (1, "u", "e", _digest("p"), "₹", "light"),
        ("₹", "light"),
    ]
    r = client.post(
        "/profile",
        data={"action": "update", "username": "u", "currency": "₹", "theme": "neon"},
    )
    assert r.status_code == 200
    assert b"Invalid theme" in r.data
    assert not [sql for sql, _ in fake_db.calls if "UPDATE users" in sql]


def test_unknown_path_is_not_redirected(client):
    assert client.get("/definitely-not-a-route").status_code == 404


def test_no_such_page_returns_404(client):
    """The 404 handler is an exact-path allowlist, not a catch-all redirect."""
    response = client.get("/no-such-page")
    assert response.status_code == 404
    assert not response.headers.get("Location")


def test_login_and_register_rate_limit_only_applies_to_post(client):
    """Reloading the auth forms must never consume or hit the rate limit.

    Only credential *submissions* are throttled.  The two endpoints have
    independent buckets, so each still permits 10 POSTs and blocks the 11th.
    """
    for _ in range(12):
        assert client.get("/login").status_code == 200
        assert client.get("/register").status_code == 200

    for endpoint in ("/login", "/register"):
        responses = [
            client.post(endpoint, data={"email": "e", "password": "wrong"})
            for _ in range(11)
        ]
        statuses = [r.status_code for r in responses]
        assert all(status < 429 for status in statuses[:10])
        assert statuses[10] == 429
        assert b"Too many attempts" in responses[10].data
        assert f'action="{endpoint}"'.encode() in responses[10].data


def test_profile_rejects_invalid_currency(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [
        (1, "u", "e", _digest("p"), "₹", "light"),
        ("₹", "light"),  # get_settings() on the rendered response
    ]
    r = client.post(
        "/profile",
        data={"action": "update", "username": "u", "currency": "BTC", "theme": "light"},
    )
    assert r.status_code == 200
    assert b"Invalid currency" in r.data
    assert not [sql for sql, _ in fake_db.calls if "UPDATE users" in sql]
