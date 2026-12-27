"""Feature 1: Club-only Players, Contracts, and Salary Payments routes."""

import calendar
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, fetch_one, get_db_connection

players_bp = Blueprint("players", __name__)

VALID_POSITIONS = ("Goalkeeper", "Defender", "Midfielder", "Forward")
MAX_SALARY = Decimal("99999999.99")


def validate_contract_fields(start_raw, end_raw, salary_raw, jersey_raw):
    """Validate contract dates, monthly salary (DECIMAL(10,2)), and jersey number (1..99).

    Returns (parsed_dict, error_message). On success, error_message is None.
    """
    try:
        start_date = date.fromisoformat(start_raw)
        end_date = date.fromisoformat(end_raw)
    except ValueError:
        return None, "Please enter valid start and end dates."

    if end_date < start_date:
        return None, "Contract end date must be on or after the start date."

    try:
        monthly_salary = Decimal(salary_raw)
    except InvalidOperation:
        return None, "Please enter a valid monthly salary."

    if not monthly_salary.is_finite() or monthly_salary <= Decimal("0.00"):
        return None, "Monthly salary must be greater than zero."

    if monthly_salary > MAX_SALARY:
        return None, f"Monthly salary cannot exceed {MAX_SALARY}."

    if monthly_salary.as_tuple().exponent < -2:
        return None, "Monthly salary can have at most 2 decimal places."

    try:
        jersey_no = int(jersey_raw)
    except ValueError:
        return None, "Please enter a valid whole number for jersey number."

    if jersey_no < 1 or jersey_no > 99:
        return None, "Jersey number must be between 1 and 99."

    parsed = {
        "start_date": start_date,
        "end_date": end_date,
        "monthly_salary": monthly_salary,
        "jersey_no": jersey_no,
    }
    return parsed, None


def get_owned_contract(contract_id, club_id):
    """Fetch a contract with player details, returning (contract, error_response).

    Returns 404 if missing or 403 if the contract belongs to another club.
    """
    query = """
        SELECT
            c.contract_id,
            c.start_date,
            c.end_date,
            c.monthly_salary,
            c.jersey_no,
            c.status,
            c.player_id,
            c.club_id,
            p.name AS player_name,
            p.position AS player_position,
            CASE
                WHEN c.status = 'Ended' THEN 'Ended'
                WHEN c.start_date > CURDATE() THEN 'Scheduled'
                WHEN c.end_date < CURDATE() THEN 'Expired'
                ELSE 'Active'
            END AS display_state
        FROM CONTRACT AS c
        JOIN PLAYER AS p ON c.player_id = p.player_id
        WHERE c.contract_id = %s
    """
    contract = fetch_one(query, (contract_id,))
    if contract is None:
        return None, (render_template("error.html", code=404, message="Contract not found."), 404)
    if contract["club_id"] != club_id:
        message = "You do not have permission to access another club's contract."
        return None, (render_template("error.html", code=403, message=message), 403)
    return contract, None


# ------------------------------------------------------------
# 1. Players Roster & Historical Contracts
# ------------------------------------------------------------

