"""Route-level tests for the expenses blueprint."""

import re
from datetime import date
from decimal import Decimal

from flask import template_rendered

# Brief-mandated tests (verbatim).


def test_cross_user_mutation_is_noop(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    fake_db.results = [(7, 1, "x", 10, "Food", "2026-03-01", "", "", "", 0)]
    client.post("/delete/7")
    sql, params = fake_db.calls[-1]
    assert "user_id=%s" in sql and params[-1] == 1


def test_filtered_table_unfiltered_summary(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    with client:
        r = client.get("/dashboard?month=3&year=2026&category=Food")
    assert b"Total Spent" in r.data
    # summary values come from the unfiltered query, table rows from the filtered one
    assert any("AND category=%s" in sql for sql, _ in fake_db.calls)
    assert any("AND category=%s" not in sql for sql, _ in fake_db.calls)


def test_invalid_inputs_do_not_500(client, fake_db):
    with client.session_transaction() as s:
        s["user_id"] = 1
    assert client.get("/dashboard?month=99").status_code in (200, 302)
    assert client.post("/add", data={"title": "x", "amount": "abc", "date": "bad"}).status_code == 200


# --- Edge cases -----------------------------------------------------------
#
# Deferred Task 1 finding: FakeCursor.fetchall() drains the whole shared
# ``results`` queue no matter which SELECT ran.  A dashboard test needs
# different rows for the period summary and the filtered table, so the helper
# below dispatches on the SQL that ``FakeCursor.execute`` has already
# recorded in ``fake_db.calls[-1]``.  This keeps call recording intact and
# avoids relying on query order or on a leaky shared queue.  More specific
# SQL fragments go first in the mapping; ``fetchone`` defaults to None.


def _login(client, uid=1):
    with client.session_transaction() as s:
        s["user_id"] = uid
        s["username"] = "u"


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


def _expense(i, amount=10, category="Food", day="2026-03-01", title=None):
    return (
        i, 1, title or f"Expense {i}", Decimal(str(amount)), category, day,
        "", "", "", 0,
    )


def test_summary_uses_unfiltered_rows_and_table_uses_filtered_rows(client, fake_db, monkeypatch):
    _login(client)
    unfiltered = [
        _expense(1, "100.00", "Food", title="Food only"),
        _expense(2, "50.00", "Travel", title="Travel hidden"),
    ]
    _serve_by_sql(monkeypatch, fake_db, fetchall={
        # Specific fragment first: the filtered SQL also contains the period one.
        "AND category=%s ORDER BY date DESC": [unfiltered[0]],
        "AND MONTH(date)=%s AND YEAR(date)=%s": unfiltered,
    })
    r = client.get("/dashboard?month=3&year=2026&category=Food")
    assert r.status_code == 200
    assert b"Total Spent" in r.data
    assert "\u20b9150" in r.data.decode()  # unfiltered stat total, not 100
    assert b"Food only" in r.data          # filtered table row
    assert b"Travel hidden" not in r.data  # excluded only from the table
    assert b"100.00" in r.data             # table's own filtered total
    assert b"Showing 1 of 1 in Food" in r.data
    # Two period rows but only one filtered row: the stat card follows the
    # unfiltered period, the "Showing" line follows the filtered table.
    transactions = re.search(
        rb"Transactions</div>\s*<div class=\"stat-value\">(\d+)</div>", r.data
    )
    assert transactions and transactions.group(1) == b"2"


def test_pagination_links_and_page_bounds(client, fake_db, monkeypatch):
    _login(client)
    rows = [_expense(i, 1, title=f"Expense {i}") for i in range(25)]
    _serve_by_sql(monkeypatch, fake_db, fetchall={
        "AND MONTH(date)=%s AND YEAR(date)=%s": rows,
    })
    first = client.get("/dashboard?month=3&year=2026&page=1")
    assert first.status_code == 200
    assert b"Expense 0</strong>" in first.data
    assert b"Expense 19</strong>" in first.data
    assert b"Expense 20</strong>" not in first.data
    assert b"Next" in first.data
    assert b"Showing 20 of 25" in first.data

    second = client.get("/dashboard?month=3&year=2026&page=2")
    assert second.status_code == 200
    assert b"Expense 20</strong>" in second.data
    assert b"Expense 24</strong>" in second.data
    assert b"Previous" in second.data
    assert b"Page 2 of 2" in second.data

    clamped = client.get("/dashboard?month=3&year=2026&page=99")
    assert clamped.status_code == 200
    assert b"Expense 20</strong>" in clamped.data


def test_cross_user_edit_get_and_post_are_scoped(client, fake_db, monkeypatch):
    _login(client)
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        "SELECT * FROM expenses WHERE id=%s AND user_id=%s": None,
    })
    denied = client.get("/edit/7")
    assert denied.status_code == 302  # another user's row is invisible
    selects = [c for c in fake_db.calls if "FROM expenses WHERE id=%s AND user_id=%s" in c[0]]
    assert selects and selects[-1][1] == (7, 1)

    fake_db.calls.clear()
    r = client.post(
        "/edit/7",
        data={"title": "x", "amount": "10", "date": "2026-03-01", "category": "Food"},
    )
    assert r.status_code == 302
    updates = [c for c in fake_db.calls if c[0].startswith("UPDATE expenses")]
    assert updates and updates[-1][1][-2:] == (7, 1)


