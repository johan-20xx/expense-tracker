"""ExpenseIQ application factory."""

import os
import secrets
import sys

# Use the pure-Python MySQL driver when it is installed. It speaks the same
# API as MySQLdb, so the app works on hosts where native MySQL client headers
# are unavailable. Locally, MySQLdb is used when PyMySQL is not installed.
try:
    import pymysql

    pymysql.install_as_MySQLdb()
except ImportError:
    pass

from flask import Flask, session
from flask_wtf.csrf import CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix

from blueprints import register_blueprints
from config import Config
from db import query_one
from extensions import csrf, limiter, mysql


def get_settings():
    """Currency/theme for the current user, used by the templates."""
    if "user_id" not in session:
        return {"currency": "₹", "theme": "light"}
    row = query_one(
        "SELECT currency, theme FROM users WHERE id = %s", (session["user_id"],)
    )
    return {
        "currency": row[0] if row else "₹",
        "theme": row[1] if row and len(row) > 1 else "light",
    }


def create_app(config_object=Config, fake_db=None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_object)

    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        print(
            "WARNING: SECRET_KEY is not set; generated a random key. "
            "Sessions will reset on restart. Set SECRET_KEY in the environment.",
            file=sys.stderr,
        )

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1)

    mysql.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    if fake_db is not None:
        app.extensions["fake_db"] = fake_db

    if app.config.get("AUTO_INIT_DB"):
        from init_db import ensure_schema

        with app.app_context():
            ensure_schema()

    @app.context_processor
    def inject_settings():
        return dict(settings=get_settings())

    @app.errorhandler(CSRFError)
    def handle_csrf_error(error):
        return "Invalid or missing CSRF token", 400

    register_blueprints(app)
    return app


if __name__ == "__main__":
    create_app().run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False,
        use_reloader=False,
    )
