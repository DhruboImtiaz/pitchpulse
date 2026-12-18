"""Feature 8: Match Ticket Booking (Club + Fan roles)."""

from decimal import Decimal, InvalidOperation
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

from blueprints.auth import login_required
from db import execute, friendly_db_error, query_all, query_one, transaction

tickets_bp = Blueprint("tickets", __name__)


def _parse_int(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


def _parse_decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None


class _BookingRollback(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def book_tickets_tx(fan_id: int, match_id: int, quantity: int) -> tuple[bool, str]:
    """Execute the core ticket booking transaction with row-level locking.

    Exact sequence:
      a. SET TRANSACTION ISOLATION LEVEL READ COMMITTED; START TRANSACTION
      b. SELECT ... FROM matches WHERE match_id=%s FOR UPDATE
         (verify ACCEPTED, kickoff still in the future, capacity > 0)
      c. SELECT COALESCE(SUM(quantity), 0) FROM ticket_bookings
         WHERE match_id=%s AND status='CONFIRMED'
      d. If sold + requested > capacity: ROLLBACK and return "Only N seats left"
      e. INSERT booking with unit_price copied from matches.ticket_price
      f. COMMIT
    """
    if not (1 <= quantity <= 6):
        return False, "Ticket quantity must be between 1 and 6."

    try:
        with transaction(isolation_level="READ COMMITTED") as (_conn, cur):
            cur.execute(
                """
                SELECT
                    match_id,
                    request_status,
                    match_date,
                    kickoff_time,
                    ticket_price,
                    capacity,
                    (TIMESTAMP(match_date, kickoff_time) > NOW()) AS is_future
                FROM matches
                WHERE match_id = %s
                FOR UPDATE
                """,
                (match_id,),
            )
            match = cur.fetchone()
            if not match:
                raise _BookingRollback("Match not found.")
            if match["request_status"] != "ACCEPTED":
                raise _BookingRollback("Tickets can only be booked for ACCEPTED matches.")
            if not match["is_future"]:
                raise _BookingRollback("Booking is closed because kickoff has passed.")
            if match["capacity"] <= 0:
                raise _BookingRollback("Tickets are not on sale for this match.")

            cur.execute(
                """
                SELECT COALESCE(SUM(quantity), 0) AS sold
                FROM ticket_bookings
                WHERE match_id = %s AND status = 'CONFIRMED'
                """,
                (match_id,),
            )
            sold = int(cur.fetchone()["sold"])
            capacity = int(match["capacity"])
            remaining = max(capacity - sold, 0)

            if sold + quantity > capacity:
                raise _BookingRollback(f"Only {remaining} seats left")

            cur.execute(
                """
                INSERT INTO ticket_bookings (fan_id, match_id, quantity, unit_price, status)
                VALUES (%s, %s, %s, %s, 'CONFIRMED')
                """,
                (fan_id, match_id, quantity, match["ticket_price"]),
            )

        return True, f"Booked {quantity} ticket(s) at {Decimal(str(match['ticket_price'])):.2f} each."
    except _BookingRollback as exc:
        return False, exc.message
    except pymysql.err.IntegrityError as exc:
        return False, friendly_db_error(exc)


# ---------------------------------------------------------------------------
# 1. Club: Configure ticket price & capacity for ACCEPTED future home match
# ---------------------------------------------------------------------------
@tickets_bp.route("/tickets/manage/<int:match_id>", methods=["GET", "POST"])
@login_required("club")
def manage_tickets(match_id: int):
    club_id = session["user_id"]
    match = query_one(
        """
        SELECT
            m.*,
            hc.name AS home_club_name,
            ac.name AS away_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future,
            COALESCE((
                SELECT SUM(tb.quantity)
                FROM ticket_bookings tb
                WHERE tb.match_id = m.match_id AND tb.status = 'CONFIRMED'
            ), 0) AS seats_sold
        FROM matches m
        JOIN clubs hc ON hc.club_id = m.home_club_id
        JOIN clubs ac ON ac.club_id = m.away_club_id
        WHERE m.match_id = %s
        """,
        (match_id,),
    )
    if not match:
        abort(404)
    if match["home_club_id"] != club_id:
        abort(403)
    if match["request_status"] != "ACCEPTED":
        flash("Tickets can only be configured for ACCEPTED matches.", "error")
        return redirect(url_for("matches.my_matches"))
    if not match["is_future"]:
        flash("Tickets can only be configured for future matches.", "error")
        return redirect(url_for("matches.my_matches"))

    form_data = {
        "ticket_price": f"{match['ticket_price']:.2f}",
        "capacity": str(match["capacity"]),
    }

    if request.method == "POST":
        price = _parse_decimal(request.form.get("ticket_price", ""))
        capacity = _parse_int(request.form.get("capacity", ""))
        form_data = {
            "ticket_price": request.form.get("ticket_price", ""),
            "capacity": request.form.get("capacity", ""),
        }

        if price is None or price < 0:
            flash("Ticket price must be 0.00 or higher.", "error")
        elif capacity is None or capacity < 0:
            flash("Capacity must be a non-negative integer.", "error")
        else:
            try:
                with transaction() as (_conn, cur):
                    cur.execute(
                        """
                        SELECT
                            match_id,
                            home_club_id,
                            request_status,
                            (TIMESTAMP(match_date, kickoff_time) > NOW()) AS is_future
                        FROM matches
                        WHERE match_id = %s
                        FOR UPDATE
                        """,
                        (match_id,),
                    )
                    locked = cur.fetchone()
                    if not locked:
                        abort(404)
                    if locked["home_club_id"] != club_id:
                        abort(403)
                    if locked["request_status"] != "ACCEPTED" or not locked["is_future"]:
                        raise _BookingRollback("Only future ACCEPTED home matches can be updated.")

                    cur.execute(
                        """
                        SELECT COALESCE(SUM(quantity), 0) AS sold
                        FROM ticket_bookings
                        WHERE match_id = %s AND status = 'CONFIRMED'
                        """,
                        (match_id,),
                    )
                    sold = int(cur.fetchone()["sold"])
                    if capacity < sold:
                        raise _BookingRollback(
                            f"Capacity ({capacity}) cannot be lower than {sold} confirmed seats already sold."
                        )

                    cur.execute(
                        "UPDATE matches SET ticket_price = %s, capacity = %s WHERE match_id = %s",
                        (price, capacity, match_id),
                    )

                flash("Ticket price and capacity updated.", "success")
                return redirect(url_for("tickets.ticket_summary"))
            except _BookingRollback as exc:
                flash(exc.message, "error")
            except pymysql.err.IntegrityError as exc:
                flash(friendly_db_error(exc), "error")

    return render_template("ticket_manage.html", match=match, form_data=form_data)


# ---------------------------------------------------------------------------
# 2. Club: Ticket summary per home match
# ---------------------------------------------------------------------------
@tickets_bp.route("/tickets/summary")
@login_required("club")
def ticket_summary():
    club_id = session["user_id"]
    rows = query_all(
        """
        SELECT
            m.match_id,
            ac.name AS away_club_name,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.ticket_price,
            m.capacity,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future,
            COALESCE(SUM(CASE WHEN tb.status = 'CONFIRMED' THEN tb.quantity ELSE 0 END), 0) AS seats_sold,
            GREATEST(
                CAST(m.capacity AS SIGNED)
                - COALESCE(SUM(CASE WHEN tb.status = 'CONFIRMED' THEN tb.quantity ELSE 0 END), 0),
                0
            ) AS seats_remaining,
            COALESCE(
                SUM(CASE WHEN tb.status = 'CONFIRMED' THEN tb.quantity * tb.unit_price ELSE 0 END),
                0.00
            ) AS revenue
        FROM matches m
        JOIN clubs ac ON ac.club_id = m.away_club_id
        LEFT JOIN ticket_bookings tb ON tb.match_id = m.match_id
        WHERE m.home_club_id = %s
          AND m.request_status = 'ACCEPTED'
        GROUP BY
            m.match_id, ac.name, m.match_date, m.kickoff_time,
            m.venue, m.ticket_price, m.capacity
        ORDER BY m.match_date DESC, m.kickoff_time DESC
        """,
        (club_id,),
    )
    total_sold = sum(int(r["seats_sold"]) for r in rows)
    total_capacity = sum(int(r["capacity"]) for r in rows)
    total_revenue = sum((Decimal(str(r["revenue"])) for r in rows), Decimal("0.00"))
    return render_template(
        "ticket_summary.html",
        rows=rows,
        total_sold=total_sold,
        total_capacity=total_capacity,
        total_revenue=total_revenue,
    )


# ---------------------------------------------------------------------------
# 3 & 4. Fan: Book tickets (runs book_tickets_tx)
# ---------------------------------------------------------------------------
@tickets_bp.route("/tickets/book/<int:match_id>", methods=["POST"])
@login_required("fan")
def book_ticket(match_id: int):
    fan_id = session["user_id"]
    quantity = _parse_int(request.form.get("quantity", ""))
    if quantity is None or not (1 <= quantity <= 6):
        flash("Please choose a ticket quantity between 1 and 6.", "error")
        return redirect(url_for("matches.fixtures"))

    ok, msg = book_tickets_tx(fan_id, match_id, quantity)
    flash(msg, "success" if ok else "error")
    return redirect(url_for("tickets.my_bookings") if ok else url_for("matches.fixtures"))


# ---------------------------------------------------------------------------
# 5. Fan: My bookings & Cancel booking
# ---------------------------------------------------------------------------
@tickets_bp.route("/tickets/mine")
@login_required("fan")
def my_bookings():
    fan_id = session["user_id"]
    bookings = query_all(
        """
        SELECT
            tb.booking_id,
            tb.match_id,
            tb.quantity,
            tb.unit_price,
            (tb.quantity * tb.unit_price) AS total_price,
            tb.status,
            tb.booked_at,
            tb.cancelled_at,
            m.match_date,
            m.kickoff_time,
            m.venue,
            hc.name AS home_club_name,
            ac.name AS away_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future
        FROM ticket_bookings tb
        JOIN matches m ON m.match_id = tb.match_id
        JOIN clubs hc ON hc.club_id = m.home_club_id
        JOIN clubs ac ON ac.club_id = m.away_club_id
        WHERE tb.fan_id = %s
        ORDER BY tb.booked_at DESC, tb.booking_id DESC
        """,
        (fan_id,),
    )
    return render_template("my_bookings.html", bookings=bookings)


@tickets_bp.route("/tickets/<int:booking_id>/cancel", methods=["POST"])
@login_required("fan")
def cancel_booking(booking_id: int):
    fan_id = session["user_id"]
    booking = query_one(
        """
        SELECT
            tb.booking_id,
            tb.fan_id,
            tb.status,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future
        FROM ticket_bookings tb
        JOIN matches m ON m.match_id = tb.match_id
        WHERE tb.booking_id = %s
        """,
        (booking_id,),
    )
    if not booking:
        abort(404)
    if booking["fan_id"] != fan_id:
        abort(403)
    if booking["status"] != "CONFIRMED":
        flash("This booking is already cancelled.", "error")
        return redirect(url_for("tickets.my_bookings"))
    if not booking["is_future"]:
        flash("Cannot cancel a booking after kickoff.", "error")
        return redirect(url_for("tickets.my_bookings"))

    try:
        rows, _ = execute(
            """
            UPDATE ticket_bookings
            SET status = 'CANCELLED', cancelled_at = NOW()
            WHERE booking_id = %s AND fan_id = %s AND status = 'CONFIRMED'
            """,
            (booking_id, fan_id),
        )
        if rows == 1:
            flash(f"Booking #{booking_id} cancelled. Seats have been released.", "success")
        else:
            flash("Booking could not be cancelled.", "error")
    except pymysql.err.IntegrityError as exc:
        flash(friendly_db_error(exc), "error")

    return redirect(url_for("tickets.my_bookings"))
