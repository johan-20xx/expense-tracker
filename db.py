"""Small shared layer for parameterized MySQL access.

An injected fake DB (``app.extensions["fake_db"]``) is used when present so
route tests never need a real MySQL server.
"""

from flask import current_app

from extensions import mysql


def _connection():
    return current_app.extensions.get("fake_db") or mysql.connection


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