@players_bp.route("/club/players")
def players_list():
    """Display the club's current active roster plus scheduled and historical contracts."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    search_text = request.args.get("search", "").strip()
    position_filter = request.args.get("position", "").strip()
    if position_filter not in VALID_POSITIONS:
        position_filter = ""
    search_pattern = f"%{search_text}%"

    # Current roster: signed ('Active') contracts covering today
    roster_query = """
        SELECT
            p.player_id,
            p.name,
            TIMESTAMPDIFF(YEAR, p.date_of_birth, CURDATE()) AS age,
            p.position,
            c.contract_id,
            c.jersey_no,
            c.start_date,
            c.end_date,
            c.monthly_salary
        FROM CONTRACT AS c
        JOIN PLAYER AS p ON c.player_id = p.player_id
        WHERE c.club_id = %s
          AND c.status = 'Active'
          AND c.start_date <= CURDATE()
          AND c.end_date >= CURDATE()
          AND (%s = '' OR p.name LIKE %s)
          AND (%s = '' OR p.position = %s)
        ORDER BY c.jersey_no ASC, p.name ASC
    """
    roster = fetch_all(
        roster_query,
        (club_id, search_text, search_pattern, position_filter, position_filter),
    )

    # Scheduled, expired, and ended contracts so players never disappear from history
    other_contracts_query = """
        SELECT
            p.player_id,
            p.name,
            TIMESTAMPDIFF(YEAR, p.date_of_birth, CURDATE()) AS age,
            p.position,
            c.contract_id,
            c.jersey_no,
            c.start_date,
            c.end_date,
            c.monthly_salary,
            CASE
                WHEN c.status = 'Ended' THEN 'Ended'
                WHEN c.start_date > CURDATE() THEN 'Scheduled'
                ELSE 'Expired'
            END AS display_state
        FROM CONTRACT AS c
        JOIN PLAYER AS p ON c.player_id = p.player_id
        WHERE c.club_id = %s
          AND NOT (c.status = 'Active' AND c.start_date <= CURDATE() AND c.end_date >= CURDATE())
          AND (%s = '' OR p.name LIKE %s)
          AND (%s = '' OR p.position = %s)
        ORDER BY c.end_date DESC, p.name ASC
    """
    other_contracts = fetch_all(
        other_contracts_query,
        (club_id, search_text, search_pattern, position_filter, position_filter),
    )

    return render_template(
        "players.html",
        roster=roster,
        other_contracts=other_contracts,
        search_text=search_text,
        position_filter=position_filter,
        positions=VALID_POSITIONS,
    )


# ------------------------------------------------------------
# 2. Register Player + First Contract (Atomic Transaction)
# ------------------------------------------------------------

@players_bp.route("/club/players/register", methods=["GET", "POST"])
def register_player():
    """Register a new player together with their initial contract in one transaction."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    form_data = {
        "name": "",
        "date_of_birth": "",
        "position": "Midfielder",
        "start_date": date.today().isoformat(),
        "end_date": "",
        "monthly_salary": "",
        "jersey_no": "",
    }

    if request.method == "GET":
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

    if not is_valid_csrf():
        flash("Invalid form submission. Please try again.", "danger")
        return redirect(url_for("players.register_player"))

    form_data = {
        "name": request.form.get("name", "").strip(),
        "date_of_birth": request.form.get("date_of_birth", "").strip(),
        "position": request.form.get("position", "").strip(),
        "start_date": request.form.get("start_date", "").strip(),
        "end_date": request.form.get("end_date", "").strip(),
        "monthly_salary": request.form.get("monthly_salary", "").strip(),
        "jersey_no": request.form.get("jersey_no", "").strip(),
    }

    # Validate player fields
    if not form_data["name"] or len(form_data["name"]) > 100:
        flash("Player name is required and must be 100 characters or fewer.", "danger")
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

    try:
        dob = date.fromisoformat(form_data["date_of_birth"])
    except ValueError:
        flash("Please enter a valid date of birth.", "danger")
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

    if dob >= date.today():
        flash("Date of birth must be before today.", "danger")
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

    if form_data["position"] not in VALID_POSITIONS:
        flash("Please select a valid player position.", "danger")
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

    # Validate initial contract fields
    contract_vals, contract_err = validate_contract_fields(
        form_data["start_date"],
        form_data["end_date"],
        form_data["monthly_salary"],
        form_data["jersey_no"],
    )
    if contract_err is not None:
        flash(contract_err, "danger")
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

    # Save PLAYER and CONTRACT atomically so a failed contract never leaves an unlinked player
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()

        # Lock CLUB row so two concurrent registrations cannot claim the same jersey number
        cursor.execute("SELECT club_id FROM CLUB WHERE club_id = %s FOR UPDATE", (club_id,))
        cursor.fetchone()

        jersey_conflict_query = """
            SELECT contract_id
            FROM CONTRACT
            WHERE club_id = %s
              AND jersey_no = %s
              AND start_date <= %s
              AND end_date >= %s
            LIMIT 1
        """
        cursor.execute(
            jersey_conflict_query,
            (club_id, contract_vals["jersey_no"], contract_vals["end_date"], contract_vals["start_date"]),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            flash(
                f"Jersey number #{contract_vals['jersey_no']} is already assigned at your club "
                "during those dates.",
                "danger",
            )
            return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)

        cursor.execute(
            "INSERT INTO PLAYER (name, date_of_birth, position) VALUES (%s, %s, %s)",
            (form_data["name"], dob, form_data["position"]),
        )
        new_player_id = cursor.lastrowid

        cursor.execute(
            """
            INSERT INTO CONTRACT (
                start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id
            )
            VALUES (%s, %s, %s, %s, 'Active', %s, %s)
            """,
            (
                contract_vals["start_date"],
                contract_vals["end_date"],
                contract_vals["monthly_salary"],
                contract_vals["jersey_no"],
                new_player_id,
                club_id,
            ),
        )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not register player and initial contract due to a database error.", "danger")
        return render_template("register_player.html", form_data=form_data, positions=VALID_POSITIONS)
    finally:
        cursor.close()
        connection.close()

    flash(f"Player '{form_data['name']}' registered with jersey #{contract_vals['jersey_no']}.", "success")
    return redirect(url_for("players.players_list"))


