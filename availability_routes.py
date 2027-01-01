"""Feature 3: Club-only Injury and Player Availability routes."""

from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, fetch_one, get_db_connection
from selection import cleanup_ineligible_future_selections, warn_if_no_starters

availability_bp = Blueprint("availability", __name__)

VALID_RECORD_TYPES = ("Injury", "Suspension")


def get_active_contract_today(player_id, club_id, cursor=None):
    """Return the club's in-force Active contract for `player_id` today, or None."""
    query = """
        SELECT start_date, end_date
        FROM CONTRACT
        WHERE player_id = %s
          AND club_id = %s
          AND status = 'Active'
          AND start_date <= CURDATE()
          AND end_date >= CURDATE()
        LIMIT 1
    """
    if cursor is not None:
        cursor.execute(query, (player_id, club_id))
        return cursor.fetchone()
    return fetch_one(query, (player_id, club_id))


def club_has_contract_history(player_id, club_id):
    """Return True if `club_id` has ever held a contract for `player_id`."""
    row = fetch_one(
        "SELECT 1 AS ok FROM CONTRACT WHERE player_id = %s AND club_id = %s LIMIT 1",
        (player_id, club_id),
    )
    return row is not None


# ------------------------------------------------------------
# 1. Club Availability Overview (Current Active Roster)
# ------------------------------------------------------------

