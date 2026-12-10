"""Route-level tests for the income blueprint."""

import re
from decimal import Decimal

# Brief-mandated tests (verbatim).


def test_income_edit_is_user_scoped(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [(4, 1, "salary", 100, "job", "2026-03-01")]
    assert client.get("/income/edit/4").status_code == 200
    client.post("/income/edit/4", data={"title": "x", "amount": "120", "source": "job", "date": "2026-03-01"})
    sql, params = fake_db.calls[-1]
    assert "user_id=%s" in sql and params[-1] == 1


def test_delete_income_requires_post(client):
    with client.session_transaction() as s:
        s["user_id"] = 1
    assert client.get("/delete_income/4").status_code == 405


# --- Edge cases -----------------------------------------------------------
#
# Deferred Task 1 finding: ``FakeCursor.fetchall()`` drains the whole shared
# ``results`` queue regardless of which SELECT ran, and ``fetchone()`` simply
# pops its head.  The two brief tests above queue a *single* row on purpose:
# the edit SELECT consumes it before ``render_template`` triggers the
# ``get_settings()`` lookup, and the POST performs no reads.  Tests below that
# need different answers for different queries use ``_serve_by_sql`` to route
# rows by the SQL fragment already recorded in ``fake_db.calls[-1]``; this
# leaves ``calls`` and ``commit_count`` recording intact.


def _login(client, uid=1):
    with client.session_transaction() as s:
        s["user_id"] = uid
        s["username"] = "u"


def _serve_by_sql(monkeypatch, fake_db, *, fetchall=None, fetchone=None):
    """Serve queued rows per query instead of from one shared FIFO queue."""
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


_INCOME_LIST_SQL = "SELECT * FROM income WHERE user_id=%s ORDER BY date DESC"
_INCOME_ONE_SQL = "SELECT * FROM income WHERE id=%s AND user_id=%s"


def _income(i, amount=10, source="job", title=None, day="2026-03-01"):
    return (i, 1, title or f"Income {i}", Decimal(str(amount)), source, day)


def test_income_add_inserts_validated_values(client, fake_db):
    _login(client)
    r = client.post("/income", data={
        "title": "  Freelance  ", "amount": "10.50", "source": " job ",
        "date": "2026-03-01",
    })
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/income")
    inserts = [c for c in fake_db.calls if c[0].startswith("INSERT INTO income")]
    assert len(inserts) == 1
    assert inserts[0][1] == (1, "Freelance", "10.50", "job", "2026-03-01")
    assert fake_db.commit_count == 1


def test_income_add_rejects_bad_input_without_insert(client, fake_db):
    _login(client)
    bad_amount = client.post("/income", data={
        "title": "x", "amount": "0", "source": "job", "date": "2026-03-01",
    })
    assert bad_amount.status_code == 200
    assert b"Amount must be positive" in bad_amount.data
    bad_date = client.post("/income", data={
        "title": "x", "amount": "5", "source": "job", "date": "not-a-date",
    })
    assert bad_date.status_code == 200
    assert b"YYYY-MM-DD" in bad_date.data
    assert not [c for c in fake_db.calls if c[0].startswith("INSERT INTO income")]
    assert fake_db.commit_count == 0


def test_income_edit_prefills_owned_row(client, fake_db, monkeypatch):
    _login(client)
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        _INCOME_ONE_SQL: _income(4, "100.00", title="salary"),
    })
    r = client.get("/income/edit/4")
    assert r.status_code == 200
    assert b'salary' in r.data
    assert b'value="100.00"' in r.data
    selects = [c for c in fake_db.calls if c[0] == _INCOME_ONE_SQL]
    assert selects and selects[-1][1] == (4, 1)


def test_income_edit_denies_other_users_row(client, fake_db, monkeypatch):
    _login(client)
    _serve_by_sql(monkeypatch, fake_db, fetchone={_INCOME_ONE_SQL: None})
    denied = client.get("/income/edit/9")
    assert denied.status_code == 302
    assert denied.headers["Location"].endswith("/income")
    selects = [c for c in fake_db.calls if c[0] == _INCOME_ONE_SQL]
    assert selects and selects[-1][1] == (9, 1)


def test_income_edit_rejects_bad_amount_without_update(client, fake_db):
    _login(client)
    r = client.post("/income/edit/4", data={
        "title": "x", "amount": "abc", "source": "job", "date": "2026-03-01",
    })
    assert r.status_code == 200
    assert b"Invalid amount" in r.data
    assert not [c for c in fake_db.calls if c[0].startswith("UPDATE income")]


def test_delete_income_is_user_scoped(client, fake_db):
    _login(client, uid=2)
    r = client.post("/delete_income/9")
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/income")
    sql, params = fake_db.calls[-1]
    assert sql == "DELETE FROM income WHERE id=%s AND user_id=%s"
    assert params == (9, 2)


def test_income_list_paginates_and_totals_all_rows(client, fake_db, monkeypatch):
    _login(client)
    rows = [_income(i, 10, title=f"Income {i}") for i in range(25)]
    _serve_by_sql(monkeypatch, fake_db, fetchall={_INCOME_LIST_SQL: rows})

    first = client.get("/income?page=1")
    assert first.status_code == 200
    assert b"Income 0</strong>" in first.data
    assert b"Income 19</strong>" in first.data
    assert b"Income 20</strong>" not in first.data
    assert b"Showing 20 of 25" in first.data
    assert b"Page 1 of 2" in first.data
    assert b"Next" in first.data
    assert b"250.00" in first.data  # total spans all rows, not just the page

    second = client.get("/income?page=2")
    assert second.status_code == 200
    assert b"Income 20</strong>" in second.data
    assert b"Income 24</strong>" in second.data
    assert b"Previous" in second.data
    assert b"Page 2 of 2" in second.data

    clamped = client.get("/income?page=99")
    assert clamped.status_code == 200
    assert b"Income 20</strong>" in clamped.data


def test_income_routes_require_login_and_unknown_paths_still_404(client):
    for path in ("/income", "/income/edit/4"):
        r = client.get(path)
        assert r.status_code == 302
        assert r.headers["Location"].endswith("/login")
    for path in ("/income", "/income/edit/4", "/delete_income/4"):
        r = client.post(path)
        assert r.status_code == 302
        assert r.headers["Location"].endswith("/login")
    assert client.get("/not-a-real-path").status_code == 404


def test_income_post_routes_reject_missing_csrf_token(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    assert client.post("/income", data={"title": "x"}).status_code == 400
    assert client.post("/income/edit/4", data={"title": "x"}).status_code == 400
    assert client.post("/delete_income/4").status_code == 400


def test_income_post_forms_render_csrf_tokens(app, client, fake_db, monkeypatch):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    _serve_by_sql(monkeypatch, fake_db,
                  fetchall={_INCOME_LIST_SQL: [_income(4, 100, title="salary")]},
                  fetchone={_INCOME_ONE_SQL: _income(4, 100, title="salary")})

    listing = client.get("/income").data
    assert re.search(
        rb'<form method="POST">\s*<input type="hidden" name="csrf_token"', listing
    )
    assert re.search(
        rb'<form method="POST" action="/delete_income/4"[^>]*>\s*'
        rb'<input type="hidden" name="csrf_token"', listing
    )
    assert b'href="/income/edit/4"' in listing  # Edit button

    edit_form = client.get("/income/edit/4").data
    assert re.search(
        rb'<form method="POST">\s*<input type="hidden" name="csrf_token"', edit_form
    )
