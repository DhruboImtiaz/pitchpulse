"""PitchPulse Flask application factory."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from flask import Flask, flash, redirect, render_template, request, url_for
import pymysql

from config import Config
from db import friendly_db_error
from blueprints.auth import auth_bp
from blueprints.contracts import contracts_bp
from blueprints.matches import matches_bp
from blueprints.tickets import tickets_bp


def format_money(value) -> str:
    if value is None:
        return "0.00"
    return f"{Decimal(str(value)):.2f}"


def format_date(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, date):
        return value.strftime("%Y-%m-%d")
    return str(value)


def format_datetime(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def format_time(value) -> str:
    if value is None:
        return ""
    if isinstance(value, timedelta):
        total_seconds = int(value.total_seconds())
        hours = (total_seconds // 3600) % 24
        minutes = (total_seconds % 3600) // 60
        return f"{hours:02d}:{minutes:02d}"
    if isinstance(value, time):
        return value.strftime("%H:%M")
    return str(value)


def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)

    # Register formatting filters
    app.jinja_env.filters["money"] = format_money
    app.jinja_env.filters["fmt_date"] = format_date
    app.jinja_env.filters["fmt_datetime"] = format_datetime
    app.jinja_env.filters["fmt_time"] = format_time

    # Register blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(contracts_bp)
    app.register_blueprint(matches_bp)
    app.register_blueprint(tickets_bp)

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("404.html"), 404

    @app.errorhandler(pymysql.err.IntegrityError)
    def handle_integrity_error(err):
        flash(friendly_db_error(err), "error")
        return redirect(request.referrer or url_for("auth.index"))

    @app.errorhandler(pymysql.MySQLError)
    def handle_mysql_error(_err):
        flash("Database error: unable to complete the operation. Check MySQL connection.", "error")
        return render_template("500.html"), 500

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
