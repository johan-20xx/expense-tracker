"""Blueprint registration. Later tasks add their blueprints to BLUEPRINTS."""

from flask import Blueprint, redirect

core_bp = Blueprint("core", __name__)


@core_bp.route("/")
def index():
    return redirect("/login")


BLUEPRINTS = (core_bp,)


def register_blueprints(app):
    for blueprint in BLUEPRINTS:
        app.register_blueprint(blueprint)
