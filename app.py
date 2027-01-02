"""PitchPulse Flask application entry point.

Each Blueprint groups related URLs. Start with a route in one of these files.
  auth_routes.py          login and logout
  club_routes.py          fixtures and results (4), home ticket sales (8)
  fan_routes.py           fan feed (7), fixtures (4), ticket bookings (8)
  players_routes.py       player contracts and salaries (1)
  training_routes.py      training and attendance (2)
  availability_routes.py  injury and player availability (3)
  squad_routes.py         squad selection, performance and stats (5)
  scouting_routes.py      scouting, trials and transfers (6)
  shop_routes.py          merchandise and jersey orders (9)
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from flask import Flask, render_template

import config
from db import check_database
from auth_routes import auth_bp, get_csrf_token
from availability_routes import availability_bp
from club_routes import club_bp
from fan_routes import fan_bp
from players_routes import players_bp
from scouting_routes import scouting_bp
from shop_routes import shop_bp
from squad_routes import squad_bp
from training_routes import training_bp

app = Flask(__name__)
app.secret_key = config.SECRET_KEY

app.register_blueprint(auth_bp)
app.register_blueprint(club_bp)
app.register_blueprint(fan_bp)
app.register_blueprint(players_bp)
app.register_blueprint(training_bp)
app.register_blueprint(availability_bp)
app.register_blueprint(squad_bp)
app.register_blueprint(scouting_bp)
app.register_blueprint(shop_bp)


@app.context_processor
def inject_template_globals():
    """Make csrf_token available in all Jinja2 templates."""
    return {"csrf_token": get_csrf_token()}


@app.template_filter("format_time")
def format_time(value):
    """Format a MySQL TIME (timedelta) or Python time as HH:MM."""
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


@app.template_filter("format_money")
def format_money(value):
    """Format a Decimal or numeric value with two decimal places."""
    if value is None:
        return "0.00"
    return f"{Decimal(str(value)):.2f}"


@app.template_filter("format_datetime")
def format_datetime(value):
    """Format a datetime value as YYYY-MM-DD HH:MM."""
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)


@app.template_filter("format_month")
def format_month(value):
    """Format a first-of-month DATE (e.g. 2027-02-01) as 'February 2027'."""
    if value is None:
        return ""
    if isinstance(value, (date, datetime)):
        return value.strftime("%B %Y")
    return str(value)


@app.errorhandler(404)
def page_not_found(_error):
    return render_template("error.html", code=404, message="The requested page was not found."), 404


@app.errorhandler(500)
def internal_server_error(_error):
    return render_template("error.html", code=500, message="An unexpected error occurred. Please try again."), 500


if __name__ == "__main__":
    check_database()
    app.run(host="127.0.0.1", port=5000, debug=False)
