"""Guard that ``schema.sql`` stays authoritative for every blueprint column.

The app uses raw SQL and several ``SELECT *`` rows are read by positional
index (auth/profile, expense/income/budget/goal templates), so both the
presence *and* the physical order of columns are load-bearing.  Keeping this
contract in a test means a future schema edit cannot silently break a route.
"""

import re
from pathlib import Path

import pytest

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schema.sql"
_SCHEMA = _SCHEMA_PATH.read_text(encoding="utf-8")

# Every column any blueprint or template reads, in physical table order.
_EXPECTED_COLUMNS = {
    "users": ["id", "username", "email", "password", "currency", "theme"],
    "expenses": [
        "id", "user_id", "title", "amount", "category", "date",
        "notes", "location", "who_paid", "is_recurring",
    ],
    "income": ["id", "user_id", "title", "amount", "source", "date"],
    "budgets": ["id", "user_id", "month", "year", "limit_amount"],
    "savings_goals": ["id", "user_id", "title", "target", "saved", "deadline"],
    "recurring_rules": [
        "id", "user_id", "title", "amount", "category", "notes",
        "location", "who_paid", "start_date", "active",
    ],
    "recurring_occurrences": ["id", "rule_id", "occurrence_month", "expense_id"],
    "occurrence_skips": ["id", "rule_id", "month"],
}

# Unique keys the application logic depends on for correctness (not just speed).
_EXPECTED_UNIQUE_KEYS = {
    "users": {"email"},
    "budgets": {"user_id", "month", "year"},
    "recurring_occurrences": {"rule_id", "occurrence_month"},
    "occurrence_skips": {"rule_id", "month"},
}


def _table_block(table):
    marker = f"CREATE TABLE IF NOT EXISTS `{table}`"
    assert marker in _SCHEMA, f"{table} is missing from schema.sql"
    start = _SCHEMA.index(marker)
    # Slice up to the next CREATE (or EOF): a semicolon inside a SQL comment
    # must not truncate the block before its unique keys.
    next_create = _SCHEMA.find("CREATE TABLE IF NOT EXISTS", start + len(marker))
    return _SCHEMA[start : next_create if next_create != -1 else len(_SCHEMA)]


@pytest.mark.parametrize("table,columns", _EXPECTED_COLUMNS.items())
def test_schema_columns_match_positional_reads(table, columns):
    block = _table_block(table)
    positions = [block.find(f"`{column}`") for column in columns]
    assert all(position >= 0 for position in positions), f"missing column in {table}"
    assert positions == sorted(positions), f"column order is wrong in {table}"


@pytest.mark.parametrize("table,columns", _EXPECTED_UNIQUE_KEYS.items())
def test_schema_has_required_unique_key(table, columns):
    block = _table_block(table)
    keys = re.findall(r"UNIQUE\s+KEY\s+`?\w+`?\s*\(([^)]+)\)", block, re.IGNORECASE)
    defined = [
        {part.strip().strip("`").lower() for part in key.split(",")} for key in keys
    ]
    assert any(columns <= actual for actual in defined), (
        f"{table} is missing UNIQUE {sorted(columns)}"
    )
