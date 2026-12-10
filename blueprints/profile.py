"""Profile routes — the final owner of ``/profile`` (ruling R1).

The transitional route in ``blueprints/auth.py`` has been removed; login,
registration and logout stay there.  Updates are POST-only, scoped to the
session user, and password checks use bcrypt.  The read order (user row first,
then the ``get_settings`` context-processor lookup during rendering) matches
the transitional route so existing behaviour and tests are preserved.
"""

import bcrypt
from flask import Blueprint, redirect, render_template, request, session

from db import execute, query_one
from validators import clean_text

from . import login_required

profile_bp = Blueprint("profile", __name__)

_USER_SQL = "SELECT * FROM users WHERE id=%s"
_PASSWORD_SQL = "SELECT password FROM users WHERE id=%s"
_UPDATE_USER_SQL = "UPDATE users SET username=%s,currency=%s,theme=%s WHERE id=%s"
_UPDATE_PASSWORD_SQL = "UPDATE users SET password=%s WHERE id=%s"

_CURRENCIES = ("₹", "$", "€", "£")
_THEMES = ("light", "dark")


def _hash_password(raw):
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _password_matches(raw, stored):
    """Verify a password; a corrupt/legacy digest counts as a mismatch."""
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), str(stored).encode("utf-8"))
    except (ValueError, TypeError):
        return False


@profile_bp.route("/profile", methods=["GET", "POST"])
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
                if currency not in _CURRENCIES:
                    msg = "Invalid currency"
                elif theme not in _THEMES:
                    msg = "Invalid theme"
                else:
                    execute(_UPDATE_USER_SQL, (username, currency, theme, uid))
                    session["username"] = username
                    msg = "✅ Profile updated!"
            elif action == "password":
                old = clean_text(request.form.get("old_password"), max_len=128, required=True)
                new = clean_text(request.form.get("new_password"), max_len=128, required=True)
                if len(new) < 8:
                    msg = "Password must be at least 8 characters long."
                else:
                    row = query_one(_PASSWORD_SQL, (uid,))
                    if row and _password_matches(old, row[0]):
                        execute(_UPDATE_PASSWORD_SQL, (_hash_password(new), uid))
                        msg = "✅ Password changed!"
                    else:
                        msg = "❌ Old password is incorrect."
        except ValueError as exc:
            msg = str(exc)

    user = query_one(_USER_SQL, (uid,))
    if user is None:
        session.clear()
        return redirect("/login")
    return render_template("profile.html", user=user, msg=msg)
