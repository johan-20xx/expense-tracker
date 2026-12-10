"""Authentication, session and (transitional) profile routes.

R1: ``/profile`` lives here only until Task 6 moves it to
``blueprints/profile.py``.
"""

import random
import re

import bcrypt
from flask import Blueprint, redirect, render_template, request, session
from flask_limiter.util import get_remote_address

from db import execute, query_one
from extensions import limiter
from validators import clean_text

from . import login_required

auth_bp = Blueprint("auth", __name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CURRENCIES = ("₹", "$", "€", "£")
_THEMES = ("light", "dark")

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


def _rate_limit_key():
    """Throttle by user id when logged in, otherwise by the real client IP."""
    if "user_id" in session:
        return session["user_id"]
    return get_remote_address()


def _hash_password(raw):
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _password_matches(raw, stored):
    """Verify a password; a corrupt/legacy digest counts as a mismatch."""
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), str(stored).encode("utf-8"))
    except (ValueError, TypeError):
        return False


@auth_bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10 per minute", key_func=_rate_limit_key)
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
@limiter.limit("10 per minute", key_func=_rate_limit_key)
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
    session["user_id"] = user[0]
    session["username"] = user[1]
    session["tip"] = random.choice(TIPS)
    return redirect("/dashboard")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect("/login")


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    uid = session["user_id"]
    msg = None

    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "update":
                username = clean_text(request.form.get("username"), max_len=255, required=True)
                currency = clean_text(request.form.get("currency"), max_len=8, required=True)
                theme = clean_text(request.form.get("theme"), max_len=16, required=True)
                if currency not in _CURRENCIES or theme not in _THEMES:
                    msg = "Invalid theme"
                else:
                    execute(
                        "UPDATE users SET username=%s,currency=%s,theme=%s WHERE id=%s",
                        (username, currency, theme, uid),
                    )
                    session["username"] = username
                    msg = "✅ Profile updated!"
            elif action == "password":
                old = clean_text(request.form.get("old_password"), max_len=128, required=True)
                new = clean_text(request.form.get("new_password"), max_len=128, required=True)
                if len(new) < 8:
                    msg = "Password must be at least 8 characters long."
                else:
                    row = query_one("SELECT password FROM users WHERE id=%s", (uid,))
                    if row and _password_matches(old, row[0]):
                        execute(
                            "UPDATE users SET password=%s WHERE id=%s",
                            (_hash_password(new), uid),
                        )
                        msg = "✅ Password changed!"
                    else:
                        msg = "❌ Old password is incorrect."
        except ValueError as exc:
            msg = str(exc)

    user = query_one("SELECT * FROM users WHERE id=%s", (uid,))
    if user is None:
        session.clear()
        return redirect("/login")
    return render_template("profile.html", user=user, msg=msg)
