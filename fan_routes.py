"""Fan routes: Dashboard / Feed (Feature 7), Matches (Feature 4), and Tickets (Feature 8)."""

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, fetch_one, get_db_connection

fan_bp = Blueprint("fan", __name__)

# Upper bound for TICKET_BOOKING.quantity (INT UNSIGNED)
MAX_INT_UNSIGNED = 4294967295


def get_fan_matches(fan_id=None):
    """Return upcoming fixtures and results, optionally limited to followed clubs."""
    # The Matches page passes None. The dashboard passes the logged-in fan's ID.
    # EXISTS asks a yes/no question, so following both teams still gives one row.
    # The first placeholder enables the filter. The second identifies the fan.
    filters = (fan_id, fan_id)
    upcoming_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.ticket_price,
            m.capacity,
            home.name AS home_club_name,
            away.name AS away_club_name,
            COALESCE(SUM(tb.quantity), 0) AS booked_tickets,
            m.capacity - COALESCE(SUM(tb.quantity), 0) AS remaining_tickets
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        LEFT JOIN TICKET_BOOKING AS tb
            ON m.match_id = tb.match_id AND tb.status = 'Booked'
        WHERE m.request_status = 'Accepted'
          AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
          AND m.home_score IS NULL
          AND m.away_score IS NULL
          AND (%s IS NULL OR EXISTS (
              SELECT 1
              FROM FOLLOWS AS f
              WHERE f.fan_id = %s
                AND (f.club_id = m.home_club_id OR f.club_id = m.away_club_id)
          ))
        GROUP BY
            m.match_id, m.match_date, m.kickoff_time, m.venue,
            m.ticket_price, m.capacity, home.name, away.name
        ORDER BY m.match_date ASC, m.kickoff_time ASC
    """
    upcoming = fetch_all(upcoming_query, filters)

    results_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.home_score,
            m.away_score,
            home.name AS home_club_name,
            away.name AS away_club_name
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE m.request_status = 'Accepted'
          AND m.home_score IS NOT NULL
          AND m.away_score IS NOT NULL
          AND (%s IS NULL OR EXISTS (
              SELECT 1
              FROM FOLLOWS AS f
              WHERE f.fan_id = %s
                AND (f.club_id = m.home_club_id OR f.club_id = m.away_club_id)
          ))
        ORDER BY m.match_date DESC, m.kickoff_time DESC
    """
    results = fetch_all(results_query, filters)
    return upcoming, results


# Feature 7 — Following and the personal feed

@fan_bp.route("/fan/dashboard")
def fan_dashboard():
    """Display the personalized Fan Feed (fixtures and results for followed clubs)."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    fan_id = session["user_id"]

    followed_count = fetch_one(
        "SELECT COUNT(*) AS followed_count FROM FOLLOWS WHERE fan_id = %s",
        (fan_id,),
    )["followed_count"]

    active_bookings_query = """
        SELECT COUNT(*) AS active_bookings_count
        FROM TICKET_BOOKING AS tb
        JOIN `MATCH` AS m ON tb.match_id = m.match_id
        WHERE tb.fan_id = %s
          AND tb.status = 'Booked'
          AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
    """
    active_bookings_count = fetch_one(active_bookings_query, (fan_id,))["active_bookings_count"]

    upcoming_feed, results_feed = get_fan_matches(fan_id)
    return render_template(
        "fan_dashboard.html",
        followed_count=followed_count,
        active_bookings_count=active_bookings_count,
        upcoming_feed=upcoming_feed,
        results_feed=results_feed,
    )


@fan_bp.route("/fan/clubs")
def explore_clubs():
    """List and search all clubs by name or city, showing follow status and follower count."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    fan_id = session["user_id"]
    search_text = request.args.get("search", "").strip()
    search_pattern = f"%{search_text}%"

    # MAX is 1 if this fan appears in any of the club's follow rows.
    clubs_query = """
        SELECT
            c.club_id,
            c.name,
            c.city,
            COUNT(f.fan_id) AS follower_count,
            MAX(CASE WHEN f.fan_id = %s THEN 1 ELSE 0 END) AS is_following
        FROM CLUB AS c
        LEFT JOIN FOLLOWS AS f ON c.club_id = f.club_id
        WHERE c.name LIKE %s OR c.city LIKE %s
        GROUP BY c.club_id, c.name, c.city
        ORDER BY c.name ASC
    """
    # An empty search produces %% and matches every club.
    clubs = fetch_all(clubs_query, (fan_id, search_pattern, search_pattern))
    return render_template("explore_clubs.html", clubs=clubs, search_text=search_text)


