"""Monthly budget routes: one limit per user, month and year.

A POST upserts the row: the probe SELECT decides between UPDATE and INSERT, and
both writes carry ``user_id`` so a user can only ever change their own budgets.
All form values are validated before they reach MySQL, and a failed POST simply
re-renders the form with an error rather than 500-ing.
"""

from datetime import datetime

from flask import Blueprint, redirect, render_template, request, session

from db import execute, query, query_one
from validators import bounded_int, parse_amount

from . import login_required

budgets_bp = Blueprint("budgets", __name__)

_EXISTS_SQL = "SELECT id FROM budgets WHERE user_id=%s AND month=%s AND year=%s"
_UPDATE_SQL = "UPDATE budgets SET limit_amount=%s WHERE user_id=%s AND month=%s AND year=%s"
_INSERT_SQL = "INSERT INTO budgets (user_id,month,year,limit_amount) VALUES (%s,%s,%s,%s)"
_LIST_SQL = "SELECT * FROM budgets WHERE user_id=%s ORDER BY year DESC, month DESC"

_MONTH_NAMES = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _page(uid, error=None):
    """Render the budget page for ``uid``, optionally with a validation error."""
    budgets = query(_LIST_SQL, (uid,))
    return render_template(
        "budget.html",
        budgets=budgets,
        now=datetime.now(),
        mnames=_MONTH_NAMES,
        error=error,
    )


@budgets_bp.route("/budget", methods=["GET", "POST"])
@login_required
def budget():
    uid = session["user_id"]
    if request.method == "GET":
        return _page(uid)

    try:
        month = bounded_int(request.form.get("month"), 1, 12)
        year = bounded_int(request.form.get("year"), 2000, 2100)
        limit = str(parse_amount(request.form.get("limit_amount")))
    except ValueError as exc:
        return _page(uid, error=str(exc))

    if query_one(_EXISTS_SQL, (uid, month, year)):
        execute(_UPDATE_SQL, (limit, uid, month, year))
    else:
        execute(_INSERT_SQL, (uid, month, year, limit))
    return redirect("/budget")
