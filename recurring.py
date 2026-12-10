"""Recurring expenses: rule materialization and the manage blueprint.

New rules come only from the Add Expense checkbox (see ``expenses.add``).
Expense rows that already carry ``is_recurring=1`` are standalone historical
rows: they are never scanned or backfilled into rules here, which would
double-count the current month.

SQL shapes (the authoritative definitions land in ``schema.sql`` in Task 8):

* ``recurring_rules`` — id, user_id, title, amount, category, notes, location,
  who_paid, start_date, active.
* ``recurring_occurrences`` — id, rule_id, occurrence_month (first of month),
  expense_id; unique ``(rule_id, occurrence_month)``.
* ``occurrence_skips`` — id, rule_id, month (first of month); unique
  ``(rule_id, month)``.  A row is a tombstone: that month must never be
  regenerated after the user deletes its occurrence.
"""

from datetime import date

from flask import (
    Blueprint,
    abort,
    redirect,
    render_template,
    request,
    session,
)

from db import execute, query, transaction
from validators import bounded_int, clamp_day, parse_date

recurring_bp = Blueprint("recurring", __name__)

# Shared with expenses.add so both insert paths use the identical statement
# shape.  The recurring path needs it inside its own transaction.
EXPENSE_INSERT_SQL = (
    "INSERT INTO expenses (user_id,title,amount,category,date,notes,location,who_paid,is_recurring) "
    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
)

_RULE_INSERT_SQL = (
    "INSERT INTO recurring_rules "
    "(user_id,title,amount,category,notes,location,who_paid,start_date,active) "
    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1)"
)
_OCCURRENCE_INSERT_SQL = (
    "INSERT INTO recurring_occurrences (rule_id, occurrence_month, expense_id) "
    "VALUES (%s,%s,%s)"
)

_ACTIVE_RULES_SQL = (
    "SELECT id, title, amount, category, notes, location, who_paid, start_date "
    "FROM recurring_rules WHERE user_id=%s AND active=1"
)
_EXISTING_OCCURRENCES_SQL = (
    "SELECT occurrence_month FROM recurring_occurrences WHERE rule_id=%s"
)
_SKIPPED_MONTHS_SQL = "SELECT month FROM occurrence_skips WHERE rule_id=%s"

_RULES_PAGE_SQL = (
    "SELECT id, title, amount, category, start_date, active "
    "FROM recurring_rules WHERE user_id=%s ORDER BY id DESC"
)
_OCCURRENCES_PAGE_SQL = (
    "SELECT o.id, o.occurrence_month, o.rule_id, r.title "
    "FROM recurring_occurrences o JOIN recurring_rules r ON r.id = o.rule_id "
    "WHERE r.user_id = %s ORDER BY o.occurrence_month DESC"
)

_PAUSE_SQL = "UPDATE recurring_rules SET active=0 WHERE id=%s AND user_id=%s"

# One occurrence deletion is one transaction shared by /recurring/skip and by
# the dashboard's Del button: tombstone the month, delete its expense, then
# delete the occurrence row itself.  All three writes are scoped through the
# owning rule, so a guessed or cross-user occurrence id cannot mutate anything.
# The multi-table DELETE avoids MySQL's "can't specify target table" error for
# a self-subquery.
# The tombstone month is taken from the occurrence's own
# ``o.occurrence_month`` (joined through its rule), so a crafted or
# mismatched month/year form value can never tombstone the wrong month.
_SKIP_INSERT_SQL = (
    "INSERT INTO occurrence_skips (rule_id, month) "
    "SELECT r.id, o.occurrence_month FROM recurring_occurrences o "
    "JOIN recurring_rules r ON r.id = o.rule_id "
    "WHERE o.id = %s AND r.user_id = %s"
)
_SKIP_EXPENSE_DELETE_SQL = (
    "DELETE e FROM expenses e "
    "JOIN recurring_occurrences o ON o.expense_id = e.id "
    "JOIN recurring_rules r ON r.id = o.rule_id "
    "WHERE o.id = %s AND r.user_id = %s"
)
_SKIP_OCCURRENCE_DELETE_SQL = (
    "DELETE FROM recurring_occurrences WHERE id = %s "
    "AND rule_id IN (SELECT id FROM recurring_rules WHERE user_id=%s)"
)