@fan_bp.route("/fan/clubs/<int:club_id>/follow", methods=["POST"])
def follow_club(club_id):
    """Allow the logged-in fan to follow a club."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("fan.explore_clubs"))

    # The session identifies the fan. The URL identifies the club.
    fan_id = session["user_id"]
    club = fetch_one("SELECT club_id, name FROM CLUB WHERE club_id = %s", (club_id,))
    if club is None:
        flash("Club not found.", "danger")
        return redirect(url_for("fan.explore_clubs"))

    try:
        execute_write("INSERT INTO FOLLOWS (fan_id, club_id) VALUES (%s, %s)", (fan_id, club_id))
        flash(f"You are now following {club['name']}.", "success")
    except mysql.connector.IntegrityError as error:
        if error.errno == 1062:
            flash("You are already following this club.", "info")
        else:
            flash("Could not follow club.", "danger")

    return redirect(url_for("fan.explore_clubs"))


@fan_bp.route("/fan/clubs/<int:club_id>/unfollow", methods=["POST"])
def unfollow_club(club_id):
    """Allow the logged-in fan to unfollow a club."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("fan.followed_clubs"))

    fan_id = session["user_id"]
    next_page = request.form.get("next", "following")

    try:
        deleted = execute_write(
            "DELETE FROM FOLLOWS WHERE fan_id = %s AND club_id = %s",
            (fan_id, club_id),
        )
        if deleted == 1:
            flash("You have unfollowed the club.", "info")
        else:
            flash("You were not following that club.", "warning")
    except mysql.connector.Error:
        flash("Could not unfollow club.", "danger")

    if next_page == "explore":
        return redirect(url_for("fan.explore_clubs"))
    return redirect(url_for("fan.followed_clubs"))


@fan_bp.route("/fan/following")
def followed_clubs():
    """Display the list of clubs currently followed by the logged-in fan."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    fan_id = session["user_id"]
    query = """
        SELECT c.club_id, c.name, c.city, f.followed_on
        FROM FOLLOWS AS f
        JOIN CLUB AS c ON f.club_id = c.club_id
        WHERE f.fan_id = %s
        ORDER BY f.followed_on DESC
    """
    clubs = fetch_all(query, (fan_id,))
    return render_template("followed_clubs.html", clubs=clubs)


# Feature 4 — Fixtures visible to all fans

@fan_bp.route("/fan/matches")
def fan_matches():
    """Display all confirmed upcoming fixtures (with ticket availability) and completed results."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    upcoming_matches, completed_matches = get_fan_matches()
    return render_template(
        "matches.html",
        upcoming_matches=upcoming_matches,
        completed_matches=completed_matches,
    )


# Feature 8 — Ticket booking, history and cancellation

