"""Unit tests for the pure input-validation helpers."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from validators import (
    bounded_int,
    clean_text,
    clamp_day,
    csv_cell,
    parse_amount,
    parse_date,
)


# Brief-mandated tests (verbatim).


def test_parse_amount_rejects_garbage():
    with pytest.raises(ValueError):
        parse_amount("12.345")


def test_bounded_int_rejects_out_of_range():
    with pytest.raises(ValueError):
        bounded_int("99", 1, 12)


def test_csv_formula_escaping():
    assert csv_cell("=SUM(A1)") == "'=SUM(A1)"
    assert csv_cell("-1") == "'-1"


def test_clamp_day_handles_february():
    assert clamp_day(2026, 2, 31) == 28


# Edge cases for the same helpers.


def test_parse_amount_accepts_valid_values_as_decimal():
    assert parse_amount("12.34") == Decimal("12.34")
    assert parse_amount("  7 ") == Decimal(7)
    assert parse_amount(5) == Decimal(5)
    assert parse_amount(Decimal("0.05")) == Decimal("0.05")
    assert isinstance(parse_amount("1"), Decimal)


@pytest.mark.parametrize("raw", ["0", "-1", "-0.01", "", "abc", None, "NaN", "Infinity"])
def test_parse_amount_rejects_non_positive_or_non_numeric(raw):
    with pytest.raises(ValueError):
        parse_amount(raw)


def test_parse_date_accepts_iso_and_rejects_bad_dates():
    assert parse_date("2026-03-01") == date(2026, 3, 1)
    assert parse_date(" 2026-12-31 ") == date(2026, 12, 31)
    assert parse_date(date(2024, 2, 29)) == date(2024, 2, 29)
    for raw in ("2026-02-30", "2026-3-1", "01/03/2026", "", None):
        with pytest.raises(ValueError):
            parse_date(raw)


def test_bounded_int_accepts_boundaries_and_rejects_non_integers():
    assert bounded_int("1", 1, 12) == 1
    assert bounded_int(12, 1, 12) == 12
    assert bounded_int(" 5 ", 1, 12) == 5
    for raw in ("0", "abc", "3.5", None):
        with pytest.raises(ValueError):
            bounded_int(raw, 1, 12)


def test_clean_text_strips_and_enforces_length_and_required():
    assert clean_text("  hello  world ") == "hello  world"
    assert clean_text(None) == ""
    assert clean_text("   ") == ""
    assert clean_text("a" * 5, max_len=5) == "a" * 5
    with pytest.raises(ValueError):
        clean_text("  ", required=True)
    with pytest.raises(ValueError):
        clean_text("abcdef", max_len=5)


def test_csv_cell_escapes_all_dangerous_prefixes_after_whitespace():
    assert csv_cell("+1") == "'+1"
    assert csv_cell("@cmd") == "'@cmd"
    assert csv_cell("  =SUM(A1)") == "'  =SUM(A1)"
    assert csv_cell(Decimal("-2.50")) == "'-2.50"
    assert csv_cell("") == ""
    assert csv_cell(None) == ""
    assert csv_cell("Food") == "Food"


def test_clamp_day_handles_leap_year_and_low_values():
    assert clamp_day(2024, 2, 31) == 29
    assert clamp_day(2026, 4, 31) == 30
    assert clamp_day(2026, 3, 0) == 1
    assert clamp_day(2026, 3, 15) == 15
    assert parse_date("2026-02-28") == datetime(2026, 2, 28).date()
