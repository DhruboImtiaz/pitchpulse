"""Club routes: Dashboard, Feature 4 (Matches & Results), and Feature 8 (Ticket Sales)."""

from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, fetch_one

club_bp = Blueprint("club", __name__)

# Limits matching MySQL column types: DECIMAL(10, 2) and INT UNSIGNED
MAX_TICKET_PRICE = Decimal("99999999.99")
MAX_INT_UNSIGNED = 4294967295


def get_club_upcoming_matches(club_id):
    """Fetch upcoming accepted matches (home or away) for a club, joining CLUB twice."""
    query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.ticket_price,
            m.capacity,
            m.home_club_id,
            m.away_club_id,
            home.name AS home_club_name,
            away.name AS away_club_name
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE m.request_status = 'Accepted'
          AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
          AND m.home_score IS NULL
          AND m.away_score IS NULL
          AND (m.home_club_id = %s OR m.away_club_id = %s)
        ORDER BY m.match_date ASC, m.kickoff_time ASC
    """
    return fetch_all(query, (club_id, club_id))


def handle_match_decision(match_id, new_status):
    """Accept or reject an incoming pending match request for the logged-in away club."""
    access_error = check_access("club")
    if access_error:
        return access_error

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("club.match_requests"))

    club_id = session["user_id"]
    match_query = """
        SELECT
            match_id,
            away_club_id,
            request_status,
            (TIMESTAMP(match_date, kickoff_time) > NOW()) AS is_future
        FROM `MATCH`
        WHERE match_id = %s
    """
    match = fetch_one(match_query, (match_id,))

    if match is None:
        flash("Match request not found.", "danger")
        return redirect(url_for("club.match_requests"))

    if match["away_club_id"] != club_id:
        message = "Only the receiving club can respond to this match request."
        return render_template("error.html", code=403, message=message), 403

    if match["request_status"] != "Pending":
        flash("This match request has already been processed.", "warning")
        return redirect(url_for("club.match_requests"))

    if new_status == "Accepted" and not match["is_future"]:
        flash("Cannot accept an expired match request whose kickoff time has passed.", "danger")
        return redirect(url_for("club.match_requests"))

    try:
        if new_status == "Accepted":
            update_query = """
                UPDATE `MATCH`
                SET request_status = 'Accepted'
                WHERE match_id = %s
                  AND away_club_id = %s
                  AND request_status = 'Pending'
                  AND TIMESTAMP(match_date, kickoff_time) > NOW()
            """
            updated = execute_write(update_query, (match_id, club_id))
            if updated == 1:
                flash("Match request accepted! The fixture is now confirmed.", "success")
            else:
                flash("Match request could not be accepted.", "warning")
        else:
            update_query = """
                UPDATE `MATCH`
                SET request_status = 'Rejected'
                WHERE match_id = %s
                  AND away_club_id = %s
                  AND request_status = 'Pending'
            """
            updated = execute_write(update_query, (match_id, club_id))
            if updated == 1:
                flash("Match request rejected.", "info")
            else:
                flash("Match request could not be rejected.", "warning")
    except mysql.connector.Error:
        flash("Database error while updating match request.", "danger")

    return redirect(url_for("club.match_requests"))


@club_bp.route("/club/dashboard")
def club_dashboard():
    """Display summary statistics and upcoming matches for the logged-in club."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    upcoming_matches = get_club_upcoming_matches(club_id)
    upcoming_count = len(upcoming_matches)

    pending_query = """
        SELECT COUNT(*) AS pending_count
        FROM `MATCH`
        WHERE away_club_id = %s
          AND request_status = 'Pending'
    """
    pending_count = fetch_one(pending_query, (club_id,))["pending_count"]

    tickets_sold_query = """
        SELECT COALESCE(SUM(tb.quantity), 0) AS total_tickets_sold
        FROM `MATCH` AS m
        LEFT JOIN TICKET_BOOKING AS tb
            ON m.match_id = tb.match_id AND tb.status = 'Booked'
        WHERE m.home_club_id = %s
          AND m.request_status = 'Accepted'
    """
    total_tickets_sold = fetch_one(tickets_sold_query, (club_id,))["total_tickets_sold"]

    expiring_contracts_query = """
        SELECT COUNT(*) AS expiring_count
        FROM CONTRACT
        WHERE club_id = %s
          AND status = 'Active'
          AND start_date <= CURDATE()
          AND end_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL 30 DAY)
    """
    expiring_contracts_count = fetch_one(expiring_contracts_query, (club_id,))["expiring_count"]

    next_training_query = """
        SELECT session_id, session_date, start_time, end_time, location, focus
        FROM TRAINING_SESSION
        WHERE club_id = %s
          AND TIMESTAMP(session_date, start_time) > NOW()
        ORDER BY session_date ASC, start_time ASC
        LIMIT 1
    """
    next_training = fetch_one(next_training_query, (club_id,))

    return render_template(
        "club_dashboard.html",
        upcoming_count=upcoming_count,
        pending_count=pending_count,
        total_tickets_sold=total_tickets_sold,
        upcoming_matches=upcoming_matches,
        expiring_contracts_count=expiring_contracts_count,
        next_training=next_training,
    )