_DELETE_RULE_OCCURRENCES_SQL = (
    "DELETE o FROM recurring_occurrences o "
    "JOIN recurring_rules r ON r.id = o.rule_id "
    "WHERE o.rule_id = %s AND r.user_id = %s"
)
_DELETE_RULE_SKIPS_SQL = (
    "DELETE s FROM occurrence_skips s "
    "JOIN recurring_rules r ON r.id = s.rule_id "
    "WHERE s.rule_id = %s AND r.user_id = %s"
)
_DELETE_RULE_SQL = "DELETE FROM recurring_rules WHERE id = %s AND user_id = %s"


def _today() -> date:
    """Current date, kept in one place so tests can freeze the month."""
    return date.today()


def occurrence_dates(start_date: date, through_month: date) -> list[date]:
    """One date per month from ``start_date`` through ``through_month``.

    The original day-of-month is clamped to the last valid day of each month
    (31 January → 28/29 February → 31 March).  A month ending before the start
    month produces an empty list.
    """
    start = parse_date(start_date)
    end = parse_date(through_month)
    year, month = start.year, start.month
    end_key = (end.year, end.month)
    dates = []
    while (year, month) <= end_key:
        dates.append(date(year, month, clamp_day(year, month, start.day)))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return dates


def expense_insert_params(user_id: int, fields: dict) -> tuple:
    """Parameters for ``EXPENSE_INSERT_SQL`` from validated form/rule fields."""
    return (
        user_id,
        fields["title"],
        fields["amount"],
        fields["category"],
        fields["date"],
        fields["notes"],
        fields["location"],
        fields["who_paid"],
        fields["is_recurring"],
    )


def _month_key(value) -> tuple[int, int]:
    """Normalize a DB month/date value to ``(year, month)``."""
    if hasattr(value, "year") and hasattr(value, "month"):
        return (int(value.year), int(value.month))
    parsed = parse_date(str(value)[:10])
    return (parsed.year, parsed.month)


def _month_start(day: date) -> str:
    return day.replace(day=1).isoformat()


def create_recurring_expense(user_id: int, fields: dict) -> None:
    """Insert the expense, its rule and the first occurrence atomically.

    The rule id is read from the cursor that just inserted it (not from
    ``db.execute()``'s return value, which can be stale).  If any insert
    fails, ``db.transaction()`` rolls all three back.
    """
    with transaction() as cur:
        cur.execute(EXPENSE_INSERT_SQL, expense_insert_params(user_id, fields))
        expense_id = int(cur.lastrowid or 0)
        cur.execute(
            _RULE_INSERT_SQL,
            (
                user_id, fields["title"], fields["amount"], fields["category"],
                fields["notes"], fields["location"], fields["who_paid"], fields["date"],
            ),
        )
        rule_id = int(cur.lastrowid or 0)
        cur.execute(
            _OCCURRENCE_INSERT_SQL,
            (rule_id, _month_start(parse_date(fields["date"])), expense_id),
        )


