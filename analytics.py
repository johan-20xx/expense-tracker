"""Pure dashboard aggregation and pagination helpers.

These functions know nothing about Flask or MySQL: callers hand in the rows
already fetched from the DB.  Money is summed with ``Decimal`` to avoid float
drift; the chart series are cast to ``float`` because the dashboard template
passes them through Jinja's ``tojson`` filter, which cannot serialize Decimal.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

_MONTH_NAMES = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)
_ISO_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _money(value) -> Decimal:
    """Coerce a DB/aggregate value to a finite Decimal (missing means zero)."""
    if value is None:
        return Decimal(0)
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(0)
    return amount if amount.is_finite() else Decimal(0)


def summarize(
    all_exp, income_total, budget, last_total, month, year, currency,
    trend_rows=None,
) -> dict:
    """Build the unfiltered period summary used by the dashboard stats/charts.

    ``all_exp`` rows follow ``SELECT * FROM expenses`` order: the amount is at
    index 3, the category at index 4 and the ISO date at index 5.  Totals,
    category breakdown and insights come from *all* rows passed in, never
    from a category-filtered subset.

    The trend chart is a different series: it covers the last six months, not
    just the requested period.  When ``trend_rows`` is supplied it is a list of
    ``(month, year, total)`` triples from that separate query; without it the
    trend falls back to the dates in ``all_exp`` for direct callers.
    """
    total = Decimal(0)
    cat_totals = {}
    trend_totals = {}

    for row in all_exp or ():
        amount = _money(row[3])
        total += amount

        category = row[4]
        cat_totals[category] = cat_totals.get(category, Decimal(0)) + amount

        if trend_rows is None:
            raw_date = "" if row[5] is None else str(row[5])[:10]
            if _ISO_DATE_RE.fullmatch(raw_date):
                try:
                    parsed = date.fromisoformat(raw_date)
                except ValueError:
                    pass
                else:
                    key = (parsed.year, parsed.month)
                    trend_totals[key] = trend_totals.get(key, Decimal(0)) + amount

    if trend_rows is not None:
        for row in trend_rows:
            try:
                key = (int(row[1]), int(row[0]))  # query returns (month, year, total)
            except (IndexError, TypeError, ValueError):
                continue
            trend_totals[key] = trend_totals.get(key, Decimal(0)) + _money(row[2])

    cat_labels = list(cat_totals)
    # Chart libraries (and Jinja's tojson filter) need plain numbers.
    cat_values = [float(cat_totals[label]) for label in cat_labels]

    trend_keys = sorted(trend_totals)
    trend_labels = [
        f"{_MONTH_NAMES[m - 1]}'{str(y)[-2:]}" for y, m in trend_keys
        if 1 <= m <= 12
    ]
    trend_values = [float(trend_totals[key]) for key in trend_keys if 1 <= key[1] <= 12]

    income = _money(income_total)
    limit = _money(budget)
    last = _money(last_total)
    savings = income - total if income else None
    over_budget = bool(limit and total > limit)
    most_spent = max(cat_totals, key=cat_totals.get) if cat_totals else None

    try:
        month_number = int(month)
    except (TypeError, ValueError):
        month_number = 0
    month_name = _MONTH_NAMES[month_number - 1] if 1 <= month_number <= 12 else ""

    symbol = "" if currency is None else str(currency)
    insights = []
    if cat_totals and total > 0:
        share = cat_totals[most_spent] / total * 100
        insights.append(f"You spent {share:.0f}% on {most_spent} this month 🏷️")
    if last:
        diff = total - last
        if diff > 0:
            insights.append(f"You spent {symbol}{abs(diff):.0f} more than last month 📈")
        elif diff < 0:
            insights.append(f"Great! You spent {symbol}{abs(diff):.0f} less than last month 📉")
    if limit and total > limit:
        insights.append(f"⚠️ You've exceeded your {month_name} budget!")
    elif limit and total >= limit * Decimal("0.8"):
        usage = total / limit * 100
        insights.append(f"⚡ You've used {usage:.0f}% of your {month_name} budget.")

    return {
        "total": total,
        "cat_labels": cat_labels,
        "cat_values": cat_values,
        "trend_labels": trend_labels,
        "trend_values": trend_values,
        "insights": insights,
        "savings": savings,
        "most_spent": most_spent,
        "over_budget": over_budget,
    }


def paginate(rows, page, page_size) -> tuple[list, dict]:
    """Return one page of ``rows`` plus navigation metadata.

    Out-of-range/blank page numbers are clamped to ``1..pages`` so a bookmark
    or hand-typed ``?page=`` can never raise.  With no rows there is still one
    (empty) page, which keeps prev/next links well-defined.
    """
    size = int(page_size)
    if size <= 0:
        raise ValueError("page_size must be positive")

    items = list(rows)
    pages = max(1, (len(items) + size - 1) // size)

    try:
        current = int(page)
    except (TypeError, ValueError):
        current = 1
    current = min(max(current, 1), pages)

    start = (current - 1) * size
    info = {
        "page": current,
        "pages": pages,
        "has_prev": current > 1,
        "has_next": current < pages,
    }
    return items[start:start + size], info
