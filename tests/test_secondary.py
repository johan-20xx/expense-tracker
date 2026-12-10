"""Route-level tests for the budgets, goals, profile and export blueprints."""

import re
from decimal import Decimal

import bcrypt

import blueprints.auth as auth
from blueprints import PROTECTED_PATHS

# Brief-mandated tests (verbatim).


def test_export_escapes_formula_cells(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [("=HYPERLINK(\"x\")", 10, "Food", "2026-03-01", "", "", "")]
    r = client.get("/export")
    assert b"'=HYPERLINK" in r.data


def test_goal_update_is_user_scoped(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    client.post("/goals", data={"action": "update", "goal_id": "5", "saved": "10"})
    sql, params = fake_db.calls[-1]
    assert "user_id=%s" in sql and params[-1] == 1


# --- Shared helpers --------------------------------------------------------
#
# Deferred Task 1 finding: ``FakeCursor.fetchall()`` drains the whole shared
# ``results`` queue regardless of which SELECT ran, while ``fetchone()`` pops
# its head.  The two brief tests above deliberately queue a single row (export
# does one read; the goal POST does no reads).  Tests that need different
# answers for different queries use ``_serve_by_sql`` to route rows by the SQL
# fragment already recorded in ``fake_db.calls[-1]`` — this leaves ``calls``
# and ``commit_count`` recording intact.


def _login(client, uid=1, username="u"):
    with client.session_transaction() as s:
        s["user_id"] = uid
        s["username"] = username


def _serve_by_sql(monkeypatch, fake_db, *, fetchall=None, fetchone=None):
    cursor_cls = type(fake_db.cursor())
    fetchall = fetchall or {}
    fetchone = fetchone or {}

    def fake_fetchall(self):
        sql = self.db.calls[-1][0]
        for fragment, rows in fetchall.items():
            if fragment in sql:
                return list(rows)
        return []

    def fake_fetchone(self):
        sql = self.db.calls[-1][0]
        for fragment, row in fetchone.items():
            if fragment in sql:
                return row
        return None

    monkeypatch.setattr(cursor_cls, "fetchall", fake_fetchall)
    monkeypatch.setattr(cursor_cls, "fetchone", fake_fetchone)


def _digest(password="oldpass"):
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


_BUDGET_EXISTS_SQL = "SELECT id FROM budgets WHERE user_id=%s AND month=%s AND year=%s"
_BUDGET_LIST_SQL = "SELECT * FROM budgets WHERE user_id=%s ORDER BY year DESC, month DESC"
_GOALS_LIST_SQL = "SELECT * FROM savings_goals WHERE user_id=%s"
_USER_SQL = "SELECT * FROM users WHERE id=%s"
_PASSWORD_SQL = "SELECT password FROM users WHERE id=%s"
_SETTINGS_SQL = "SELECT currency, theme FROM users WHERE id = %s"
_EXPORT_SQL = (
    "SELECT title,amount,category,date,notes,location,who_paid "
    "FROM expenses WHERE user_id=%s ORDER BY date DESC"
)


def _writes(fake_db):
    return [
        (sql, params) for sql, params in fake_db.calls
        if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
    ]


# --- Export ----------------------------------------------------------------


def test_export_applies_csv_cell_to_every_cell(client, fake_db, monkeypatch):
    _login(client, uid=2)
    rows = [
        ("=1+1", 10, "Food", "2026-03-01", "", "", ""),
        ("+cmd", 11, "Travel", "2026-03-02", "  @SUM(A1)", "-2+3", "me"),
        ("plain", 12, "Fun", "2026-03-03", "note", "here", "you"),
    ]
    _serve_by_sql(monkeypatch, fake_db, fetchall={_EXPORT_SQL: rows})

    r = client.get("/export")
    assert r.status_code == 200
    assert r.mimetype == "text/csv"
    assert "my_expenses.csv" in r.headers["Content-Disposition"]
    assert b"Title,Amount,Category,Date,Notes,Location,Who Paid" in r.data
    assert b"'=1+1" in r.data
    assert b"'+cmd" in r.data
    assert b"'  @SUM(A1)" in r.data
    assert b"'-2+3" in r.data
    assert b"plain,12,Fun" in r.data  # ordinary cells are untouched
    assert [c for c in fake_db.calls if c[0] == _EXPORT_SQL][-1][1] == (2,)


def test_export_requires_login_and_is_get_only(client):
    r = client.get("/export")
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/login")
    _login(client)
    assert client.post("/export").status_code == 405


# --- Budgets ---------------------------------------------------------------


def test_budget_upsert_updates_existing_month(client, fake_db, monkeypatch):
    _login(client, uid=7)
    _serve_by_sql(monkeypatch, fake_db, fetchone={_BUDGET_EXISTS_SQL: (3,)})
    r = client.post("/budget", data={
        "month": "3", "year": "2026", "limit_amount": "5000.50",
    })
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/budget")
    updates = [c for c in _writes(fake_db) if c[0].startswith("UPDATE budgets")]
    assert len(updates) == 1
    assert updates[0][1] == ("5000.50", 7, 3, 2026)
    assert not [c for c in _writes(fake_db) if c[0].startswith("INSERT INTO budgets")]
    assert fake_db.commit_count == 1
    assert [c for c in fake_db.calls if c[0] == _BUDGET_EXISTS_SQL][-1][1] == (7, 3, 2026)


def test_budget_upsert_inserts_missing_month(client, fake_db, monkeypatch):
    _login(client, uid=7)
    _serve_by_sql(monkeypatch, fake_db, fetchone={_BUDGET_EXISTS_SQL: None})
    r = client.post("/budget", data={
        "month": "12", "year": "2025", "limit_amount": "100",
    })
    assert r.status_code == 302
    inserts = [c for c in _writes(fake_db) if c[0].startswith("INSERT INTO budgets")]
    assert len(inserts) == 1
    assert inserts[0][1] == (7, 12, 2025, "100")
    assert fake_db.commit_count == 1


def test_budget_rejects_invalid_input_without_writing(client, fake_db):
    _login(client, uid=7)
    base = {"month": "3", "year": "2026", "limit_amount": "100"}
    bad_month = client.post("/budget", data={**base, "month": "13"})
    assert bad_month.status_code == 200
    assert b"between 1 and 12" in bad_month.data
    bad_year = client.post("/budget", data={**base, "year": "1999"})
    assert b"between 2000 and 2100" in bad_year.data
    bad_amount = client.post("/budget", data={**base, "limit_amount": "0"})
    assert b"Amount must be positive" in bad_amount.data
    assert client.post("/budget", data={**base, "limit_amount": "abc"}).status_code == 200
    assert not _writes(fake_db)
    assert fake_db.commit_count == 0


def test_budget_get_lists_user_budgets_and_renders_csrf(client, fake_db, monkeypatch):
    _login(client, uid=7)
    rows = [
        (1, 7, 3, 2026, Decimal("5000.50")),
        (2, 7, 1, 2025, Decimal("100.00")),
    ]
    _serve_by_sql(monkeypatch, fake_db, fetchall={_BUDGET_LIST_SQL: rows})
    r = client.get("/budget")
    assert r.status_code == 200
    assert b"Mar" in r.data and b"2026" in r.data and b"5000.50" in r.data
    assert re.search(
        rb'<form method="POST">\s*<input type="hidden" name="csrf_token"', r.data
    )
    assert [c for c in fake_db.calls if c[0] == _BUDGET_LIST_SQL][-1][1] == (7,)
    assert fake_db.commit_count == 0


def test_budget_post_requires_csrf_token(app, client, fake_db):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    r = client.post("/budget", data={
        "month": "3", "year": "2026", "limit_amount": "10",
    })
    assert r.status_code == 400
    assert not _writes(fake_db)
    assert fake_db.commit_count == 0


# --- Goals -----------------------------------------------------------------


def test_goal_add_inserts_validated_values(client, fake_db):
    _login(client, uid=4)
    r = client.post("/goals", data={
        "action": "add", "title": "  New laptop  ", "target": "100.50",
        "saved": "10.25", "deadline": "2026-12-31",
    })
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/goals")
    inserts = [c for c in _writes(fake_db) if c[0].startswith("INSERT INTO savings_goals")]
    assert len(inserts) == 1
    assert inserts[0][1] == (4, "New laptop", "100.50", "10.25", "2026-12-31")
    assert fake_db.commit_count == 1


def test_goal_add_defaults_blank_saved_and_deadline(client, fake_db):
    _login(client, uid=4)
    r = client.post("/goals", data={
        "action": "add", "title": "Trip", "target": "200", "saved": "", "deadline": "",
    })
    assert r.status_code == 302
    _, params = [c for c in _writes(fake_db) if c[0].startswith("INSERT INTO savings_goals")][-1]
    assert params[0] == 4 and params[1] == "Trip"
    assert Decimal(params[2]) == Decimal("200")
    assert Decimal(params[3]) == 0
    assert params[4] is None


def test_goal_add_rejects_bad_input_without_insert(client, fake_db):
    _login(client)
    base = {"action": "add", "title": "x", "target": "10", "saved": "", "deadline": ""}
    bad_target = client.post("/goals", data={**base, "target": "0"})
    assert bad_target.status_code == 200
    assert b"Amount must be positive" in bad_target.data
    bad_saved = client.post("/goals", data={**base, "saved": "-1"})
    assert b"non-negative" in bad_saved.data
    bad_deadline = client.post("/goals", data={**base, "deadline": "31-12-2026"})
    assert b"YYYY-MM-DD" in bad_deadline.data
    assert not [c for c in _writes(fake_db) if c[0].startswith("INSERT INTO savings_goals")]
    assert fake_db.commit_count == 0


def test_goal_update_validates_goal_id(client, fake_db):
    _login(client)
    r = client.post("/goals", data={
        "action": "update", "goal_id": "nope", "saved": "5",
    })
    assert r.status_code == 200
    assert b"whole number" in r.data
    assert not _writes(fake_db)


def test_goal_delete_is_user_scoped(client, fake_db):
    _login(client, uid=9)
    r = client.post("/goals", data={"action": "delete", "goal_id": "12"})
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/goals")
    sql, params = fake_db.calls[-1]
    assert sql == "DELETE FROM savings_goals WHERE id=%s AND user_id=%s"
    assert params == (12, 9)
    assert fake_db.commit_count == 1


def test_goals_unknown_action_is_a_noop(client, fake_db):
    _login(client)
    r = client.post("/goals", data={"action": "nope"})
    assert r.status_code == 200  # original behaviour: no write, list re-rendered
    assert not _writes(fake_db)
    assert fake_db.commit_count == 0


def test_goals_get_lists_and_renders_csrf_tokens(client, fake_db, monkeypatch):
    _login(client, uid=9)
    rows = [(12, 9, "laptop", Decimal("1000"), Decimal("250"), "2026-12-31")]
    _serve_by_sql(monkeypatch, fake_db, fetchall={_GOALS_LIST_SQL: rows})
    r = client.get("/goals")
    assert r.status_code == 200
    assert b"laptop" in r.data and b"250" in r.data
    assert [c for c in fake_db.calls if c[0] == _GOALS_LIST_SQL][-1][1] == (9,)
    # logout + add + update + delete forms
    assert len(re.findall(rb'<input type="hidden" name="csrf_token"', r.data)) == 4
    assert fake_db.commit_count == 0


def test_goals_require_login_and_reject_missing_csrf(app, client, fake_db):
    assert client.get("/goals").status_code == 302
    assert client.post("/goals").status_code == 302
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    for data in (
        {"action": "add", "title": "x", "target": "1"},
        {"action": "update", "goal_id": "1", "saved": "1"},
        {"action": "delete", "goal_id": "1"},
    ):
        assert client.post("/goals", data=data).status_code == 400
    assert not _writes(fake_db)


# --- Profile ---------------------------------------------------------------


def test_profile_get_renders_user_and_csrf_tokens(client, fake_db, monkeypatch):
    _login(client, uid=1)
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _USER_SQL: (1, "u", "e", _digest(), "₹", "light"),
        _SETTINGS_SQL: ("₹", "light"),
    })
    r = client.get("/profile")
    assert r.status_code == 200
    assert b"Profile Settings" in r.data
    assert len(re.findall(rb'name="csrf_token"', r.data)) == 3  # logout + 2 forms
    assert [c for c in fake_db.calls if c[0] == _USER_SQL][-1][1] == (1,)
    assert fake_db.commit_count == 0


