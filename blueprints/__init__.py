"""Blueprint registration and the shared login guard."""

from functools import wraps

from flask import redirect, request, session

# Defined before importing the blueprints: budgets/goals/profile/export import
# login_required from this package, so the name must exist during init.
def login_required(view):
    """Redirect anonymous visitors to /login before running ``view``."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            return redirect("/login")
        return view(*args, **kwargs)

    return wrapped


from .auth import auth_bp  # noqa: E402
from .budgets import budgets_bp  # noqa: E402
from .core import core_bp  # noqa: E402  (re-exported for existing imports)
from .expenses import expenses_bp  # noqa: E402
from .export import export_bp  # noqa: E402
from .goals import goals_bp  # noqa: E402
from .income import income_bp  # noqa: E402
from .profile import profile_bp  # noqa: E402
from recurring import recurring_bp  # noqa: E402

# Exactly these paths redirect anonymous visitors to /login before their
# owning blueprints are registered (Tasks 4-7).  Every other unknown URL must
# keep returning a normal 404 — this is a path allowlist, not a catch-all.
PROTECTED_PATHS = frozenset(
    {"/dashboard", "/income", "/budget", "/goals", "/profile", "/export", "/recurring"}
)

BLUEPRINTS = (
    core_bp,
    auth_bp,
    expenses_bp,
    income_bp,
    budgets_bp,
    goals_bp,
    profile_bp,
    export_bp,
    recurring_bp,
)


def register_blueprints(app):
    for blueprint in BLUEPRINTS:
        app.register_blueprint(blueprint)

    @app.errorhandler(404)
    def redirect_anonymous_to_login(error):
        if "user_id" not in session and request.path in PROTECTED_PATHS:
            return redirect("/login")
        return "Not Found", 404
