"""Application configuration, driven by Railway environment variables."""

import os
from datetime import timedelta


def _env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or None

    MYSQL_HOST = os.environ.get("MYSQLHOST", "localhost")
    MYSQL_USER = os.environ.get("MYSQLUSER", "root")
    MYSQL_PASSWORD = os.environ.get("MYSQLPASSWORD", "your_local_password")
    MYSQL_DB = os.environ.get("MYSQLDATABASE", "expense_tracker")
    MYSQL_PORT = int(os.environ.get("MYSQLPORT") or 3306)
    MYSQL_CONNECT_TIMEOUT = int(os.environ.get("MYSQL_CONNECT_TIMEOUT") or 10)

    # Managed MySQL-compatible hosts (e.g. TiDB Cloud) require TLS. When a CA
    # certificate path is supplied, pass it through to the MySQL driver.
    MYSQL_CUSTOM_OPTIONS = {}
    if os.environ.get("MYSQL_SSL_CA"):
        MYSQL_CUSTOM_OPTIONS = {"ssl": {"ca": os.environ["MYSQL_SSL_CA"]}}

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env_flag("SESSION_COOKIE_SECURE")
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)

    WTF_CSRF_ENABLED = True
    PAGE_SIZE = 20
    AUTO_INIT_DB = _env_flag("AUTO_INIT_DB")
