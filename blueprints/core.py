"""Core, unauthenticated routes."""

from flask import Blueprint, redirect

core_bp = Blueprint("core", __name__)


@core_bp.route("/")
def index():
    return redirect("/login")