def materialize(user_id: int) -> None:
    """Insert missing occurrences for the user's active rules this month.

    Existing ``(rule_id, occurrence_month)`` rows and ``occurrence_skips``
    tombstones are honoured, so reloading a page never duplicates or revives a
    deleted occurrence.  Legacy ``is_recurring=1`` expenses are not consulted.
    """
    today = _today()
    for rule in query(_ACTIVE_RULES_SQL, (user_id,)):
        try:
            rule_id = int(rule[0])
            start = parse_date(rule[7])
        except (IndexError, TypeError, ValueError):
            continue  # ignore malformed rule rows rather than break the page

        existing = {
            _month_key(row[0])
            for row in query(_EXISTING_OCCURRENCES_SQL, (rule_id,))
            if row and row[0] is not None
        }
        skipped = {
            _month_key(row[0])
            for row in query(_SKIPPED_MONTHS_SQL, (rule_id,))
            if row and row[0] is not None
        }

        for occurrence in occurrence_dates(start, today):
            key = (occurrence.year, occurrence.month)
            if key in existing or key in skipped:
                continue
            fields = {
                "title": rule[1],
                "amount": rule[2],
                "category": rule[3],
                "notes": rule[4],
                "location": rule[5],
                "who_paid": rule[6],
                "date": occurrence.isoformat(),
                "is_recurring": 1,
            }
            with transaction() as cur:
                cur.execute(EXPENSE_INSERT_SQL, expense_insert_params(user_id, fields))
                expense_id = int(cur.lastrowid or 0)
                cur.execute(
                    _OCCURRENCE_INSERT_SQL,
                    (rule_id, _month_start(occurrence), expense_id),
                )
            existing.add(key)


# ``login_required`` is imported after the module-level helpers above so that
# importing this module first does not create a circular import: the
# blueprints package (imported here) pulls ``recurring`` names from
# ``expenses.py`` while this module is still initializing.
from blueprints import login_required


@recurring_bp.route("/recurring")
@login_required
def manage():
    """Show the user's rules and generated occurrences with manage actions."""
    uid = session["user_id"]
    materialize(uid)

    rules = [
        {
            "id": row[0],
            "title": row[1],
            "amount": row[2],
            "category": row[3],
            "start_date": row[4],
            "active": bool(row[5]),
        }
        for row in query(_RULES_PAGE_SQL, (uid,))
    ]
    occurrences = []
    for row in query(_OCCURRENCES_PAGE_SQL, (uid,)):
        month = parse_date(row[1])
        occurrences.append({
            "id": row[0],
            "month": month.month,
            "year": month.year,
            "label": month.strftime("%b %Y"),
            "title": row[3],
        })
    return render_template("recurring.html", rules=rules, occurrences=occurrences)


@recurring_bp.route("/recurring/pause/<int:id>", methods=["POST"])
@login_required
def pause(id):
    execute(_PAUSE_SQL, (id, session["user_id"]))
    return redirect("/recurring")


@recurring_bp.route("/recurring/delete/<int:id>", methods=["POST"])
@login_required
def delete_rule(id):
    """Delete a rule and its metadata; historical expense rows stay intact."""
    uid = session["user_id"]
    with transaction() as cur:
        cur.execute(_DELETE_RULE_OCCURRENCES_SQL, (id, uid))
        cur.execute(_DELETE_RULE_SKIPS_SQL, (id, uid))
        cur.execute(_DELETE_RULE_SQL, (id, uid))
    return redirect("/recurring")


def delete_occurrence(occurrence_id, user_id) -> None:
    """Tombstone, expense delete and occurrence delete in one transaction.

    Used by both ``/recurring/skip`` and the dashboard's ``/delete`` so a
    deleted generated month can never be regenerated or left orphaned.
    """
    with transaction() as cur:
        cur.execute(_SKIP_INSERT_SQL, (occurrence_id, user_id))
        cur.execute(_SKIP_EXPENSE_DELETE_SQL, (occurrence_id, user_id))
        cur.execute(_SKIP_OCCURRENCE_DELETE_SQL, (occurrence_id, user_id))


@recurring_bp.route("/recurring/skip/<int:id>", methods=["POST"])
@login_required
def skip(id):
    """Tombstone one occurrence month, then delete its expense and tracker row."""
    # month/year are still validated (the form contract), but the tombstone
    # month is taken from the occurrence's own ``occurrence_month``.
    try:
        bounded_int(request.form.get("month"), 1, 12)
        bounded_int(request.form.get("year"), 2000, 2100)
    except ValueError:
        abort(400)
    delete_occurrence(id, session["user_id"])
    return redirect("/recurring")