def show_booking_form(match_id):
    """Preview availability. The POST checks it again before saving."""
    match_query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.request_status,
            m.home_score,
            m.ticket_price,
            m.capacity,
            home.name AS home_club_name,
            away.name AS away_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future,
            COALESCE(SUM(tb.quantity), 0) AS booked_tickets,
            m.capacity - COALESCE(SUM(tb.quantity), 0) AS remaining_tickets
        FROM `MATCH` AS m
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        LEFT JOIN TICKET_BOOKING AS tb
            ON m.match_id = tb.match_id AND tb.status = 'Booked'
        WHERE m.match_id = %s
        GROUP BY
            m.match_id, m.match_date, m.kickoff_time, m.venue,
            m.request_status, m.home_score, m.ticket_price, m.capacity,
            home.name, away.name
    """
    match = fetch_one(match_query, (match_id,))

    if match is None:
        return render_template("error.html", code=404, message="Match not found."), 404

    if match["request_status"] != "Accepted":
        flash("Tickets can only be booked for accepted matches.", "danger")
        return redirect(url_for("fan.fan_matches"))

    if not match["is_future"] or match["home_score"] is not None:
        flash("Ticket booking is closed for this match.", "danger")
        return redirect(url_for("fan.fan_matches"))

    return render_template("book_ticket.html", match=match)


@fan_bp.route("/fan/matches/<int:match_id>/book", methods=["GET", "POST"])
def book_ticket(match_id):
    """Display the booking form (GET) and book tickets inside a row-locked transaction (POST)."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    fan_id = session["user_id"]

    if request.method in ("GET", "HEAD"):
        return show_booking_form(match_id)

    # POST: Validate CSRF and requested quantity before starting the transaction
    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("fan.book_ticket", match_id=match_id))

    try:
        requested_quantity = int(request.form.get("quantity", "").strip())
    except ValueError:
        flash("Please enter a valid whole number of tickets.", "danger")
        return redirect(url_for("fan.book_ticket", match_id=match_id))

    if requested_quantity <= 0 or requested_quantity > MAX_INT_UNSIGNED:
        flash(f"Ticket quantity must be between 1 and {MAX_INT_UNSIGNED}.", "danger")
        return redirect(url_for("fan.book_ticket", match_id=match_id))

    # One booking uses a single connection from the lock to the commit.
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)

    try:
        connection.start_transaction()

        # 1. Lock this fixture. Other bookings for it must wait.
        lock_match_query = """
            SELECT
                match_id,
                request_status,
                home_score,
                ticket_price,
                capacity,
                (TIMESTAMP(match_date, kickoff_time) > NOW()) AS is_future
            FROM `MATCH`
            WHERE match_id = %s
            FOR UPDATE
        """
        cursor.execute(lock_match_query, (match_id,))
        match = cursor.fetchone()

        if match is None:
            connection.rollback()
            flash("Match not found.", "danger")
            return redirect(url_for("fan.fan_matches"))

        if match["request_status"] != "Accepted":
            connection.rollback()
            flash("Tickets can only be booked for accepted matches.", "danger")
            return redirect(url_for("fan.fan_matches"))

        if not match["is_future"] or match["home_score"] is not None:
            connection.rollback()
            flash("Ticket booking is closed because kickoff has already passed.", "danger")
            return redirect(url_for("fan.fan_matches"))

        # 2. Count seats, not booking rows. Cancelled bookings no longer use seats.
        booked_query = """
            SELECT COALESCE(SUM(quantity), 0) AS booked_tickets
            FROM TICKET_BOOKING
            WHERE match_id = %s AND status = 'Booked'
        """
        cursor.execute(booked_query, (match_id,))
        booked_tickets = int(cursor.fetchone()["booked_tickets"])
        remaining_tickets = int(match["capacity"]) - booked_tickets

        if requested_quantity > remaining_tickets:
            connection.rollback()
            if remaining_tickets <= 0:
                flash("Sorry, this match is sold out.", "danger")
            else:
                flash(
                    f"Not enough tickets available. Only {remaining_tickets} ticket(s) remaining.",
                    "danger",
                )
            return redirect(url_for("fan.book_ticket", match_id=match_id))

        # 3. Save the price read from MySQL, regardless of the displayed estimate.
        ticket_price = match["ticket_price"]
        insert_booking_query = """
            INSERT INTO TICKET_BOOKING (
                quantity, unit_price, status, cancelled_at, fan_id, match_id
            )
            VALUES (%s, %s, 'Booked', NULL, %s, %s)
        """
        cursor.execute(insert_booking_query, (requested_quantity, ticket_price, fan_id, match_id))
        connection.commit()

        total_cost = requested_quantity * ticket_price
        flash(
            f"Booking confirmed! {requested_quantity} ticket(s) booked for ${total_cost:.2f}.",
            "success",
        )
        return redirect(url_for("fan.my_bookings"))
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not complete booking due to a database error.", "danger")
        return redirect(url_for("fan.book_ticket", match_id=match_id))
    finally:
        cursor.close()
        connection.close()


