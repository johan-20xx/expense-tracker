"""Savings-goal routes: add, update progress and delete.

Every read and write is scoped by the session's ``user_id``.  Mutations are
POST-only and each one is validated before it reaches MySQL; invalid input
re-renders the same page with an error message instead of raising a 500.
"""

from decimal import Decimal, InvalidOperation

from flask import Blueprint, redirect, render_template, request, session

from db import execute, query
from validators import bounded_int, clean_text, parse_amount, parse_date

from . import login_required

goals_bp = Blueprint("goals", __name__)

_LIST_SQL = "SELECT * FROM savings_goals WHERE user_id=%s"
_INSERT_SQL = (
    "INSERT INTO savings_goals (user_id,title,target,saved,deadline) "
    "VALUES (%s,%s,%s,%s,%s)"
)
_UPDATE_SQL = "UPDATE savings_goals SET saved=%s WHERE id=%s AND user_id=%s"
_DELETE_SQL = "DELETE FROM savings_goals WHERE id=%s AND user_id=%s"

_MAX_GOAL_ID = 2_147_483_647  # MySQL INT unsigned upper bound, minus the sign bit


def _saved_amount(raw):
    """Parse the ``saved`` field, which — unlike ``parse_amount`` — may be 0.

    A brand-new goal legitimately has nothing saved yet, so blank means zero
    and zero is accepted.  Negative values, non-numbers and more than two
    decimal places are still rejected.
    """
    text = "" if raw is None else str(raw).strip()
    if not text:
        return Decimal("0")
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid amount: {raw!r}") from exc
    if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
        raise ValueError(
            f"Amount must be non-negative with at most 2 decimal places: {raw!r}"
        )
    return amount


def _page(uid, error=None):
    goals = query(_LIST_SQL, (uid,))
    return render_template("goals.html", goals=goals, error=error)


@goals_bp.route("/goals", methods=["GET", "POST"])
@login_required
def goals():
    uid = session["user_id"]
    if request.method == "GET":
        return _page(uid)

    action = request.form.get("action")
    try:
        if action == "add":
            title = clean_text(request.form.get("title"), max_len=255, required=True)
            target = str(parse_amount(request.form.get("target")))
            saved = str(_saved_amount(request.form.get("saved")))
            deadline = request.form.get("deadline")
            deadline = parse_date(deadline).isoformat() if deadline and deadline.strip() else None
            execute(_INSERT_SQL, (uid, title, target, saved, deadline))
        elif action == "update":
            saved = str(_saved_amount(request.form.get("saved")))
            goal_id = bounded_int(request.form.get("goal_id"), 1, _MAX_GOAL_ID)
            execute(_UPDATE_SQL, (saved, goal_id, uid))
        elif action == "delete":
            goal_id = bounded_int(request.form.get("goal_id"), 1, _MAX_GOAL_ID)
            execute(_DELETE_SQL, (goal_id, uid))
        else:
            # Unknown actions were a no-op in the original route: show the list.
            return _page(uid)
    except ValueError as exc:
        return _page(uid, error=str(exc))

    return redirect("/goals")