@availability_bp.route("/club/availability")
def availability_overview():
    """List the club's current active roster once per player with today's availability."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    current_filter = request.args.get("filter", "all").strip().lower()
    if current_filter not in ("all", "available", "unavailable"):
        current_filter = "all"

    # LEFT JOIN keeps players who have no open injury or suspension.
    query = """
        SELECT p.player_id, p.name, p.position, c.jersey_no,
               ar.record_id, ar.`type`, ar.description, ar.expected_return,
               (ar.expected_return < CURDATE()) AS is_overdue
        FROM PLAYER AS p
        JOIN CONTRACT AS c ON c.player_id = p.player_id
        LEFT JOIN AVAILABILITY_RECORD AS ar
            ON ar.player_id = p.player_id
           AND ar.start_date <= CURDATE()
           AND (ar.actual_return IS NULL OR ar.actual_return > CURDATE())
        WHERE c.club_id = %s AND c.status = 'Active'
          AND CURDATE() BETWEEN c.start_date AND c.end_date
        ORDER BY c.jersey_no, p.name, ar.start_date, ar.record_id
    """

    # Two open incidents give two SQL rows, but the page needs one player.
    roster = {}
    for row in fetch_all(query, (club_id,)):
        player_id = row["player_id"]
        if player_id not in roster:
            roster[player_id] = {
                "player_id": player_id,
                "name": row["name"],
                "position": row["position"],
                "jersey_no": row["jersey_no"],
                "open_incidents": [],
            }
        if row["record_id"] is not None:
            roster[player_id]["open_incidents"].append(row)

    rows = []
    for player in roster.values():
        player["is_available"] = not player["open_incidents"]
        if current_filter == "available" and not player["is_available"]:
            continue
        if current_filter == "unavailable" and player["is_available"]:
            continue
        rows.append(player)

    return render_template(
        "availability.html",
        players=rows,
        total_roster_count=len(roster),
        current_filter=current_filter,
    )


# ------------------------------------------------------------
# 2. Record a New Injury or Suspension
# ------------------------------------------------------------

def validate_incident(form, contract):
    """Check the form and convert the two date strings to dates."""
    if form["type"] not in VALID_RECORD_TYPES:
        return None, "Type must be Injury or Suspension."
    if not 1 <= len(form["description"]) <= 255:
        return None, "Description is required and must be between 1 and 255 characters."

    try:
        start = date.fromisoformat(form["start_date"])
        expected = date.fromisoformat(form["expected_return"])
    except ValueError:
        return None, "Please enter valid start and expected return dates."

    if start > date.today():
        return None, "Start date cannot be in the future."
    if expected <= start:
        return None, "Expected return date must be strictly after the start date."
    if not contract["start_date"] <= start <= contract["end_date"]:
        return None, "Start date must fall within the player's current active contract."

    return (start, expected), None


def save_incident(player_id, club_id, record_type, description, start_date, expected_return):
    """Record the incident and remove affected future selections together."""
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()

        # Only one request can check and insert a new incident for this player at a time.
        cursor.execute("SELECT player_id FROM PLAYER WHERE player_id = %s FOR UPDATE", (player_id,))
        cursor.fetchone()

        locked_contract = get_active_contract_today(player_id, club_id, cursor=cursor)
        if not locked_contract or start_date < locked_contract["start_date"]:
            connection.rollback()
            return None, "This contract no longer covers the start date."

        # Prevent accidental repeat submission of the exact same open incident
        cursor.execute(
            """
            SELECT record_id
            FROM AVAILABILITY_RECORD
            WHERE player_id = %s
              AND actual_return IS NULL
              AND `type` = %s
              AND start_date = %s
              AND TRIM(description) = %s
            LIMIT 1
            """,
            (player_id, record_type, start_date, description),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            return None, "An identical open availability record already exists for this player."

        cursor.execute(
            """
            INSERT INTO AVAILABILITY_RECORD
                (`type`, description, start_date, expected_return, actual_return, player_id)
            VALUES (%s, %s, %s, %s, NULL, %s)
            """,
            (record_type, description, start_date, expected_return, player_id),
        )

        cleanup = cleanup_ineligible_future_selections(cursor, player_id, club_id)
        connection.commit()
        return cleanup, None
    except mysql.connector.Error:
        connection.rollback()
        return None, "Could not save this record. Please try again."
    finally:
        cursor.close()
        connection.close()


@availability_bp.route("/club/players/<int:player_id>/availability/new", methods=["GET", "POST"])
def create_availability(player_id):
    """Record a new injury or suspension for a currently contracted player and clean up future lineups."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    player = fetch_one(
        "SELECT player_id, name, position FROM PLAYER WHERE player_id = %s",
        (player_id,),
    )
    if player is None:
        return render_template("error.html", code=404, message="Player not found."), 404

    active_contract = get_active_contract_today(player_id, club_id)
    if active_contract is None:
        message = "You can only record availability incidents for players with an active contract at your club today."
        return render_template("error.html", code=403, message=message), 403

    form_data = {
        "type": "Injury",
        "description": "",
        "start_date": date.today().isoformat(),
        "expected_return": "",
    }
    if request.method == "POST":
        if not is_valid_csrf():
            flash("Invalid form submission. Please try again.", "danger")
            return redirect(url_for("availability.create_availability", player_id=player_id))

        form_data = {
            "type": request.form.get("type", "").strip(),
            "description": request.form.get("description", "").strip(),
            "start_date": request.form.get("start_date", "").strip(),
            "expected_return": request.form.get("expected_return", "").strip(),
        }
        dates, error = validate_incident(form_data, active_contract)
        if not error:
            start, expected = dates
            cleanup, error = save_incident(
                player_id, club_id, form_data["type"], form_data["description"], start, expected
            )

        if not error:
            removed, without_starters = cleanup
            message = f"{form_data['type']} recorded for {player['name']}."
            if removed:
                message += f" Removed from {removed} upcoming squad selection(s)."
            flash(message, "success")
            warn_if_no_starters(without_starters)
            return redirect(url_for("availability.player_availability_history", player_id=player_id))

        flash(error, "danger")

    return render_template(
        "availability_form.html",
        player=player,
        contract=active_contract,
        form_data=form_data,
        record_types=VALID_RECORD_TYPES,
    )


# ------------------------------------------------------------
# 3. Player Availability History (Scoped to Viewing Club)
# ------------------------------------------------------------