@fan_bp.route("/fan/bookings")
def my_bookings():
    """Display the logged-in fan's ticket booking history (active and cancelled)."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    fan_id = session["user_id"]
    bookings_query = """
        SELECT
            tb.booking_id,
            tb.booked_at,
            tb.quantity,
            tb.unit_price,
            (tb.quantity * tb.unit_price) AS total_cost,
            tb.status,
            tb.cancelled_at,
            m.match_date,
            m.kickoff_time,
            m.venue,
            home.name AS home_club_name,
            away.name AS away_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future
        FROM TICKET_BOOKING AS tb
        JOIN `MATCH` AS m ON tb.match_id = m.match_id
        JOIN CLUB AS home ON m.home_club_id = home.club_id
        JOIN CLUB AS away ON m.away_club_id = away.club_id
        WHERE tb.fan_id = %s
        ORDER BY tb.booked_at DESC, tb.booking_id DESC
    """
    bookings = fetch_all(bookings_query, (fan_id,))
    return render_template("my_bookings.html", bookings=bookings)


@fan_bp.route("/fan/bookings/<int:booking_id>/cancel", methods=["POST"])
def cancel_booking(booking_id):
    """Cancel an active booking belonging to the logged-in fan before kickoff."""
    access_error = check_access("fan")
    if access_error:
        return access_error

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("fan.my_bookings"))

    fan_id = session["user_id"]
    check_query = """
        SELECT
            tb.booking_id,
            tb.fan_id,
            tb.status,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future
        FROM TICKET_BOOKING AS tb
        JOIN `MATCH` AS m ON tb.match_id = m.match_id
        WHERE tb.booking_id = %s
    """
    booking = fetch_one(check_query, (booking_id,))

    if booking is None:
        flash("Booking not found.", "danger")
        return redirect(url_for("fan.my_bookings"))

    if booking["fan_id"] != fan_id:
        message = "You are not allowed to cancel another fan's booking."
        return render_template("error.html", code=403, message=message), 403

    if booking["status"] != "Booked":
        flash("This booking has already been cancelled.", "warning")
        return redirect(url_for("fan.my_bookings"))

    if not booking["is_future"]:
        flash("Bookings cannot be cancelled after the match kickoff time.", "danger")
        return redirect(url_for("fan.my_bookings"))

    # Keep the row for history. Check kickoff again in case time passed during the request.
    cancel_query = """
        UPDATE TICKET_BOOKING
        SET status = 'Cancelled',
            cancelled_at = CURRENT_TIMESTAMP
        WHERE booking_id = %s
          AND fan_id = %s
          AND status = 'Booked'
          AND EXISTS (
              SELECT 1 FROM `MATCH` AS m
              WHERE m.match_id = TICKET_BOOKING.match_id
                AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
          )
    """
    try:
        updated = execute_write(cancel_query, (booking_id, fan_id))
        if updated == 1:
            flash(f"Booking #{booking_id} has been cancelled. Tickets are now available again.", "info")
        else:
            flash("Booking could not be cancelled.", "warning")
    except mysql.connector.Error:
        flash("Database error while cancelling booking.", "danger")

    return redirect(url_for("fan.my_bookings"))