def test_profile_password_change(client, fake_db, monkeypatch):
    _login(client, uid=1)
    old_hash = _digest("oldpass")
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _PASSWORD_SQL: (old_hash,),
        _USER_SQL: (1, "u", "e", old_hash, "₹", "light"),
        _SETTINGS_SQL: ("₹", "light"),
    })
    r = client.post("/profile", data={
        "action": "password", "old_password": "oldpass", "new_password": "newpass1",
    })
    assert r.status_code == 200
    assert b"Password changed" in r.data
    updates = [c for c in _writes(fake_db) if c[0].startswith("UPDATE users SET password")]
    assert len(updates) == 1
    assert bcrypt.checkpw(b"newpass1", updates[0][1][0].encode("utf-8"))
    assert updates[0][1][1] == 1
    assert fake_db.commit_count == 1


def test_profile_password_rejects_wrong_old_password(client, fake_db, monkeypatch):
    _login(client, uid=1)
    old_hash = _digest("correct")
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _PASSWORD_SQL: (old_hash,),
        _USER_SQL: (1, "u", "e", old_hash, "₹", "light"),
        _SETTINGS_SQL: ("₹", "light"),
    })
    r = client.post("/profile", data={
        "action": "password", "old_password": "wrong", "new_password": "newpass1",
    })
    assert r.status_code == 200
    assert b"Old password is incorrect" in r.data
    assert not [c for c in _writes(fake_db) if c[0].startswith("UPDATE users")]
    assert fake_db.commit_count == 0


