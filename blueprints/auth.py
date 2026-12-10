"""Authentication and session routes only.

R1: ``/profile`` is owned by ``blueprints/profile.py``; login, registration
and logout remain here.
"""

import random
import re

import bcrypt
from flask import Blueprint, redirect, render_template, request, session
from flask_limiter.util import get_remote_address

from db import execute, query_one
from extensions import limiter
from validators import clean_text

auth_bp = Blueprint("auth", __name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

TIPS = [
    "Save before you spend — pay yourself first!",
    "Track every small expense. ₹10 here, ₹20 there adds up fast.",
    "The 24-hour rule: wait a day before any non-essential purchase.",
    "Cook at home once more per week and watch your Food budget drop.",
    "Review subscriptions monthly — cancel what you don't use.",
    "Needs vs wants — ask yourself before every purchase.",
    "Set a weekly spending limit and stick to it.",
    "Automate savings so you never have to think about it.",
]


def _rate_limit_key() -> str:
    """Throttle by user id when logged in, otherwise by the real client IP.

    Always return a string: the in-memory store accepts anything hashable, but
    shared backends (Redis, Memcached) expect string keys.
    """
    if "user_id" in session:
        return str(session["user_id"])
    return get_remote_address()


def _hash_password(raw):
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _password_matches(raw, stored):
    """Verify a password; a corrupt/legacy digest counts as a mismatch."""
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), str(stored).encode("utf-8"))
    except (ValueError, TypeError):
        return False


@auth_bp.errorhandler(429)
def too_many_requests(error):
    """Re-render the throttled auth form with an error instead of a bare 429."""
    template = "register.html" if request.path.endswith("/register") else "login.html"
    return (
        render_template(
            template, error="Too many attempts. Please try again in a minute."
        ),
        429,
    )


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute", key_func=_rate_limit_key, methods=["POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    try:
        username = clean_text(request.form.get("username"), max_len=255, required=True)
        email = clean_text(request.form.get("email"), max_len=255, required=True)
        password = clean_text(request.form.get("password"), max_len=128, required=True)
    except ValueError as exc:
        return render_template("register.html", error=str(exc))

    errors = []
    if not _EMAIL_RE.fullmatch(email):
        errors.append("Please enter a valid email address.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters long.")
    if errors:
        return render_template("register.html", error=" ".join(errors))

    try:
        execute(
            "INSERT INTO users (username, email, password) VALUES (%s,%s,%s)",
            (username, email, _hash_password(password)),
        )
    except Exception:
        return render_template("register.html", error="Email already registered.")
    return redirect("/login")


@auth_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", key_func=_rate_limit_key, methods=["POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    try:
        email = clean_text(request.form.get("email"), max_len=255, required=True)
        password = clean_text(request.form.get("password"), max_len=128, required=True)
    except ValueError:
        return render_template("login.html", error="Invalid email or password.")

    user = query_one("SELECT * FROM users WHERE email = %s", (email,))
    if not user or not _password_matches(password, user[3]):
        return render_template("login.html", error="Invalid email or password.")

    # Never keep pre-login session state (or a fixation-prone session id).
    session.clear()
    # A browser-session cookie alone would ignore PERMANENT_SESSION_LIFETIME;
    # marking it permanent gives the cookie its enforced 12-hour expiry.
    session.permanent = True
    session["user_id"] = user[0]
    session["username"] = user[1]
    session["tip"] = random.choice(TIPS)
    return redirect("/dashboard")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/login")
