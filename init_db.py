"""Create the application's tables from ``schema.sql`` when requested.

Free hosts do not always give a way to import a SQL file by hand.  With
``AUTO_INIT_DB`` enabled, the app applies the idempotent ``CREATE TABLE IF
NOT EXISTS`` statements itself at startup, so an empty database becomes usable
without any manual database work.
"""

from pathlib import Path

from db import execute

SCHEMA_FILE = Path(__file__).with_name("schema.sql")


def schema_statements() -> list[str]:
    """Return the individual SQL statements in ``schema.sql``."""
    source = SCHEMA_FILE.read_text(encoding="utf-8")
    # Strip comment lines before splitting: a semicolon inside a comment would
    # otherwise be mistaken for the end of a SQL statement.
    body = "\n".join(
        line for line in source.splitlines() if not line.lstrip().startswith("--")
    )
    statements = []
    for chunk in body.split(";"):
        statement = chunk.strip()
        if statement:
            statements.append(statement)
    return statements


def ensure_schema() -> int:
    """Apply every statement in ``schema.sql``; return how many ran."""
    statements = schema_statements()
    for statement in statements:
        execute(statement)
    return len(statements)