def test_profile_password_rejects_short_new_password(client, fake_db, monkeypatch):
    _login(client, uid=1)
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _USER_SQL: (1, "u", "e", _digest(), "₹", "light"),
        _SETTINGS_SQL: ("₹", "light"),
    })
    r = client.post("/profile", data={
        "action": "password", "old_password": "oldpass", "new_password": "short",
    })
    assert r.status_code == 200
    assert b"at least 8" in r.data
    assert not [c for c in fake_db.calls if "SELECT password" in c[0]]
    assert not _writes(fake_db)


def test_profile_update_syncs_session_username(client, fake_db, monkeypatch):
    _login(client, uid=1, username="old")
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _USER_SQL: (1, "new", "e", _digest(), "$", "dark"),
        _SETTINGS_SQL: ("$", "dark"),
    })
    r = client.post("/profile", data={
        "action": "update", "username": "new", "currency": "$", "theme": "dark",
    })
    assert r.status_code == 200
    assert b"Profile updated" in r.data
    updates = [c for c in _writes(fake_db) if c[0].startswith("UPDATE users SET username")]
    assert updates[0][1] == ("new", "$", "dark", 1)
    with client.session_transaction() as s:
        assert s["username"] == "new"


def test_profile_missing_user_clears_session(client, fake_db):
    _login(client, uid=99)
    fake_db.results = [None]
    r = client.get("/profile")
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/login")
    with client.session_transaction() as s:
        assert "user_id" not in s


