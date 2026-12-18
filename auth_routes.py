"""Authentication routes (login/logout) and simple security helpers."""

import secrets

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from db import fetch_one

auth_bp = Blueprint("auth", __name__)


def get_csrf_token():
    """Return the session CSRF token, generating one if needed."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)
    return session["csrf_token"]


def is_valid_csrf():
    """Return True if the submitted form CSRF token matches the session token."""
    submitted_token = request.form.get("csrf_token", "")
    session_token = session.get("csrf_token", "")
    if not submitted_token or not session_token:
        return False
    return secrets.compare_digest(submitted_token, session_token)


def check_access(required_role):
    """Verify the user is logged in with the required role ('club' or 'fan').

    Returns None when access is permitted, or a redirect / 403 response otherwise.
    """
    if "user_id" not in session or "role" not in session:
        flash("Please log in to continue.", "warning")
        return redirect(url_for("auth.login"))

    if session.get("role") != required_role:
        message = "Access denied. You do not have permission to view that page."
        return render_template("error.html", code=403, message=message), 403

    return None


@auth_bp.route("/")
def index():
    """Redirect logged-in users to their dashboard, or visitors to the login page."""
    if session.get("role") == "club":
        return redirect(url_for("club.club_dashboard"))
    if session.get("role") == "fan":
        return redirect(url_for("fan.fan_dashboard"))
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate a Club or Fan against the corresponding database table."""
    if request.method == "GET":
        if session.get("role") == "club":
            return redirect(url_for("club.club_dashboard"))
        if session.get("role") == "fan":
            return redirect(url_for("fan.fan_dashboard"))
        return render_template("login.html", selected_role="club", email="")

    if not is_valid_csrf():
        flash("Invalid form submission. Please try again.", "danger")
        return redirect(url_for("auth.login"))

    role = request.form.get("role", "").strip().lower()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if role not in ("club", "fan"):
        flash("Please select a valid role (Club or Fan).", "danger")
        return render_template("login.html", selected_role="club", email=email)

    if not email or not password:
        flash("Please enter both email and password.", "danger")
        return render_template("login.html", selected_role=role, email=email)

    # Use explicit if-else SQL queries rather than interpolating table names
    if role == "club":
        query = """
            SELECT club_id AS id, name, email, password_hash
            FROM CLUB
            WHERE email = %s
        """
    else:
        query = """
            SELECT fan_id AS id, name, email, password_hash
            FROM FAN
            WHERE email = %s
        """

    user = fetch_one(query, (email,))

    if user is None or not check_password_hash(user["password_hash"], password):
        flash("Invalid email, password, or role.", "danger")
        return render_template("login.html", selected_role=role, email=email)

    session.clear()
    session["user_id"] = user["id"]
    session["role"] = role
    session["name"] = user["name"]
    session["csrf_token"] = secrets.token_hex(16)

    flash(f"Welcome back, {user['name']}!", "success")
    if role == "club":
        return redirect(url_for("club.club_dashboard"))
    return redirect(url_for("fan.fan_dashboard"))


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Log out the current user by clearing the Flask session."""
    if not is_valid_csrf():
        flash("Invalid logout request.", "danger")
        return redirect(url_for("auth.index"))

    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
