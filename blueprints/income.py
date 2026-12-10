"""Income routes: add, edit, delete and a paginated list.

Every read and write is scoped by ``user_id`` from the session.  Form input is
validated with the shared ``validators`` before it reaches MySQL, and the list
uses ``analytics.paginate`` so long histories never render in one page.
"""

from decimal import Decimal, InvalidOperation

from flask import Blueprint, current_app, redirect, render_template, request, session

from analytics import paginate
from db import execute, query, query_one
from validators import clean_text, parse_amount, parse_date

from . import login_required

income_bp = Blueprint("income", __name__)

_INCOME_SQL = "SELECT * FROM income WHERE user_id=%s ORDER BY date DESC"
_INCOME_ONE_SQL = "SELECT * FROM income WHERE id=%s AND user_id=%s"


def _income_fields():
    """Validate and normalize the shared add/edit form fields."""
    return {
        "title": clean_text(request.form.get("title"), max_len=255, required=True),
        "amount": str(parse_amount(request.form.get("amount"))),
        "source": clean_text(request.form.get("source"), max_len=255),
        "date": parse_date(request.form.get("date")).isoformat(),
    }


def _rows_total(rows):
    """Sum the amount of every row (not just the current page) with Decimal."""
    total = Decimal(0)
    for row in rows:
        try:
            total += Decimal(str(row[3]).strip())
        except (IndexError, InvalidOperation, TypeError, ValueError):
            continue
    return total


def _list_page(uid, error=None):
    """Render the income list, optionally carrying a validation error."""
    rows = query(_INCOME_SQL, (uid,))
    page_rows, page_info = paginate(
        rows, request.args.get("page", 1), current_app.config["PAGE_SIZE"]
    )
    return render_template(
        "income.html",
        incomes=page_rows,
        income_count=len(rows),
        total=_rows_total(rows),
        page_info=page_info,
        error=error,
    )


@income_bp.route("/income", methods=["GET", "POST"])
@login_required
def income():
    uid = session["user_id"]
    if request.method == "GET":
        return _list_page(uid)

    try:
        fields = _income_fields()
    except ValueError as exc:
        return _list_page(uid, error=str(exc))

    execute(
        "INSERT INTO income (user_id,title,amount,source,date) VALUES (%s,%s,%s,%s,%s)",
        (uid, fields["title"], fields["amount"], fields["source"], fields["date"]),
    )
    return redirect("/income")


@income_bp.route("/income/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit_income(id):
    uid = session["user_id"]
    if request.method == "POST":
        try:
            fields = _income_fields()
        except ValueError as exc:
            row = query_one(_INCOME_ONE_SQL, (id, uid))
            return render_template("income_edit.html", error=str(exc), income=row)
        execute(
            "UPDATE income SET title=%s,amount=%s,source=%s,date=%s "
            "WHERE id=%s AND user_id=%s",
            (
                fields["title"], fields["amount"], fields["source"], fields["date"],
                id, uid,
            ),
        )
        return redirect("/income")

    income_row = query_one(_INCOME_ONE_SQL, (id, uid))
    if income_row is None:
        return redirect("/income")
    return render_template("income_edit.html", income=income_row)


@income_bp.route("/delete_income/<int:id>", methods=["POST"])
@login_required
def delete_income(id):
    execute(
        "DELETE FROM income WHERE id=%s AND user_id=%s", (id, session["user_id"])
    )
    return redirect("/income")