@club_bp.route("/club/matches/create", methods=["GET", "POST"])
def create_match():
    """Allow the logged-in club (home club) to send a new match request."""
    access_error = check_access("club")
    if access_error:
        return access_error

    home_club_id = session["user_id"]
    opponents = fetch_all(
        "SELECT club_id, name, city FROM CLUB WHERE club_id <> %s ORDER BY name ASC",
        (home_club_id,),
    )
    form_data = {
        "away_club_id": "",
        "match_date": "",
        "kickoff_time": "19:00",
        "venue": "",
        "ticket_price": "",
        "capacity": "",
    }

    if request.method == "GET":
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if not is_valid_csrf():
        flash("Invalid form submission. Please try again.", "danger")
        return redirect(url_for("club.create_match"))

    form_data = {
        "away_club_id": request.form.get("away_club_id", "").strip(),
        "match_date": request.form.get("match_date", "").strip(),
        "kickoff_time": request.form.get("kickoff_time", "").strip(),
        "venue": request.form.get("venue", "").strip(),
        "ticket_price": request.form.get("ticket_price", "").strip(),
        "capacity": request.form.get("capacity", "").strip(),
    }

    # 1. Validate opponent club
    try:
        away_club_id = int(form_data["away_club_id"])
    except ValueError:
        flash("Please select a valid opponent club.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if away_club_id == home_club_id:
        flash("A club cannot create a match against itself.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if fetch_one("SELECT club_id FROM CLUB WHERE club_id = %s", (away_club_id,)) is None:
        flash("The selected opponent club does not exist.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    # 2. Validate match date and kickoff time (must be in the future)
    try:
        match_date_obj = date.fromisoformat(form_data["match_date"])
        kickoff_time_obj = time.fromisoformat(form_data["kickoff_time"])
    except ValueError:
        flash("Please provide a valid match date and kickoff time.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if datetime.combine(match_date_obj, kickoff_time_obj) <= datetime.now():
        flash("Match date and kickoff time must be in the future.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    # 3. Validate venue (VARCHAR(150))
    venue = form_data["venue"]
    if not venue or len(venue) > 150:
        flash("Venue is required and must be 150 characters or fewer.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    # 4. Validate ticket price against DECIMAL(10, 2) range and precision
    try:
        ticket_price = Decimal(form_data["ticket_price"])
    except InvalidOperation:
        flash("Please enter a valid ticket price.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if not ticket_price.is_finite() or ticket_price < Decimal("0.00"):
        flash("Ticket price cannot be negative.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if ticket_price > MAX_TICKET_PRICE:
        flash(f"Ticket price cannot exceed {MAX_TICKET_PRICE}.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if ticket_price.as_tuple().exponent < -2:
        flash("Ticket price can have at most 2 decimal places.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    # 5. Validate stadium capacity against INT UNSIGNED range (1 .. 4294967295)
    try:
        capacity = int(form_data["capacity"])
    except ValueError:
        flash("Please enter a valid whole number for stadium capacity.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    if capacity <= 0 or capacity > MAX_INT_UNSIGNED:
        flash(f"Stadium capacity must be between 1 and {MAX_INT_UNSIGNED}.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    # 6. Prevent identical duplicate Pending or Accepted match requests
    duplicate_query = """
        SELECT match_id
        FROM `MATCH`
        WHERE home_club_id = %s
          AND away_club_id = %s
          AND match_date = %s
          AND kickoff_time = %s
          AND request_status IN ('Pending', 'Accepted')
    """
    existing = fetch_one(duplicate_query, (home_club_id, away_club_id, match_date_obj, kickoff_time_obj))
    if existing is not None:
        flash(
            "An identical Pending or Accepted match request already exists for this opponent, date, and kickoff time.",
            "danger",
        )
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    insert_query = """
        INSERT INTO `MATCH` (
            match_date, kickoff_time, venue, request_status,
            ticket_price, capacity, home_club_id, away_club_id
        )
        VALUES (%s, %s, %s, 'Pending', %s, %s, %s, %s)
    """
    try:
        execute_write(
            insert_query,
            (match_date_obj, kickoff_time_obj, venue, ticket_price, capacity, home_club_id, away_club_id),
        )
    except mysql.connector.Error:
        flash("Could not create match request due to a database validation error.", "danger")
        return render_template("create_match.html", opponents=opponents, form_data=form_data)

    flash("Match request sent successfully (Status: Pending).", "success")
    return redirect(url_for("club.match_requests"))


@club_bp.route("/club/requests")
def match_requests():
    """Display incoming pending requests and outgoing requests for the logged-in club."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]

    incoming_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.ticket_price,
            m.capacity,
            home.name AS home_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()) AS is_expired
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        WHERE m.away_club_id = %s
          AND m.request_status = 'Pending'
        ORDER BY m.match_date ASC, m.kickoff_time ASC
    """
    incoming_requests = fetch_all(incoming_query, (club_id,))

    outgoing_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.request_status,
            m.ticket_price,
            m.capacity,
            away.name AS away_club_name
        FROM `MATCH` AS m
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE m.home_club_id = %s
        ORDER BY m.match_date DESC, m.kickoff_time DESC
    """
    outgoing_requests = fetch_all(outgoing_query, (club_id,))

    return render_template(
        "match_requests.html",
        incoming_requests=incoming_requests,
        outgoing_requests=outgoing_requests,
    )


@club_bp.route("/club/requests/<int:match_id>/accept", methods=["POST"])
def accept_match_request(match_id):
    """Accept an incoming pending match request."""
    return handle_match_decision(match_id, "Accepted")


@club_bp.route("/club/requests/<int:match_id>/reject", methods=["POST"])
def reject_match_request(match_id):
    """Reject an incoming pending match request."""
    return handle_match_decision(match_id, "Rejected")


@club_bp.route("/club/matches")
def club_matches():
    """Display the club's accepted matches grouped into Upcoming, Awaiting Results, and Completed."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    upcoming_matches = get_club_upcoming_matches(club_id)

    awaiting_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.home_club_id,
            m.away_club_id,
            home.name AS home_club_name,
            away.name AS away_club_name
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE m.request_status = 'Accepted'
          AND TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()
          AND m.home_score IS NULL
          AND m.away_score IS NULL
          AND (m.home_club_id = %s OR m.away_club_id = %s)
        ORDER BY m.match_date DESC, m.kickoff_time DESC
    """
    awaiting_matches = fetch_all(awaiting_query, (club_id, club_id))

    completed_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.home_score,
            m.away_score,
            m.home_club_id,
            m.away_club_id,
            home.name AS home_club_name,
            away.name AS away_club_name
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE m.request_status = 'Accepted'
          AND m.home_score IS NOT NULL
          AND m.away_score IS NOT NULL
          AND (m.home_club_id = %s OR m.away_club_id = %s)
        ORDER BY m.match_date DESC, m.kickoff_time DESC
    """
    completed_matches = fetch_all(completed_query, (club_id, club_id))

    return render_template(
        "club_matches.html",
        upcoming_matches=upcoming_matches,
        awaiting_matches=awaiting_matches,
        completed_matches=completed_matches,
        club_id=club_id,
    )


@club_bp.route("/club/matches/<int:match_id>/result", methods=["GET", "POST"])
def record_result(match_id):
    """Allow the home club to record the final score of an accepted past match."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    match_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.request_status,
            m.home_score,
            m.away_score,
            m.home_club_id,
            m.away_club_id,
            home.name AS home_club_name,
            away.name AS away_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()) AS kickoff_passed
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE m.match_id = %s
    """
    match = fetch_one(match_query, (match_id,))

    if match is None:
        return render_template("error.html", code=404, message="Match not found."), 404

    if match["home_club_id"] != club_id:
        message = "Only the home club can record the official match result."
        return render_template("error.html", code=403, message=message), 403

    if match["request_status"] != "Accepted":
        flash("Results can only be recorded for accepted matches.", "danger")
        return redirect(url_for("club.club_matches"))

    if not match["kickoff_passed"]:
        flash("You cannot record a result before the scheduled kickoff time.", "danger")
        return redirect(url_for("club.club_matches"))

    if match["home_score"] is not None or match["away_score"] is not None:
        flash("The result for this match has already been recorded.", "warning")
        return redirect(url_for("club.club_matches"))

    if request.method == "GET":
        return render_template("record_result.html", match=match)

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("club.record_result", match_id=match_id))

    try:
        home_score = int(request.form.get("home_score", "").strip())
        away_score = int(request.form.get("away_score", "").strip())
    except ValueError:
        flash("Both home and away scores must be valid integers.", "danger")
        return render_template("record_result.html", match=match)

    # TINYINT UNSIGNED accepts integers from 0 to 255
    if home_score < 0 or home_score > 255 or away_score < 0 or away_score > 255:
        flash("Scores must be between 0 and 255.", "danger")
        return render_template("record_result.html", match=match)

    update_query = """
        UPDATE `MATCH`
        SET home_score = %s, away_score = %s
        WHERE match_id = %s
          AND home_club_id = %s
          AND request_status = 'Accepted'
          AND home_score IS NULL
          AND away_score IS NULL
          AND TIMESTAMP(match_date, kickoff_time) <= NOW()
    """
    try:
        updated = execute_write(update_query, (home_score, away_score, match_id, club_id))
    except mysql.connector.Error:
        flash("Database error while saving match result.", "danger")
        return redirect(url_for("club.club_matches"))

    if updated == 1:
        flash(
            f"Result recorded: {match['home_club_name']} {home_score} - {away_score} {match['away_club_name']}.",
            "success",
        )
    else:
        flash("Result could not be saved. It may have already been recorded.", "warning")

    return redirect(url_for("club.club_matches"))


@club_bp.route("/club/ticket-sales")
def ticket_sales():
    """Display ticket sales and active revenue summary for the club's accepted home matches."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]

    # LEFT JOIN keeps matches with zero bookings; tb.status = 'Booked' in ON excludes cancelled tickets
    sales_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.ticket_price,
            m.capacity,
            away.name AS away_club_name,
            COALESCE(SUM(tb.quantity), 0) AS booked_tickets,
            m.capacity - COALESCE(SUM(tb.quantity), 0) AS remaining_tickets,
            COALESCE(SUM(tb.quantity * tb.unit_price), 0.00) AS total_revenue
        FROM `MATCH` AS m
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        LEFT JOIN TICKET_BOOKING AS tb
            ON m.match_id = tb.match_id AND tb.status = 'Booked'
        WHERE m.home_club_id = %s
          AND m.request_status = 'Accepted'
        GROUP BY
            m.match_id, m.match_date, m.kickoff_time, m.venue,
            m.ticket_price, m.capacity, away.name
        ORDER BY m.match_date DESC, m.kickoff_time DESC
    """
    sales_rows = fetch_all(sales_query, (club_id,))

    grand_total_booked = 0
    grand_total_revenue = Decimal("0.00")
    for row in sales_rows:
        grand_total_booked += int(row["booked_tickets"])
        grand_total_revenue += Decimal(str(row["total_revenue"]))

    return render_template(
        "ticket_sales.html",
        sales_rows=sales_rows,
        grand_total_booked=grand_total_booked,
        grand_total_revenue=grand_total_revenue,
    )