def test_profile_post_requires_csrf_token(app, client, fake_db):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    r = client.post("/profile", data={
        "action": "update", "username": "x", "currency": "₹", "theme": "light",
    })
    assert r.status_code == 400
    assert not _writes(fake_db)


# --- Registration, ownership and POST-only mutations -----------------------


def test_blueprints_registered_and_auth_no_longer_owns_profile(app):
    for name in ("budgets", "goals", "profile", "export"):
        assert name in app.blueprints
    assert {
        "budgets.budget", "goals.goals", "profile.profile", "export.export",
    } <= set(app.view_functions)
    rule = next(r for r in app.url_map.iter_rules() if r.rule == "/profile")
    assert rule.endpoint == "profile.profile"
    assert not hasattr(auth, "profile")
    assert PROTECTED_PATHS == frozenset({
        "/dashboard", "/income", "/budget", "/goals", "/profile", "/export", "/recurring",
    })


def test_get_requests_never_mutate(client, fake_db, monkeypatch):
    _login(client, uid=1)
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _USER_SQL: (1, "u", "e", _digest(), "₹", "light"),
        _SETTINGS_SQL: ("₹", "light"),
    })
    for path in ("/budget", "/goals", "/profile", "/export"):
        fake_db.calls.clear()
        assert client.get(path).status_code == 200
        assert not _writes(fake_db)
    assert client.get("/definitely-not-a-route").status_code == 404
