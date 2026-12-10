"""Unit tests for the pure dashboard-summary and pagination helpers."""

from decimal import Decimal

import pytest

from analytics import paginate, summarize


# Brief-mandated tests (verbatim).


def test_summarize_uses_all_expenses_not_filtered_rows():
    rows = [(1, 1, "a", 100, "Food", "2026-03-01", "", "", "", 0),
            (2, 1, "b", 50, "Travel", "2026-03-02", "", "", "", 0)]
    result = summarize(rows, 200, 120, 50, 3, 2026, "₹")
    assert result["total"] == 150
    assert result["savings"] == 50
    assert result["over_budget"] is True


def test_paginate_clamps_page():
    rows, info = paginate(list(range(45)), 99, 20)
    assert rows == [40, 41, 42, 43, 44]
    assert info["pages"] == 3


# Edge cases for the same helpers.


def test_summarize_returns_all_documented_keys():
    result = summarize([], None, None, None, 3, 2026, "₹")
    assert set(result) == {
        "total", "cat_labels", "cat_values", "trend_labels", "trend_values",
        "insights", "savings", "most_spent", "over_budget",
    }


def test_summarize_handles_empty_rows_and_missing_money():
    result = summarize([], None, None, None, 3, 2026, "₹")
    assert result["total"] == 0
    assert isinstance(result["total"], Decimal)
    assert result["cat_labels"] == []
    assert result["cat_values"] == []
    assert result["trend_labels"] == []
    assert result["trend_values"] == []
    assert result["insights"] == []
    assert result["savings"] is None
    assert result["most_spent"] is None
    assert result["over_budget"] is False


def test_summarize_uses_decimal_arithmetic_and_chart_safe_values():
    rows = [
        (1, 1, "a", Decimal("0.10"), "Food", "2026-03-01", "", "", "", 0),
        (2, 1, "b", Decimal("0.20"), "Food", "2026-03-02", "", "", "", 0),
        (3, 1, "c", "0.30", "Travel", "2026-03-03", "", "", "", 0),
    ]
    result = summarize(rows, Decimal("10.00"), Decimal("0.50"), Decimal("0.60"), 3, 2026, "₹")
    assert result["total"] == Decimal("0.60")
    assert result["savings"] == Decimal("9.40")
    assert result["cat_labels"] == ["Food", "Travel"]
    assert result["cat_values"] == [0.3, 0.3]
    assert all(isinstance(v, float) for v in result["cat_values"] + result["trend_values"])
    assert result["most_spent"] == "Food"


def test_summarize_builds_chronological_trend_from_row_dates():
    rows = [
        (1, 1, "a", 10, "Food", "2026-04-01", "", "", "", 0),
        (2, 1, "b", 20, "Food", "2026-03-02", "", "", "", 0),
        (3, 1, "c", 30, "Travel", "2026-04-03", "", "", "", 0),
        (4, 1, "d", 5, "Other", "not-a-date", "", "", "", 0),
    ]
    result = summarize(rows, 0, None, 0, 4, 2026, "₹")
    assert result["trend_labels"] == ["Mar'26", "Apr'26"]
    assert result["trend_values"] == [20.0, 40.0]
    assert result["total"] == 65


def test_summarize_trend_rows_are_used_for_chart_only():
    rows = [(1, 1, "a", 10, "Food", "2026-03-01", "", "", "", 0)]
    trend_rows = [(2, 2026, Decimal("5")), (3, 2026, Decimal("10"))]
    result = summarize(rows, 0, None, 0, 3, 2026, "₹", trend_rows)
    assert result["total"] == 10
    assert result["trend_labels"] == ["Feb'26", "Mar'26"]
    assert result["trend_values"] == [5.0, 10.0]


def test_summarize_insights_cover_top_category_last_month_and_budget():
    rows = [(1, 1, "a", 100, "Food", "2026-03-01", "", "", "", 0),
            (2, 1, "b", 50, "Travel", "2026-03-02", "", "", "", 0)]
    normal = summarize(rows, 200, 120, 50, 3, 2026, "₹")
    assert any("67% on Food" in text for text in normal["insights"])
    assert any("₹100 more than last month" in text for text in normal["insights"])
    assert any("exceeded your Mar budget" in text for text in normal["insights"])

    underspent = summarize(rows, 0, 180, 200, 3, 2026, "$")
    assert any("$50 less than last month" in text for text in underspent["insights"])
    assert any("used 83% of your Mar budget" in text for text in underspent["insights"])
    assert underspent["over_budget"] is False
    assert underspent["savings"] is None


def test_paginate_first_page_and_exact_multiple():
    rows, info = paginate(list(range(45)), 1, 20)
    assert rows == list(range(20))
    assert info == {"page": 1, "pages": 3, "has_prev": False, "has_next": True}

    rows, info = paginate(list(range(40)), 2, 20)
    assert rows == list(range(20, 40))
    assert info == {"page": 2, "pages": 2, "has_prev": True, "has_next": False}


@pytest.mark.parametrize("raw_page", [0, -3, "abc", None])
def test_paginate_falls_back_to_first_page(raw_page):
    rows, info = paginate(list(range(45)), raw_page, 20)
    assert rows == list(range(20))
    assert info["page"] == 1
    assert info["has_prev"] is False
    assert info["has_next"] is True


def test_paginate_handles_empty_rows():
    rows, info = paginate([], 1, 20)
    assert rows == []
    assert info == {"page": 1, "pages": 1, "has_prev": False, "has_next": False}


def test_paginate_rejects_non_positive_page_size():
    with pytest.raises(ValueError):
        paginate(list(range(10)), 1, 0)