def test_add_inserts_validated_values(client, fake_db):
    _login(client)
    r = client.post("/add", data={
        "title": "  Lunch  ", "amount": "10.50", "date": "2026-03-01",
        "category": "Other", "custom_category": " Gaming ", "notes": " note ",
        "location": "Cafe", "who_paid": "Me", "is_recurring": "on",
    })
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/dashboard")
    inserts = [c for c in fake_db.calls if c[0].startswith("INSERT INTO expenses")]
    assert len(inserts) == 1
    params = inserts[0][1]
    assert params[:5] == (1, "Lunch", "10.50", "Gaming", "2026-03-01")
    assert params[-1] == 1
    assert fake_db.commit_count == 1


def test_add_rejects_nonpositive_amount_without_insert(client, fake_db):
    _login(client)
    r = client.post("/add", data={"title": "x", "amount": "0", "date": "2026-03-01"})
    assert r.status_code == 200
    assert b"Amount must be positive" in r.data
    assert not [c for c in fake_db.calls if c[0].startswith("INSERT INTO expenses")]


def test_edit_rejects_bad_date_without_update(client, fake_db):
    _login(client)
    r = client.post("/edit/7", data={"title": "x", "amount": "5", "date": "not-a-date"})
    assert r.status_code == 200
    assert not [c for c in fake_db.calls if c[0].startswith("UPDATE expenses")]


def test_invalid_month_and_year_fall_back_to_today(client, fake_db):
    _login(client)
    assert client.get("/dashboard?month=99&year=abc").status_code == 200
    today = date.today()
    period_calls = [
        c for c in fake_db.calls
        if c[0] == "SELECT * FROM expenses WHERE user_id=%s AND MONTH(date)=%s AND YEAR(date)=%s"
    ]
    assert period_calls
    assert any(params[1:] == (today.month, today.year) for _, params in period_calls)


def test_dashboard_calls_the_recurring_stub(client, monkeypatch):
    import blueprints.expenses as expenses

    _login(client)
    seen = []
    monkeypatch.setattr(expenses, "materialize", seen.append)
    assert client.get("/dashboard").status_code == 200
    assert seen == [1]


def test_expenses_routes_require_login_and_delete_is_post_only(client):
    for path in ("/dashboard", "/add", "/edit/7"):
        r = client.get(path)
        assert r.status_code == 302
        assert r.headers["Location"].endswith("/login")
    assert client.post("/delete/7").status_code == 302
    assert client.get("/delete/7").status_code == 405


def test_expense_post_routes_reject_missing_csrf_token(app, client):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    assert client.post("/add", data={"title": "x"}).status_code == 400
    assert client.post("/edit/7", data={"title": "x"}).status_code == 400
    assert client.post("/delete/7").status_code == 400


