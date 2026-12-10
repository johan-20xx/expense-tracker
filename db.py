"""Small shared layer for parameterized MySQL access.

An injected fake DB (``app.extensions["fake_db"]``) is used when present so
route tests never need a real MySQL server.
"""

from contextlib import contextmanager

from flask import current_app

from extensions import mysql


def _connection():
    connection = current_app.extensions.get("fake_db") or mysql.connection
    # Serverless databases close idle connections; reconnect transparently so a
    # quiet site does not fail on the first request after a long gap.
    if connection is not None and hasattr(connection, "ping"):
        try:
            connection.ping(reconnect=True)
        except Exception:
            mysql.connect()
            connection = current_app.extensions.get("fake_db") or mysql.connection
    return connection


def query(sql, params=()) -> list[tuple]:
    """Return every row produced by a SELECT statement."""
    connection = _connection()
    cur = connection.cursor()
    try:
        cur.execute(sql, params)
        return list(cur.fetchall())
    finally:
        cur.close()


def query_one(sql, params=()) -> tuple | None:
    """Return the first row of a SELECT statement, or ``None``."""
    connection = _connection()
    cur = connection.cursor()
    try:
        cur.execute(sql, params)
        return cur.fetchone()
    finally:
        cur.close()


def execute(sql, params=()) -> int:
    """Run a write statement, commit, and return its insert id or row count."""
    connection = _connection()
    cur = connection.cursor()
    try:
        cur.execute(sql, params)
        result = int(cur.lastrowid or 0) or int(cur.rowcount or 0)
    finally:
        cur.close()
    connection.commit()
    return result


@contextmanager
def transaction():
    """Yield one cursor for a multi-statement write and commit it once.

    ``execute()`` commits each statement immediately, which would leave a
    half-created rule if a later statement failed.  This narrow helper is used
    only by the recurring-feature writes: it commits once on success and rolls
    the whole unit back on any failure (including a failed commit).
    """
    connection = _connection()
    cur = connection.cursor()
    try:
        try:
            yield cur
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    finally:
        cur.close()
