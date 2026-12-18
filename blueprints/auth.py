"""Authentication blueprint and role-based access control decorator."""

from functools import wraps
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
import pymysql
from werkzeug.security import check_password_hash, generate_password_hash

from db import execute, friendly_db_error, query_one

auth_bp = Blueprint("auth", __name__)


def login_required(*allowed_roles):
    """Require an authenticated session and optionally restrict to specific role(s).

    Usage:
        @login_required()                # any logged-in user
        @login_required("club")          # club role only (403 for fan)
        @login_required("fan")           # fan role only (403 for club)
        @login_required("club", "fan")   # either club or fan
    """
    roles = set(allowed_roles)

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user_id = session.get("user_id")
            role = session.get("role")
            if not user_id or role not in ("club", "fan"):
                flash("Please log in to continue.", "error")
                return redirect(url_for("auth.login"))
            if roles and role not in roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


@auth_bp.route("/")
def index():
    role = session.get("role")
    if role == "club":
        return redirect(url_for("contracts.list_contracts"))
    if role == "fan":
        return redirect(url_for("matches.fixtures"))
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        role = request.form.get("role", "").strip().lower()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if role not in ("club", "fan"):
            flash("Please select a valid role (Club or Fan).", "error")
            return render_template("login.html", role=role, email=email)

        if not email or not password:
            flash("Email and password are required.", "error")
            return render_template("login.html", role=role, email=email)

        if role == "club":
            user = query_one(
                "SELECT club_id AS id, name, email, password_hash FROM clubs WHERE email = %s",
                (email,),
            )
        else:
            user = query_one(
                "SELECT fan_id AS id, name, email, password_hash FROM fans WHERE email = %s",
                (email,),
            )

        if not user or not check_password_hash(user["password_hash"], password):
            flash("Invalid email, password, or role.", "error")
            return render_template("login.html", role=role, email=email)

        session.clear()
        session["role"] = role
        session["user_id"] = user["id"]
        session["user_name"] = user["name"]
        flash(f"Welcome back, {user['name']}!", "success")

        if role == "club":
            return redirect(url_for("contracts.list_contracts"))
        return redirect(url_for("matches.fixtures"))

    return render_template("login.html", role="club", email="")


@auth_bp.route("/register/fan", methods=["GET", "POST"])
def register_fan():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not email:
            flash("Name and email are required.", "error")
            return render_template("register_fan.html", name=name, email=email)
        if len(name) > 100 or len(email) > 120:
            flash("Name or email exceeds maximum allowed length.", "error")
            return render_template("register_fan.html", name=name, email=email)
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return render_template("register_fan.html", name=name, email=email)

        pw_hash = generate_password_hash(password)
        try:
            execute(
                "INSERT INTO fans (name, email, password_hash) VALUES (%s, %s, %s)",
                (name, email, pw_hash),
            )
        except pymysql.err.IntegrityError as exc:
            flash(friendly_db_error(exc), "error")
            return render_template("register_fan.html", name=name, email=email)

        flash("Fan account registered! Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("register_fan.html", name="", email="")


@auth_bp.route("/register/club", methods=["GET", "POST"])
def register_club():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        city = request.form.get("city", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not name or not city or not email:
            flash("Club name, city, and email are required.", "error")
            return render_template("register_club.html", name=name, city=city, email=email)
        if len(name) > 100 or len(city) > 80 or len(email) > 120:
            flash("One or more fields exceed maximum allowed length.", "error")
            return render_template("register_club.html", name=name, city=city, email=email)
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "error")
            return render_template("register_club.html", name=name, city=city, email=email)

        pw_hash = generate_password_hash(password)
        try:
            execute(
                "INSERT INTO clubs (name, city, email, password_hash) VALUES (%s, %s, %s, %s)",
                (name, city, email, pw_hash),
            )
        except pymysql.err.IntegrityError as exc:
            flash(friendly_db_error(exc), "error")
            return render_template("register_club.html", name=name, city=city, email=email)

        flash("Club account registered! Please log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("register_club.html", name="", city="", email="")


@auth_bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("auth.login"))