def test_dashboard_trend_uses_separate_six_month_query(app, client, fake_db, monkeypatch):
    """The chart must span several months even when the period query has one.

    A single-month period query is correct for stats and the table, but feeding
    only those rows to ``summarize`` regresses the Monthly Trend to one bar.
    """
    _login(client)
    march = [_expense(1, "20.00", "Travel", "2026-03-04", title="March only")]
    trend = [(2, 2026, Decimal("5.00")), (3, 2026, Decimal("20.00"))]
    _serve_by_sql(monkeypatch, fake_db, fetchall={
        "GROUP BY YEAR(date), MONTH(date)": trend,
        "AND MONTH(date)=%s AND YEAR(date)=%s": march,
    })
    captured = {}

    def capture(sender, template, context, **extra):
        if template.name == "dashboard.html":
            captured.update(context)

    with template_rendered.connected_to(capture, app):
        r = client.get("/dashboard?month=3&year=2026")

    assert r.status_code == 200
    assert len(captured["trend_labels"]) > 1
    assert captured["trend_labels"] == ["Feb'26", "Mar'26"]
    assert captured["trend_values"] == [5.0, 20.0]
    assert captured["total"] == Decimal("20.00")  # totals still use period rows only
    assert any("GROUP BY YEAR(date), MONTH(date)" in sql for sql, _ in fake_db.calls)


def test_deleting_generated_expense_removes_occurrence_and_records_skip(client, fake_db, monkeypatch):
    """Deleting a generated expense through Del must not leave an orphan.

    The tombstone, expense delete and occurrence delete belong to one scoped
    transaction, shared with /recurring/skip so both paths stay identical.
    """
    _login(client, uid=7)
    _serve_by_sql(monkeypatch, fake_db, fetchone={
        "WHERE o.expense_id = %s AND r.user_id = %s": (9,),
    })
    occurrences = {9}
    cursor_cls = type(fake_db.cursor())
    original_execute = cursor_cls.execute

    def tracking_execute(self, sql, params=()):
        result = original_execute(self, sql, params)
        if sql.startswith("DELETE FROM recurring_occurrences"):
            occurrences.discard(params[0])
        return result

    monkeypatch.setattr(cursor_cls, "execute", tracking_execute)

    r = client.post("/delete/7")
    assert r.status_code == 302
    assert occurrences == set()  # the occurrence row is gone, not dangling
    skips = [c for c in fake_db.calls if "INSERT INTO occurrence_skips" in c[0]]
    assert len(skips) == 1 and skips[0][1] == (9, 7)
    expense_deletes = [c for c in fake_db.calls if c[0].startswith("DELETE e FROM expenses")]
    assert len(expense_deletes) == 1 and expense_deletes[0][1] == (9, 7)
    assert not [c for c in fake_db.calls if c[0].startswith("DELETE FROM expenses WHERE id=%s")]
    assert fake_db.commit_count == 1


def test_expense_post_forms_render_csrf_tokens(app, client, fake_db, monkeypatch):
    app.config["WTF_CSRF_ENABLED"] = True
    _login(client)
    _serve_by_sql(monkeypatch, fake_db,
                  fetchall={"AND MONTH(date)=%s AND YEAR(date)=%s": [_expense(7)]},
                  fetchone={"SELECT * FROM expenses WHERE id=%s AND user_id=%s": _expense(7)})
    dashboard = client.get("/dashboard?month=3&year=2026").data
    assert re.search(
        rb'<form method="POST" action="/delete/7"[^>]*>\s*'
        rb'<input type="hidden" name="csrf_token"', dashboard
    )
    add_form = client.get("/add").data
    assert re.search(rb'<form method="POST" action="/add"[^>]*>\s*'
                     rb'<input type="hidden" name="csrf_token"', add_form)
    edit_form = client.get("/edit/7").data
    assert re.search(rb'<form method="POST"[^>]*>\s*'
                     rb'<input type="hidden" name="csrf_token"', edit_form)
