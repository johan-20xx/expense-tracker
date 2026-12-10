"""Tests for recurring rules, occurrence materialization and skip tombstones."""

from datetime import date

import pytest

import recurring


# --- Brief-mandated tests (verbatim) ----------------------------------------


def test_occurrence_dates_clamp_short_months():
    from recurring import occurrence_dates

    dates = occurrence_dates(date(2026, 1, 31), date(2026, 3, 1))
    assert [d.day for d in dates] == [31, 28, 31]


def test_delete_occurrence_creates_skip(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    client.post("/recurring/skip/9", data={"month": 3, "year": 2026})
    assert any("occurrence_skips" in sql for sql, _ in fake_db.calls)


def test_add_recurring_creates_rule_and_first_occurrence(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    client.post("/add", data={"title": "Rent", "amount": "1000", "category": "Bills",
                               "date": "2026-03-05", "is_recurring": "on"})
    assert any("recurring_rules" in sql for sql, _ in fake_db.calls)
    assert any("recurring_occurrences" in sql for sql, _ in fake_db.calls)


def test_nav_link_present_in_all_nav_bearing_templates():
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    names = [
        "templates/add.html",
        "templates/budget.html",
        "templates/dashboard.html",
        "templates/edit.html",
        "templates/goals.html",
        "templates/income.html",
        "templates/income_edit.html",
        "templates/profile.html",
        "templates/recurring.html",
    ]
    for name in names:
        text = (root / name).read_text(encoding="utf-8")
        assert '<a href="/recurring"' in text, name
        assert "recurring-link" in text, name


# --- Helpers ----------------------------------------------------------------


def _login(client, uid=1):
    with client.session_transaction() as s:
        s["user_id"] = uid
        s["username"] = "u"


def _serve_by_sql(monkeypatch, fake_db, *, fetchall=None, fetchone=None):
    """Serve rows by SQL fragment instead of the shared FIFO results queue.

    ``FakeCursor.fetchall()`` drains every queued result regardless of which
    SELECT ran, so tests that trigger several queries dispatch on the SQL that
    ``execute`` has just recorded.  More specific fragments must come first.
    """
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


# --- Pure date logic --------------------------------------------------------


def test_occurrence_dates_leap_year_and_bounds():
    from recurring import occurrence_dates

    assert [d.day for d in occurrence_dates(date(2024, 1, 31), date(2024, 3, 1))] == [31, 29, 31]
    assert occurrence_dates(date(2026, 5, 1), date(2026, 4, 1)) == []
    assert occurrence_dates(date(2026, 3, 1), date(2026, 3, 1)) == [date(2026, 3, 1)]


# --- Materialization --------------------------------------------------------


def test_materialize_fills_missing_months_and_honours_skips(app, fake_db, monkeypatch):
    _serve_by_sql(monkeypatch, fake_db, fetchall={
        "FROM recurring_rules WHERE user_id=%s AND active=1": [
            (5, "Rent", "1000.00", "Bills", "note", "Flat", "Me", date(2026, 1, 31)),
        ],
        "FROM occurrence_skips WHERE rule_id=%s": [("2026-03-01",)],
        "FROM recurring_occurrences WHERE rule_id=%s": [("2026-01-01", 11)],
    })
    monkeypatch.setattr(recurring, "_today", lambda: date(2026, 4, 15))

    with app.app_context():
        recurring.materialize(1)

    expense_inserts = [c for c in fake_db.calls if c[0].startswith("INSERT INTO expenses")]
    occurrence_inserts = [c for c in fake_db.calls if c[0].startswith("INSERT INTO recurring_occurrences")]
    # January already exists; March is tombstoned; only February and April are due.
    assert [c[1][4] for c in expense_inserts] == ["2026-02-28", "2026-04-30"]
    assert [c[1][1] for c in occurrence_inserts] == ["2026-02-01", "2026-04-01"]
    assert all(c[1][0] == 5 for c in occurrence_inserts)
    assert fake_db.commit_count == 2


def test_materialize_does_not_backfill_legacy_is_recurring_rows(app, fake_db, monkeypatch):
    _serve_by_sql(monkeypatch, fake_db)  # no rules
    with app.app_context():
        recurring.materialize(1)

    # Legacy expenses with is_recurring=1 stay standalone; no rules are created
    # and no expense table scan is used to invent them.
    assert not any("FROM expenses" in sql or "INSERT INTO recurring_rules" in sql
                   for sql, _ in fake_db.calls)
    assert fake_db.commit_count == 0


# --- Skip tombstones --------------------------------------------------------


def test_skip_deletes_expense_and_occurrence_scoped_to_user(client, fake_db):
    _login(client, uid=7)
    r = client.post("/recurring/skip/9", data={"month": "3", "year": "2026"})
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/recurring")

    skips = [c for c in fake_db.calls if "INSERT INTO occurrence_skips" in c[0]]
    assert len(skips) == 1
    assert "r.user_id = %s" in skips[0][0]
    # The tombstone month comes from the occurrence's own occurrence_month
    # (selected by the INSERT ... SELECT), not from the form fields.
    assert "o.occurrence_month" in skips[0][0]
    assert skips[0][1] == (9, 7)

    expense_deletes = [c for c in fake_db.calls if c[0].startswith("DELETE e FROM expenses")]
    assert len(expense_deletes) == 1 and expense_deletes[0][1] == (9, 7)
    occurrence_deletes = [c for c in fake_db.calls if c[0].startswith("DELETE FROM recurring_occurrences")]
    assert len(occurrence_deletes) == 1 and occurrence_deletes[0][1] == (9, 7)
    assert fake_db.commit_count == 1


def test_skip_tombstone_month_comes_from_occurrence_not_form(client, fake_db):
    _login(client, uid=7)
    # Mismatched (but valid) client month/year: the tombstone must still use
    # the occurrence's own occurrence_month.
    r = client.post("/recurring/skip/9", data={"month": 5, "year": 2020})
    assert r.status_code == 302
    skips = [c for c in fake_db.calls if "INSERT INTO occurrence_skips" in c[0]]
    assert len(skips) == 1
    assert "o.occurrence_month" in skips[0][0]
    assert skips[0][1] == (9, 7)


def test_skip_rejects_invalid_month_or_year_without_writes(client, fake_db):
    _login(client)
    assert client.post("/recurring/skip/9", data={"month": "13", "year": "2026"}).status_code == 400
    assert client.post("/recurring/skip/9", data={"month": "3", "year": "x"}).status_code == 400
    assert not any("occurrence_skips" in sql for sql, _ in fake_db.calls)


# --- Rule management --------------------------------------------------------


def test_pause_sets_active_zero_and_is_scoped(client, fake_db):
    _login(client, uid=7)
    r = client.post("/recurring/pause/4")
    assert r.status_code == 302
    updates = [c for c in fake_db.calls if c[0].startswith("UPDATE recurring_rules SET active=0")]
    assert len(updates) == 1 and updates[0][1] == (4, 7)


def test_delete_rule_removes_rule_metadata_but_not_expenses(client, fake_db):
    _login(client, uid=7)
    r = client.post("/recurring/delete/4")
    assert r.status_code == 302
    sqls = [sql for sql, _ in fake_db.calls]
    assert any(sql.startswith("DELETE FROM recurring_rules") for sql in sqls)
    assert any("DELETE o FROM recurring_occurrences" in sql for sql in sqls)
    assert any("DELETE s FROM occurrence_skips" in sql for sql in sqls)
    assert not any("DELETE e FROM expenses" in sql for sql in sqls)
    assert all(4 in params and 7 in params
               for sql, params in fake_db.calls if sql.startswith("DELETE"))
    assert fake_db.commit_count == 1


def test_recurring_requires_login_and_mutations_are_post_only(client):
    assert client.get("/recurring").status_code == 302
    assert client.get("/recurring").headers["Location"].endswith("/login")
    for path in ("/recurring/pause/1", "/recurring/delete/1", "/recurring/skip/1"):
        r = client.post(path)
        assert r.status_code == 302
        assert r.headers["Location"].endswith("/login")
        assert client.get(path).status_code == 405


def test_recurring_post_routes_require_csrf_tokens(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    for path in ("/recurring/pause/1", "/recurring/delete/1", "/recurring/skip/1"):
        assert client.post(path, data={"month": 3, "year": 2026}).status_code == 400


def test_recurring_page_renders_csrf_protected_forms(app, client, fake_db, monkeypatch):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    _serve_by_sql(monkeypatch, fake_db, fetchall={
        "FROM recurring_occurrences o JOIN recurring_rules r": [
            (9, date(2026, 3, 1), 4, "Rent"),
        ],
        "FROM recurring_rules WHERE user_id=%s ORDER BY": [
            (4, "Rent", "1000.00", "Bills", date(2026, 1, 5), 1),
            (5, "Gym", "20.00", "Health", date(2026, 2, 1), 0),
        ],
    })
    r = client.get("/recurring")
    assert r.status_code == 200
    body = r.data.decode()
    assert "Rent" in body and "Gym" in body
    assert 'action="/recurring/pause/4"' in body
    assert 'action="/recurring/delete/4"' in body
    assert 'action="/recurring/skip/9"' in body
    assert 'name="month" value="3"' in body
    assert 'name="year" value="2026"' in body
    assert body.count('name="csrf_token"') >= 3


# --- Add-form transaction ---------------------------------------------------


def test_recurring_add_is_one_commit_and_rolls_back_on_failure(app, client, fake_db, monkeypatch):
    app.config["WTF_CSRF_ENABLED"] = False
    _login(client)
    data = {"title": "Rent", "amount": "1000", "date": "2026-03-05",
            "category": "Bills", "is_recurring": "on"}

    assert client.post("/add", data=data).status_code == 302
    assert fake_db.commit_count == 1

    cursor_cls = type(fake_db.cursor())
    original_execute = cursor_cls.execute

    def flaky_execute(self, sql, params=()):
        if "INSERT INTO recurring_rules" in sql:
            raise RuntimeError("simulated failure")
        return original_execute(self, sql, params)

    fake_db.calls.clear()
    monkeypatch.setattr(cursor_cls, "execute", flaky_execute)
    with pytest.raises(RuntimeError):
        client.post("/add", data=data)
    assert fake_db.commit_count == 1      # the first request's commit, no new one
    assert fake_db.rollback_count == 1
