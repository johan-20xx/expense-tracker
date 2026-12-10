"""Pure input validators shared by the ExpenseIQ blueprints.

Every helper raises ``ValueError`` on invalid input so callers can re-render the
form with a friendly message instead of leaking a 500.  No Flask, DB or I/O.
"""

import calendar
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

_INTEGER_RE = re.compile(r"[+-]?\d+")
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CSV_PREFIX_RE = re.compile(r"^[=+\-@]")


def parse_amount(raw) -> Decimal:
    """Return a positive ``Decimal`` with at most two decimal places.

    ``Decimal`` is used instead of ``float`` so values such as ``0.10 + 0.20``
    stay exact when they are stored or compared.  Anything else — including
    zero, negatives, non-numeric text and NaN/infinity — raises ``ValueError``.
    """
    text = "" if raw is None or isinstance(raw, bool) else str(raw).strip()
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid amount: {raw!r}") from exc
    if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -2:
        raise ValueError(f"Amount must be positive with at most 2 decimal places: {raw!r}")
    return amount


def parse_date(raw) -> date:
    """Parse a strict ISO ``YYYY-MM-DD`` string into a ``date``.

    ``date``/``datetime`` objects are accepted unchanged (as a date) so callers
    can pass values that came from the DB or from ``date.today()``.
    """
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = "" if raw is None else str(raw).strip()
    if not _ISO_DATE_RE.fullmatch(text):
        raise ValueError(f"Date must be in YYYY-MM-DD format: {raw!r}")
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"Invalid date: {raw!r}") from exc


def bounded_int(raw, low, high) -> int:
    """Parse an integer and require ``low <= value <= high``."""
    text = "" if raw is None or isinstance(raw, bool) else str(raw).strip()
    if not _INTEGER_RE.fullmatch(text):
        raise ValueError(f"Expected a whole number: {raw!r}")
    value = int(text)
    if not low <= value <= high:
        raise ValueError(f"Value must be between {low} and {high}: {raw!r}")
    return value


def clean_text(raw, max_len=255, required=False) -> str:
    """Strip outer whitespace and enforce a maximum length.

    Returns ``""`` for missing/blank optional values; a blank required value or
    an over-long value raises ``ValueError``.  Internal whitespace is left as
    the user typed it (notes may legitimately contain newlines).
    """
    text = "" if raw is None else str(raw).strip()
    if required and not text:
        raise ValueError("This field is required")
    if len(text) > max_len:
        raise ValueError(f"Must be at most {max_len} characters long")
    return text


def csv_cell(value) -> str:
    """Render a value for CSV, neutralising spreadsheet formula injection.

    Cells beginning with ``=``, ``+``, ``-`` or ``@`` (after leading whitespace)
    are prefixed with a single quote.  Leading whitespace itself is preserved.
    """
    text = "" if value is None else str(value)
    if _CSV_PREFIX_RE.match(text.lstrip()):
        return "'" + text
    return text


def clamp_day(year, month, day) -> int:
    """Clamp a day-of-month into the valid range for ``year``/``month``.

    Used for recurring expenses: the 31st of a month becomes the 28th/29th of
    February.  Uses ``calendar.monthrange`` so leap years are handled.
    """
    last_day = calendar.monthrange(int(year), int(month))[1]
    return min(max(int(day), 1), last_day)
