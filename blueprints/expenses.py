"""Expense routes: dashboard aggregation, add/edit forms and safe deletion.

The dashboard deliberately runs separate queries for separate concerns: an
unfiltered period query feeds ``analytics.summarize`` (stats and insights), a
six-month grouped query feeds only the trend chart, and a category-filtered
query feeds only the table.  This is load-bearing: ``summarize`` derives its
numbers from the rows it is given, so handing it the filtered or trend rows
would silently change the reported totals.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, current_app, redirect, render_template, request, session

from analytics import paginate, summarize
from db import execute, query, query_one
from recurring import (
    EXPENSE_INSERT_SQL,
    create_recurring_expense,
    delete_occurrence,
    expense_insert_params,
    materialize,
)
from validators import bounded_int, clean_text, parse_amount, parse_date

from . import login_required

expenses_bp = Blueprint("expenses", __name__)

_MONTH_NAMES = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)

# SQL is kept as named constants so the dashboard's two very similar period
# queries can be told apart in tests (and reviewed at a glance).
_PERIOD_SQL = (
    "SELECT * FROM expenses WHERE user_id=%s AND MONTH(date)=%s AND YEAR(date)=%s"
)
# The trend chart is a six-month series across all categories; it must never
# be derived from the single-month period rows.
_TREND_SQL = (
    "SELECT MONTH(date), YEAR(date), SUM(amount) FROM expenses "
    "WHERE user_id=%s GROUP BY YEAR(date), MONTH(date) "
    "ORDER BY YEAR(date) DESC, MONTH(date) DESC LIMIT 6"
)
_OCCURRENCE_BY_EXPENSE_SQL = (
    "SELECT o.id FROM recurring_occurrences o "
    "JOIN recurring_rules r ON r.id = o.rule_id "
    "WHERE o.expense_id = %s AND r.user_id = %s"
)
_FILTERED_SQL = _PERIOD_SQL + " AND category=%s ORDER BY date DESC"
_INCOME_SQL = (
    "SELECT SUM(amount) FROM income WHERE user_id=%s AND MONTH(date)=%s AND YEAR(date)=%s"
)
_BUDGET_SQL = "SELECT limit_amount FROM budgets WHERE user_id=%s AND month=%s AND year=%s"
_LAST_SQL = _PERIOD_SQL.replace("SELECT *", "SELECT SUM(amount)") + " LIMIT 1"
_CATEGORIES_SQL = "SELECT DISTINCT category FROM expenses WHERE user_id=%s"


def _period():
    """Return the requested month/year, falling back to today on bad input."""
    today = date.today()
    try:
        month = bounded_int(request.args.get("month"), 1, 12)
    except ValueError:
        month = today.month
    try:
        year = bounded_int(request.args.get("year"), 2000, 2100)
    except ValueError:
        year = today.year
    return month, year


def _currency(uid):
    """Currency used in insight text (the template has its own settings hook)."""
    row = query_one("SELECT currency FROM users WHERE id = %s", (uid,))
    return row[0] if row and row[0] else "₹"


def _rows_total(rows):
    """Sum the amount column of already-fetched expense rows with Decimal."""
    total = Decimal(0)
    for row in rows:
        try:
            total += Decimal(str(row[3]).strip())
        except (IndexError, InvalidOperation, TypeError, ValueError):
            continue
    return total


def _expense_fields():
    """Validate and normalize the shared add/edit form fields."""
    title = clean_text(request.form.get("title"), max_len=255, required=True)
    amount = parse_amount(request.form.get("amount"))
    spent_on = parse_date(request.form.get("date"))
    category = clean_text(request.form.get("category"), max_len=255) or "Other"
    if category == "Other":
        category = clean_text(request.form.get("custom_category"), max_len=255) or "Other"
    return {
        "title": title,
        "amount": str(amount),
        "category": category,
        "date": spent_on.isoformat(),
        "notes": clean_text(request.form.get("notes"), max_len=2000),
        "location": clean_text(request.form.get("location"), max_len=255),
        "who_paid": clean_text(request.form.get("who_paid"), max_len=255),
        "is_recurring": 1 if request.form.get("is_recurring") else 0,
    }


@expenses_bp.route("/dashboard")
@login_required
def dashboard():
    uid = session["user_id"]
    materialize(uid)
    month, year = _period()
    cat_filter = clean_text(request.args.get("category"), max_len=255) or "all"

    # Unfiltered period rows: the ONLY input to summarize()'s stats/insights.
    period_rows = query(_PERIOD_SQL, (uid, month, year))
    # Separate last-six-months series for the trend chart only (newest last).
    trend_rows = list(reversed(query(_TREND_SQL, (uid,))))
    if cat_filter == "all":
        filtered_rows = sorted(period_rows, key=lambda row: str(row[5]), reverse=True)
    else:
        # A separate query feeds the table; its result never reaches summarize.
        filtered_rows = query(_FILTERED_SQL, (uid, month, year, cat_filter))

    income_row = query_one(_INCOME_SQL, (uid, month, year))
    income_total = income_row[0] if income_row and income_row[0] is not None else 0
    budget_row = query_one(_BUDGET_SQL, (uid, month, year))
    budget = budget_row[0] if budget_row else None
    last_month, last_year = (month - 1, year) if month > 1 else (12, year - 1)
    last_row = query_one(_LAST_SQL, (uid, last_month, last_year))
    last_total = last_row[0] if last_row and last_row[0] is not None else 0
    category_rows = query(_CATEGORIES_SQL, (uid,))
    categories = sorted(str(row[0]) for row in category_rows if row and row[0] is not None)

    page_rows, page_info = paginate(
        filtered_rows, request.args.get("page", 1), current_app.config["PAGE_SIZE"]
    )
    summary = summarize(
        period_rows, income_total, budget, last_total, month, year, _currency(uid),
        trend_rows=trend_rows,
    )

    return render_template(
        "dashboard.html",
        expenses=page_rows,
        username=session.get("username", ""),
        total=summary["total"],
        income_total=income_total,
        savings=summary["savings"],
        budget=budget,
        over_budget=summary["over_budget"],
        cat_labels=summary["cat_labels"],
        cat_values=summary["cat_values"],
        trend_labels=summary["trend_labels"],
        trend_values=summary["trend_values"],
        insights=summary["insights"],
        categories=categories,
        cat_filter=cat_filter,
        month=month,
        year=year,
        most_spent=summary["most_spent"],
        tip=session.get("tip", ""),
        mnames=_MONTH_NAMES,
        table_total=_rows_total(filtered_rows),
        period_count=len(period_rows),
        filtered_count=len(filtered_rows),
        page_info=page_info,
    )


@expenses_bp.route("/add", methods=["GET", "POST"])
@login_required
def add():
    if request.method == "GET":
        materialize(session["user_id"])
        return render_template("add.html")

    try:
        fields = _expense_fields()
    except ValueError as exc:
        return render_template("add.html", error=str(exc))

    if fields["is_recurring"]:
        # One transaction: expense, rule and its first occurrence all succeed
        # together or none of them do.
        create_recurring_expense(session["user_id"], fields)
    else:
        execute(EXPENSE_INSERT_SQL, expense_insert_params(session["user_id"], fields))
    return redirect("/dashboard")


@expenses_bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit(id):
    uid = session["user_id"]
    if request.method == "POST":
        try:
            fields = _expense_fields()
        except ValueError as exc:
            return render_template("edit.html", error=str(exc), expense=None)
        execute(
            "UPDATE expenses SET title=%s,amount=%s,category=%s,date=%s,"
            "notes=%s,location=%s,who_paid=%s,is_recurring=%s WHERE id=%s AND user_id=%s",
            (
                fields["title"], fields["amount"], fields["category"], fields["date"],
                fields["notes"], fields["location"], fields["who_paid"],
                fields["is_recurring"], id, uid,
            ),
        )
        return redirect("/dashboard")

    materialize(uid)
    expense = query_one("SELECT * FROM expenses WHERE id=%s AND user_id=%s", (id, uid))
    if expense is None:
        return redirect("/dashboard")
    return render_template("edit.html", expense=expense)


@expenses_bp.route("/delete/<int:id>", methods=["POST"])
@login_required
def delete(id):
    uid = session["user_id"]
    # A generated occurrence needs its tombstone and occurrence row removed in
    # the same transaction as the expense; the shared helper is the same one
    # the /recurring/skip route uses, so both deletion paths cannot drift apart.
    occurrence = query_one(_OCCURRENCE_BY_EXPENSE_SQL, (id, uid))
    if occurrence:
        delete_occurrence(int(occurrence[0]), uid)
    else:
        execute("DELETE FROM expenses WHERE id=%s AND user_id=%s", (id, uid))
    return redirect("/dashboard")