# ------------------------------------------------------------
# 3. Contracts List & Expiring Soon Filter
# ------------------------------------------------------------

@players_bp.route("/club/contracts")
def list_contracts():
    """Display the club's contracts with state filters, including Expiring Soon (next 30 days)."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    current_filter = request.args.get("filter", "all").strip().lower()
    valid_filters = ("all", "active", "expiring", "scheduled", "expired", "ended")
    if current_filter not in valid_filters:
        current_filter = "all"

    extra_condition = ""
    order_clause = "ORDER BY c.end_date DESC, p.name ASC"

    if current_filter == "active":
        extra_condition = "AND c.status = 'Active' AND c.start_date <= CURDATE() AND c.end_date >= CURDATE()"
        order_clause = "ORDER BY c.end_date ASC, p.name ASC"
    elif current_filter == "expiring":
        extra_condition = (
            "AND c.status = 'Active' "
            "AND c.start_date <= CURDATE() "
            "AND c.end_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL 30 DAY)"
        )
        order_clause = "ORDER BY c.end_date ASC, p.name ASC"
    elif current_filter == "scheduled":
        extra_condition = "AND c.status = 'Active' AND c.start_date > CURDATE()"
        order_clause = "ORDER BY c.start_date ASC, p.name ASC"
    elif current_filter == "expired":
        extra_condition = "AND c.status = 'Active' AND c.end_date < CURDATE()"
    elif current_filter == "ended":
        extra_condition = "AND c.status = 'Ended'"

    query = f"""
        SELECT
            c.contract_id,
            c.player_id,
            p.name AS player_name,
            p.position AS player_position,
            c.start_date,
            c.end_date,
            c.monthly_salary,
            c.jersey_no,
            c.status,
            DATEDIFF(c.end_date, CURDATE()) AS days_remaining,
            CASE
                WHEN c.status = 'Ended' THEN 'Ended'
                WHEN c.start_date > CURDATE() THEN 'Scheduled'
                WHEN c.end_date < CURDATE() THEN 'Expired'
                ELSE 'Active'
            END AS display_state
        FROM CONTRACT AS c
        JOIN PLAYER AS p ON c.player_id = p.player_id
        WHERE c.club_id = %s
          {extra_condition}
        {order_clause}
    """
    contracts = fetch_all(query, (club_id,))

    return render_template(
        "contracts.html",
        contracts=contracts,
        current_filter=current_filter,
    )


# ------------------------------------------------------------
# 4. Subsequent Contract for an Existing Club-Linked Player
# ------------------------------------------------------------

@players_bp.route("/club/players/<int:player_id>/contracts/new", methods=["GET", "POST"])
def create_subsequent_contract(player_id):
    """Create a new non-overlapping contract for a player already in this club's contract history."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]

    player = fetch_one(
        """
        SELECT player_id, name, position, TIMESTAMPDIFF(YEAR, date_of_birth, CURDATE()) AS age
        FROM PLAYER
        WHERE player_id = %s
        """,
        (player_id,),
    )
    if player is None:
        return render_template("error.html", code=404, message="Player not found."), 404

    # Restrict to players with an existing contract history at this club
    club_contracts = fetch_all(
        """
        SELECT contract_id, start_date, end_date, monthly_salary, jersey_no, status
        FROM CONTRACT
        WHERE player_id = %s AND club_id = %s
        ORDER BY end_date DESC
        """,
        (player_id, club_id),
    )
    if not club_contracts:
        message = "You can only create a subsequent contract for players linked to your club."
        return render_template("error.html", code=403, message=message), 403

    form_data = {
        "start_date": "",
        "end_date": "",
        "monthly_salary": "",
        "jersey_no": "",
    }

    if request.method == "GET":
        return render_template(
            "contract_form.html",
            player=player,
            club_contracts=club_contracts,
            form_data=form_data,
        )

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("players.create_subsequent_contract", player_id=player_id))

    form_data = {
        "start_date": request.form.get("start_date", "").strip(),
        "end_date": request.form.get("end_date", "").strip(),
        "monthly_salary": request.form.get("monthly_salary", "").strip(),
        "jersey_no": request.form.get("jersey_no", "").strip(),
    }

    contract_vals, contract_err = validate_contract_fields(
        form_data["start_date"],
        form_data["end_date"],
        form_data["monthly_salary"],
        form_data["jersey_no"],
    )
    if contract_err is not None:
        flash(contract_err, "danger")
        return render_template(
            "contract_form.html",
            player=player,
            club_contracts=club_contracts,
            form_data=form_data,
        )

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()

        # Consistent lock order (CLUB then PLAYER) prevents deadlocks on concurrent writes
        cursor.execute("SELECT club_id FROM CLUB WHERE club_id = %s FOR UPDATE", (club_id,))
        cursor.fetchone()
        cursor.execute("SELECT player_id FROM PLAYER WHERE player_id = %s FOR UPDATE", (player_id,))
        cursor.fetchone()

        # Re-verify player belongs to this club's contract history inside the transaction
        cursor.execute(
            "SELECT contract_id FROM CONTRACT WHERE player_id = %s AND club_id = %s LIMIT 1",
            (player_id, club_id),
        )
        if cursor.fetchone() is None:
            connection.rollback()
            message = "You can only create a subsequent contract for players linked to your club."
            return render_template("error.html", code=403, message=message), 403

        # Inclusive overlap check across ALL clubs (do not expose other club's private details)
        cursor.execute(
            """
            SELECT contract_id
            FROM CONTRACT
            WHERE player_id = %s
              AND start_date <= %s
              AND end_date >= %s
            LIMIT 1
            """,
            (player_id, contract_vals["end_date"], contract_vals["start_date"]),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            flash("This player already has a contract overlapping the selected dates.", "danger")
            return render_template(
                "contract_form.html",
                player=player,
                club_contracts=club_contracts,
                form_data=form_data,
            )

        # Jersey number overlap check at THIS club
        cursor.execute(
            """
            SELECT contract_id
            FROM CONTRACT
            WHERE club_id = %s
              AND jersey_no = %s
              AND start_date <= %s
              AND end_date >= %s
            LIMIT 1
            """,
            (club_id, contract_vals["jersey_no"], contract_vals["end_date"], contract_vals["start_date"]),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            flash(
                f"Jersey number #{contract_vals['jersey_no']} is already assigned at your club "
                "during those dates.",
                "danger",
            )
            return render_template(
                "contract_form.html",
                player=player,
                club_contracts=club_contracts,
                form_data=form_data,
            )

        cursor.execute(
            """
            INSERT INTO CONTRACT (
                start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id
            )
            VALUES (%s, %s, %s, %s, 'Active', %s, %s)
            """,
            (
                contract_vals["start_date"],
                contract_vals["end_date"],
                contract_vals["monthly_salary"],
                contract_vals["jersey_no"],
                player_id,
                club_id,
            ),
        )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not create contract due to a database error.", "danger")
        return render_template(
            "contract_form.html",
            player=player,
            club_contracts=club_contracts,
            form_data=form_data,
        )
    finally:
        cursor.close()
        connection.close()

    flash(f"New contract created for {player['name']}.", "success")
    return redirect(url_for("players.list_contracts"))


# ------------------------------------------------------------
# 5. Renew (Extend) an Active Contract
# ------------------------------------------------------------

@players_bp.route("/club/contracts/<int:contract_id>/renew", methods=["GET", "POST"])
def renew_contract(contract_id):
    """Extend an active contract's end_date while preserving its original terms and payments."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    contract, err_response = get_owned_contract(contract_id, club_id)
    if err_response is not None:
        return err_response

    if contract["display_state"] != "Active":
        flash(
            f"Only currently Active contracts can be renewed (this contract is {contract['display_state']}).",
            "warning",
        )
        return redirect(url_for("players.list_contracts"))

    new_end_raw = ""
    if request.method == "GET":
        return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("players.renew_contract", contract_id=contract_id))

    new_end_raw = request.form.get("new_end_date", "").strip()
    try:
        new_end_date = date.fromisoformat(new_end_raw)
    except ValueError:
        flash("Please enter a valid new end date.", "danger")
        return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)

    if new_end_date <= contract["end_date"]:
        flash(
            f"New end date must be strictly after the current end date ({contract['end_date']}).",
            "danger",
        )
        return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()

        # Lock CLUB then PLAYER consistently, then re-read the contract row
        cursor.execute("SELECT club_id FROM CLUB WHERE club_id = %s FOR UPDATE", (club_id,))
        cursor.fetchone()
        cursor.execute("SELECT player_id FROM PLAYER WHERE player_id = %s FOR UPDATE", (contract["player_id"],))
        cursor.fetchone()

        cursor.execute(
            """
            SELECT contract_id, start_date, end_date, jersey_no, status, player_id, club_id
            FROM CONTRACT
            WHERE contract_id = %s AND club_id = %s
            """,
            (contract_id, club_id),
        )
        locked = cursor.fetchone()
        today = date.today()
        if (
            locked is None
            or locked["status"] != "Active"
            or locked["start_date"] > today
            or locked["end_date"] < today
        ):
            connection.rollback()
            flash("This contract is no longer active and cannot be renewed.", "warning")
            return redirect(url_for("players.list_contracts"))

        if new_end_date <= locked["end_date"]:
            connection.rollback()
            flash("New end date must be later than the existing end date.", "danger")
            return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)

        # Check overlap against OTHER contracts for this player (across all clubs)
        cursor.execute(
            """
            SELECT contract_id
            FROM CONTRACT
            WHERE player_id = %s
              AND contract_id <> %s
              AND start_date <= %s
              AND end_date >= %s
            LIMIT 1
            """,
            (locked["player_id"], contract_id, new_end_date, locked["start_date"]),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            flash("Cannot extend contract because the new period overlaps another contract for this player.", "danger")
            return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)

        # Check overlap against OTHER contracts using the same jersey at this club
        cursor.execute(
            """
            SELECT contract_id
            FROM CONTRACT
            WHERE club_id = %s
              AND jersey_no = %s
              AND contract_id <> %s
              AND start_date <= %s
              AND end_date >= %s
            LIMIT 1
            """,
            (club_id, locked["jersey_no"], contract_id, new_end_date, locked["start_date"]),
        )
        if cursor.fetchone() is not None:
            connection.rollback()
            flash(
                f"Cannot extend contract because jersey #{locked['jersey_no']} is reserved by "
                "another contract during the extended period.",
                "danger",
            )
            return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)

        cursor.execute(
            "UPDATE CONTRACT SET end_date = %s WHERE contract_id = %s AND club_id = %s",
            (new_end_date, contract_id, club_id),
        )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Database error while renewing contract.", "danger")
        return render_template("renew_contract.html", contract=contract, new_end_date=new_end_raw)
    finally:
        cursor.close()
        connection.close()

    flash(f"Contract #{contract_id} for {contract['player_name']} extended to {new_end_date}.", "success")
    return redirect(url_for("players.list_contracts"))


# ------------------------------------------------------------
# 6. End an In-Force Contract Early
# ------------------------------------------------------------

@players_bp.route("/club/contracts/<int:contract_id>/end", methods=["POST"])
def end_contract(contract_id):
    """Close an in-force Active contract early using today as its final covered date."""
    access_error = check_access("club")
    if access_error:
        return access_error

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("players.list_contracts"))

    club_id = session["user_id"]
    contract, err_response = get_owned_contract(contract_id, club_id)
    if err_response is not None:
        return err_response

    state = contract["display_state"]
    if state == "Ended":
        flash("This contract has already been ended.", "warning")
        return redirect(url_for("players.list_contracts"))
    if state == "Scheduled":
        flash("Scheduled contracts that have not started cannot be ended early.", "danger")
        return redirect(url_for("players.list_contracts"))
    if state == "Expired":
        flash("Already expired contracts cannot be ended early.", "danger")
        return redirect(url_for("players.list_contracts"))

    update_query = """
        UPDATE CONTRACT
        SET status = 'Ended',
            end_date = CURDATE()
        WHERE contract_id = %s
          AND club_id = %s
          AND status = 'Active'
          AND start_date <= CURDATE()
          AND end_date >= CURDATE()
    """
    try:
        updated = execute_write(update_query, (contract_id, club_id))
        if updated == 1:
            flash(
                f"Contract #{contract_id} for {contract['player_name']} ended as of today ({date.today()}).",
                "info",
            )
        else:
            flash("Contract could not be ended.", "warning")
    except mysql.connector.Error:
        flash("Database error while ending contract.", "danger")

    return redirect(url_for("players.list_contracts"))


# ------------------------------------------------------------
# 7. Salary Payments History & Recording
# ------------------------------------------------------------

@players_bp.route("/club/contracts/<int:contract_id>/payments", methods=["GET", "POST"])
def contract_payments(contract_id):
    """View salary payment history and record monthly payments for an owned contract."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    contract, err_response = get_owned_contract(contract_id, club_id)
    if err_response is not None:
        return err_response

    entered_month = date.today().strftime("%Y-%m")

    if request.method == "POST":
        if not is_valid_csrf():
            flash("Invalid form submission.", "danger")
            return redirect(url_for("players.contract_payments", contract_id=contract_id))

        entered_month = request.form.get("salary_month", "").strip()
        today = date.today()

        # Re-read the authoritative contract rate and dates from MySQL (never trust form amounts)
        fresh_contract = fetch_one(
            """
            SELECT contract_id, start_date, end_date, monthly_salary, club_id
            FROM CONTRACT
            WHERE contract_id = %s AND club_id = %s
            """,
            (contract_id, club_id),
        )
        if fresh_contract is None:
            return render_template("error.html", code=404, message="Contract not found."), 404

        if fresh_contract["start_date"] > today:
            flash("Cannot record salary payments before the contract start date.", "danger")
        else:
            # Parse HTML month input (YYYY-MM) and convert to the 1st of that month
            month_start = None
            month_end = None
            parts = entered_month.split("-")
            if len(parts) == 2 and len(parts[0]) == 4 and len(parts[1]) == 2:
                try:
                    year_num = int(parts[0])
                    month_num = int(parts[1])
                    month_start = date(year_num, month_num, 1)
                    last_day = calendar.monthrange(year_num, month_num)[1]
                    month_end = date(year_num, month_num, last_day)
                except ValueError:
                    month_start = None

            if month_start is None:
                flash("Please choose a valid salary month (YYYY-MM).", "danger")
            elif month_start > today.replace(day=1):
                flash("Cannot record a salary payment for a future month.", "danger")
            elif not (month_start <= fresh_contract["end_date"] and month_end >= fresh_contract["start_date"]):
                flash(
                    "The selected month does not fall within this contract's covered period "
                    f"({fresh_contract['start_date']} to {fresh_contract['end_date']}).",
                    "danger",
                )
            else:
                agreed_amount = Decimal(str(fresh_contract["monthly_salary"]))
                try:
                    execute_write(
                        """
                        INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (contract_id, month_start, agreed_amount, today),
                    )
                    flash(
                        f"Salary payment of ${agreed_amount:.2f} recorded for {month_start.strftime('%B %Y')}.",
                        "success",
                    )
                    return redirect(url_for("players.contract_payments", contract_id=contract_id))
                except mysql.connector.IntegrityError as error:
                    if error.errno == 1062:
                        flash(
                            f"A salary payment for {month_start.strftime('%B %Y')} has already been recorded.",
                            "warning",
                        )
                    else:
                        flash("Could not record salary payment due to a database constraint.", "danger")

    payments = fetch_all(
        """
        SELECT salary_month, amount, paid_on
        FROM SALARY_PAYMENT
        WHERE contract_id = %s
        ORDER BY salary_month DESC
        """,
        (contract_id,),
    )
    total_paid = fetch_one(
        """
        SELECT COALESCE(SUM(amount), 0.00) AS total_paid
        FROM SALARY_PAYMENT
        WHERE contract_id = %s
        """,
        (contract_id,),
    )["total_paid"]

    return render_template(
        "salary_payments.html",
        contract=contract,
        payments=payments,
        total_paid=total_paid,
        entered_month=entered_month,
    )
