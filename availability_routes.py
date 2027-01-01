"""Feature 3: Club-only Injury and Player Availability routes."""

from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, fetch_one, get_db_connection
from selection import cleanup_ineligible_future_selections

availability_bp = Blueprint("availability", __name__)

VALID_RECORD_TYPES = ("Injury", "Suspension")


def get_active_contract_today(player_id, club_id, cursor=None):
    """Return the club's in-force Active contract for `player_id` today, or None."""
    query = """
        SELECT contract_id, start_date, end_date, jersey_no, status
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

    roster_query = """
        SELECT
            p.player_id,
            p.name,
            p.position,
            c.jersey_no,
            NOT EXISTS (
                SELECT 1
                FROM AVAILABILITY_RECORD AS ar
                WHERE ar.player_id = p.player_id
                  AND ar.start_date <= CURDATE()
                  AND (ar.actual_return IS NULL OR ar.actual_return > CURDATE())
            ) AS is_available
        FROM PLAYER AS p
        JOIN CONTRACT AS c
            ON c.player_id = p.player_id
        WHERE c.club_id = %s
          AND c.status = 'Active'
          AND c.start_date <= CURDATE()
          AND c.end_date >= CURDATE()
        ORDER BY c.jersey_no ASC, p.name ASC
    """
    roster = fetch_all(roster_query, (club_id,))

    # Fetch all open incidents for these players in one bulk query and group in Python
    # so a player with two overlapping open records appears once with both reasons shown.
    open_by_player = {}
    if roster:
        player_ids = [row["player_id"] for row in roster]
        placeholders = ", ".join(["%s"] * len(player_ids))
        open_query = f"""
            SELECT
                record_id,
                player_id,
                `type`,
                description,
                start_date,
                expected_return,
                (expected_return < CURDATE()) AS is_overdue
            FROM AVAILABILITY_RECORD
            WHERE player_id IN ({placeholders})
              AND start_date <= CURDATE()
              AND actual_return IS NULL
            ORDER BY start_date ASC, record_id ASC
        """
        for incident in fetch_all(open_query, tuple(player_ids)):
            open_by_player.setdefault(incident["player_id"], []).append(incident)

    rows = []
    for player in roster:
        is_avail = bool(player["is_available"])
        if current_filter == "available" and not is_avail:
            continue
        if current_filter == "unavailable" and is_avail:
            continue
        player["is_available"] = is_avail
        player["open_incidents"] = open_by_player.get(player["player_id"], [])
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

    today = date.today()
    form_data = {
        "type": "Injury",
        "description": "",
        "start_date": today.isoformat(),
        "expected_return": "",
    }

    if request.method == "GET":
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    if not is_valid_csrf():
        flash("Invalid form submission. Please try again.", "danger")
        return redirect(url_for("availability.create_availability", player_id=player_id))

    form_data = {
        "type": request.form.get("type", "").strip(),
        "description": request.form.get("description", "").strip(),
        "start_date": request.form.get("start_date", "").strip(),
        "expected_return": request.form.get("expected_return", "").strip(),
    }

    if form_data["type"] not in VALID_RECORD_TYPES:
        flash("Type must be Injury or Suspension.", "danger")
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    description = form_data["description"]
    if not description or len(description) > 255:
        flash("Description is required and must be between 1 and 255 characters.", "danger")
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    try:
        start_date = date.fromisoformat(form_data["start_date"])
        expected_return = date.fromisoformat(form_data["expected_return"])
    except ValueError:
        flash("Please enter valid start and expected return dates.", "danger")
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    if start_date > today:
        flash("Start date cannot be in the future; record incidents that have already started.", "danger")
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    if expected_return <= start_date:
        flash("Expected return date must be strictly after the start date.", "danger")
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    if not (active_contract["start_date"] <= start_date <= active_contract["end_date"]):
        flash(
            f"Start date must fall within the player's current active contract "
            f"({active_contract['start_date']} to {active_contract['end_date']}).",
            "danger",
        )
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()

        # Lock PLAYER row before inserting the incident and cleaning up upcoming selections
        cursor.execute("SELECT player_id FROM PLAYER WHERE player_id = %s FOR UPDATE", (player_id,))
        cursor.fetchone()

        locked_contract = get_active_contract_today(player_id, club_id, cursor=cursor)
        if locked_contract is None or not (locked_contract["start_date"] <= start_date <= locked_contract["end_date"]):
            connection.rollback()
            flash("Player no longer has an in-force active contract covering that start date.", "danger")
            return redirect(url_for("availability.availability_overview"))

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
            (player_id, form_data["type"], start_date, description),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            flash("An identical open availability record already exists for this player.", "warning")
            return render_template(
                "availability_form.html",
                player=player,
                contract=active_contract,
                form_data=form_data,
                record_types=VALID_RECORD_TYPES,
            )

        cursor.execute(
            """
            INSERT INTO AVAILABILITY_RECORD
                (`type`, description, start_date, expected_return, actual_return, player_id)
            VALUES (%s, %s, %s, %s, NULL, %s)
            """,
            (form_data["type"], description, start_date, expected_return, player_id),
        )

        # Remove affected upcoming squad selections in the same transaction
        cleanup = cleanup_ineligible_future_selections(
            cursor,
            player_id=player_id,
            acting_club_id=club_id,
            check_contract_only=False,
        )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not record availability incident due to a database error.", "danger")
        return render_template(
            "availability_form.html",
            player=player,
            contract=active_contract,
            form_data=form_data,
            record_types=VALID_RECORD_TYPES,
        )
    finally:
        cursor.close()
        connection.close()

    message = f"{form_data['type']} recorded for {player['name']}."
    if cleanup["removed_own"] > 0:
        message += f" Removed from {cleanup['removed_own']} upcoming squad selection(s)."
    flash(message, "success")

    if cleanup["own_matches_without_starters"]:
        match_refs = ", ".join(f"#{mid}" for mid in cleanup["own_matches_without_starters"])
        flash(
            f"Warning: upcoming match(es) {match_refs} now have no starters selected. Please update the lineup.",
            "warning",
        )

    return redirect(url_for("availability.player_availability_history", player_id=player_id))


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

    # Show incidents starting during this club's contract periods.
    # If this club currently holds an active contract, also include any still-open incident
    # carried over from a previous club so the current club can see and close it.
    if can_manage:
        history_query = """
            SELECT
                ar.record_id,
                ar.`type`,
                ar.description,
                ar.start_date,
                ar.expected_return,
                ar.actual_return,
                CASE
                    WHEN ar.actual_return IS NOT NULL THEN 'Returned'
                    WHEN ar.expected_return < CURDATE() THEN 'Overdue'
                    ELSE 'Open'
                END AS display_state
            FROM AVAILABILITY_RECORD AS ar
            WHERE ar.player_id = %s
              AND (
                  ar.actual_return IS NULL
                  OR EXISTS (
                      SELECT 1
                      FROM CONTRACT AS c
                      WHERE c.player_id = ar.player_id
                        AND c.club_id = %s
                        AND c.start_date <= ar.start_date
                        AND c.end_date >= ar.start_date
                  )
              )
            ORDER BY ar.start_date DESC, ar.record_id DESC
        """
    else:
        history_query = """
            SELECT
                ar.record_id,
                ar.`type`,
                ar.description,
                ar.start_date,
                ar.expected_return,
                ar.actual_return,
                CASE
                    WHEN ar.actual_return IS NOT NULL THEN 'Returned'
                    WHEN ar.expected_return < CURDATE() THEN 'Overdue'
                    ELSE 'Open'
                END AS display_state
            FROM AVAILABILITY_RECORD AS ar
            WHERE ar.player_id = %s
              AND EXISTS (
                  SELECT 1
                  FROM CONTRACT AS c
                  WHERE c.player_id = ar.player_id
                    AND c.club_id = %s
                    AND c.start_date <= ar.start_date
                    AND c.end_date >= ar.start_date
              )
            ORDER BY ar.start_date DESC, ar.record_id DESC
        """

    records = fetch_all(history_query, (player_id, club_id))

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
        SELECT ar.record_id, ar.`type`, ar.start_date, ar.actual_return, ar.player_id, p.name AS player_name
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

    if record["actual_return"] is not None:
        flash("This availability record has already been closed.", "warning")
        return redirect(url_for("availability.player_availability_history", player_id=player_id))

    actual_raw = request.form.get("actual_return", "").strip()
    try:
        actual_return = date.fromisoformat(actual_raw)
    except ValueError:
        flash("Please enter a valid actual return date.", "danger")
        return redirect(url_for("availability.player_availability_history", player_id=player_id))

    today = date.today()
    if actual_return <= record["start_date"]:
        flash(
            f"Actual return date must be strictly after the start date ({record['start_date']}).",
            "danger",
        )
        return redirect(url_for("availability.player_availability_history", player_id=player_id))

    if actual_return > today:
        flash("Actual return date cannot be in the future.", "danger")
        return redirect(url_for("availability.player_availability_history", player_id=player_id))

    try:
        updated = execute_write(
            """
            UPDATE AVAILABILITY_RECORD
            SET actual_return = %s
            WHERE record_id = %s AND actual_return IS NULL
            """,
            (actual_return, record_id),
        )
    except mysql.connector.Error:
        flash("Database error while closing availability record.", "danger")
        return redirect(url_for("availability.player_availability_history", player_id=player_id))

    if updated != 1:
        flash("This availability record was already closed.", "warning")
        return redirect(url_for("availability.player_availability_history", player_id=player_id))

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

    return redirect(url_for("availability.player_availability_history", player_id=player_id))