@availability_bp.route("/club/players/<int:player_id>/availability")
def player_availability_history(player_id):
    """Display a player's injury and suspension history visible to the logged-in club."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    player = fetch_one(
        "SELECT player_id, name, position FROM PLAYER WHERE player_id = %s",
        (player_id,),
    )
    if player is None:
        return render_template("error.html", code=404, message="Player not found."), 404

    if not club_has_contract_history(player_id, club_id):
        message = "You do not have permission to view availability history for an unrelated player."
        return render_template("error.html", code=403, message=message), 403

    active_contract = get_active_contract_today(player_id, club_id)
    can_manage = active_contract is not None

    # Current clubs can also close an open record carried over from a former club.
    history_query = """
        SELECT ar.record_id, ar.`type`, ar.description, ar.start_date,
               ar.expected_return, ar.actual_return,
               CASE
                   WHEN ar.actual_return IS NOT NULL THEN 'Returned'
                   WHEN ar.expected_return < CURDATE() THEN 'Overdue'
                   ELSE 'Open'
               END AS display_state
        FROM AVAILABILITY_RECORD AS ar
        WHERE ar.player_id = %s
          AND (
              (%s AND ar.actual_return IS NULL)
              OR EXISTS (
                  SELECT 1 FROM CONTRACT AS c
                  WHERE c.player_id = ar.player_id
                    AND c.club_id = %s
                    AND ar.start_date BETWEEN c.start_date AND c.end_date
              )
          )
        ORDER BY ar.start_date DESC, ar.record_id DESC
    """
    records = fetch_all(history_query, (player_id, can_manage, club_id))

    return render_template(
        "availability_history.html",
        player=player,
        records=records,
        can_manage=can_manage,
        today_iso=date.today().isoformat(),
    )


# ------------------------------------------------------------
# 4. Mark an Open Availability Record as Returned
# ------------------------------------------------------------

def validate_return_date(value, start_date):
    """The first available day must come after the incident started."""
    try:
        actual_return = date.fromisoformat(value)
    except ValueError:
        return None, "Please enter a valid actual return date."
    if actual_return <= start_date:
        return None, f"Actual return date must be strictly after the start date ({start_date})."
    if actual_return > date.today():
        return None, "Actual return date cannot be in the future."
    return actual_return, None


@availability_bp.route("/club/availability/<int:record_id>/return", methods=["POST"])
def mark_returned(record_id):
    """Record the actual_return date for an open availability incident."""
    access_error = check_access("club")
    if access_error:
        return access_error

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("availability.availability_overview"))

    club_id = session["user_id"]
    record = fetch_one(
        """
        SELECT ar.start_date, ar.actual_return, ar.player_id, p.name AS player_name
        FROM AVAILABILITY_RECORD AS ar
        JOIN PLAYER AS p ON p.player_id = ar.player_id
        WHERE ar.record_id = %s
        """,
        (record_id,),
    )
    if record is None:
        return render_template("error.html", code=404, message="Availability record not found."), 404

    player_id = record["player_id"]
    if get_active_contract_today(player_id, club_id) is None:
        message = "Only the player's current club with an active contract can close this record."
        return render_template("error.html", code=403, message=message), 403

    history_url = url_for("availability.player_availability_history", player_id=player_id)
    if record["actual_return"] is not None:
        flash("This availability record has already been closed.", "warning")
        return redirect(history_url)

    entered_date = request.form.get("actual_return", "").strip()
    actual_return, error = validate_return_date(entered_date, record["start_date"])
    if error:
        flash(error, "danger")
        return redirect(history_url)

    # Check ownership again in case the contract ended while the form was open.
    try:
        updated = execute_write(
            """
            UPDATE AVAILABILITY_RECORD
            SET actual_return = %s
            WHERE record_id = %s AND actual_return IS NULL
              AND EXISTS (
                  SELECT 1 FROM CONTRACT AS c
                  WHERE c.player_id = AVAILABILITY_RECORD.player_id
                    AND c.club_id = %s AND c.status = 'Active'
                    AND CURDATE() BETWEEN c.start_date AND c.end_date
              )
            """,
            (actual_return, record_id, club_id),
        )
    except mysql.connector.Error:
        flash("Database error while closing availability record.", "danger")
        return redirect(history_url)

    if updated != 1:
        flash("This record is closed or your club can no longer manage it.", "warning")
        return redirect(history_url)

    still_blocked = fetch_one(
        """
        SELECT COUNT(*) AS open_count
        FROM AVAILABILITY_RECORD
        WHERE player_id = %s
          AND start_date <= CURDATE()
          AND (actual_return IS NULL OR actual_return > CURDATE())
        """,
        (player_id,),
    )["open_count"]

    if still_blocked > 0:
        flash(
            f"Marked {record['player_name']} returned on {actual_return}. "
            "Note: another open incident still blocks selection.",
            "warning",
        )
    else:
        flash(
            f"Marked {record['player_name']} returned on {actual_return}. "
            "Player is now eligible for selection (reselect manually for upcoming matches).",
            "success",
        )

    return redirect(history_url)
