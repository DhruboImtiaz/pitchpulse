"""Feature 1: Player Contracts and Salary Payments (Club role only)."""

from datetime import date, timedelta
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

contracts_bp = Blueprint("contracts", __name__)

VALID_POSITIONS = ("GK", "DF", "MF", "FW")


def _parse_date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw.strip())
    except (ValueError, AttributeError):
        return None


def _parse_decimal(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None


def _parse_int(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


def _age_years(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _first_of_month(d: date) -> date:
    return d.replace(day=1)


def _get_owned_contract(contract_id: int) -> dict:
    """Fetch a contract with player info; 404 if missing, 403 if owned by another club."""
    contract = query_one(
        """
        SELECT c.*, p.name AS player_name, p.position AS player_position
        FROM contracts c
        JOIN players p ON p.player_id = c.player_id
        WHERE c.contract_id = %s
        """,
        (contract_id,),
    )
    if not contract:
        abort(404)
    if contract["club_id"] != session["user_id"]:
        abort(403)
    return contract


# ---------------------------------------------------------------------------
# 1. Players (global registry + register new player)
# ---------------------------------------------------------------------------
@contracts_bp.route("/players", methods=["GET", "POST"])
@login_required("club")
def list_players():
    form_data = {"name": "", "date_of_birth": "", "position": "MF"}

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        dob_raw = request.form.get("date_of_birth", "").strip()
        position = request.form.get("position", "").strip().upper()
        form_data = {"name": name, "date_of_birth": dob_raw, "position": position}

        dob = _parse_date(dob_raw)
        if not name or len(name) > 100:
            flash("Player name is required (max 100 characters).", "error")
        elif dob is None:
            flash("Please enter a valid date of birth (YYYY-MM-DD).", "error")
        elif position not in VALID_POSITIONS:
            flash("Position must be GK, DF, MF, or FW.", "error")
        else:
            age = _age_years(dob, date.today())
            if age < 15 or age > 45:
                flash("Player age must be between 15 and 45 years.", "error")
            else:
                try:
                    execute(
                        "INSERT INTO players (name, date_of_birth, position) VALUES (%s, %s, %s)",
                        (name, dob, position),
                    )
                    flash(f"Player '{name}' registered successfully.", "success")
                    return redirect(url_for("contracts.list_players"))
                except pymysql.err.IntegrityError as exc:
                    flash(friendly_db_error(exc), "error")

    players = query_all(
        """
        SELECT
            p.player_id,
            p.name,
            p.date_of_birth,
            p.position,
            cl.name AS current_club_name,
            c.jersey_no AS current_jersey,
            c.end_date AS contract_end_date
        FROM players p
        LEFT JOIN contracts c
            ON c.player_id = p.player_id AND c.status = 'ACTIVE'
        LEFT JOIN clubs cl
            ON cl.club_id = c.club_id
        ORDER BY p.name ASC
        """
    )
    return render_template(
        "players.html",
        players=players,
        positions=VALID_POSITIONS,
        form_data=form_data,
    )


# ---------------------------------------------------------------------------
# 2. Contracts list (with Active / Expiring / Ended / All filters)
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts")
@login_required("club")
def list_contracts():
    club_id = session["user_id"]
    filt = request.args.get("filter", "all").strip().lower()
    if filt not in ("active", "expiring", "ended", "all"):
        filt = "all"

    where_extra = ""
    if filt == "active":
        where_extra = " AND c.status = 'ACTIVE'"
    elif filt == "expiring":
        where_extra = (
            " AND c.status = 'ACTIVE'"
            " AND c.end_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL 60 DAY)"
        )
    elif filt == "ended":
        where_extra = " AND c.status = 'ENDED'"

    contracts = query_all(
        f"""
        SELECT
            c.contract_id,
            c.player_id,
            p.name AS player_name,
            p.position,
            c.start_date,
            c.end_date,
            c.monthly_salary,
            c.jersey_no,
            c.status,
            CASE
                WHEN c.status = 'ACTIVE' AND c.end_date < CURDATE() THEN 'EXPIRED'
                ELSE c.status
            END AS display_status
        FROM contracts c
        JOIN players p ON p.player_id = c.player_id
        WHERE c.club_id = %s {where_extra}
        ORDER BY
            FIELD(c.status, 'ACTIVE', 'ENDED'),
            c.end_date ASC,
            p.name ASC
        """,
        (club_id,),
    )
    return render_template("contracts.html", contracts=contracts, current_filter=filt)


# ---------------------------------------------------------------------------
# 2a. Create new contract (with overlap check inside transaction)
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts/new", methods=["GET", "POST"])
@login_required("club")
def create_contract():
    club_id = session["user_id"]
    today = date.today()
    form_data = {
        "player_id": "",
        "start_date": today.isoformat(),
        "end_date": (today + timedelta(days=365)).isoformat(),
        "monthly_salary": "",
        "jersey_no": "",
    }

    if request.method == "POST":
        player_id = _parse_int(request.form.get("player_id", ""))
        start_date = _parse_date(request.form.get("start_date", ""))
        end_date = _parse_date(request.form.get("end_date", ""))
        monthly_salary = _parse_decimal(request.form.get("monthly_salary", ""))
        jersey_no = _parse_int(request.form.get("jersey_no", ""))
        form_data = {
            "player_id": request.form.get("player_id", ""),
            "start_date": request.form.get("start_date", ""),
            "end_date": request.form.get("end_date", ""),
            "monthly_salary": request.form.get("monthly_salary", ""),
            "jersey_no": request.form.get("jersey_no", ""),
        }

        if player_id is None:
            flash("Please select a player.", "error")
        elif start_date is None or end_date is None:
            flash("Please enter valid start and end dates.", "error")
        elif end_date <= start_date:
            flash("End date must be strictly after start date.", "error")
        elif monthly_salary is None or monthly_salary <= 0:
            flash("Monthly salary must be greater than 0.", "error")
        elif jersey_no is None or not (1 <= jersey_no <= 99):
            flash("Jersey number must be between 1 and 99.", "error")
        else:
            try:
                with transaction() as (_conn, cur):
                    cur.execute(
                        "SELECT player_id, name FROM players WHERE player_id = %s FOR UPDATE",
                        (player_id,),
                    )
                    player = cur.fetchone()
                    if not player:
                        flash("Selected player does not exist.", "error")
                        raise _AbortTx()

                    # Check overlapping contract periods for this player
                    cur.execute(
                        """
                        SELECT contract_id, start_date, end_date
                        FROM contracts
                        WHERE player_id = %s
                          AND start_date <= %s
                          AND end_date >= %s
                        LIMIT 1
                        """,
                        (player_id, end_date, start_date),
                    )
                    overlap = cur.fetchone()
                    if overlap:
                        flash(
                            f"Contract period overlaps an existing contract for {player['name']} "
                            f"({overlap['start_date']} to {overlap['end_date']}).",
                            "error",
                        )
                        raise _AbortTx()

                    cur.execute(
                        """
                        INSERT INTO contracts
                            (player_id, club_id, start_date, end_date, monthly_salary, jersey_no, status)
                        VALUES (%s, %s, %s, %s, %s, %s, 'ACTIVE')
                        """,
                        (player_id, club_id, start_date, end_date, monthly_salary, jersey_no),
                    )

                flash("Contract created successfully.", "success")
                return redirect(url_for("contracts.list_contracts"))
            except _AbortTx:
                pass
            except pymysql.err.IntegrityError as exc:
                flash(friendly_db_error(exc), "error")

    available_players = query_all(
        """
        SELECT p.player_id, p.name, p.position, p.date_of_birth
        FROM players p
        WHERE NOT EXISTS (
            SELECT 1 FROM contracts c
            WHERE c.player_id = p.player_id AND c.status = 'ACTIVE'
        )
        ORDER BY p.name ASC
        """
    )
    return render_template(
        "contract_form.html",
        available_players=available_players,
        form_data=form_data,
    )


# ---------------------------------------------------------------------------
# 2b. Renew contract (atomic transaction: end old + insert new)
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts/<int:contract_id>/renew", methods=["GET", "POST"])
@login_required("club")
def renew_contract(contract_id: int):
    club_id = session["user_id"]
    contract = _get_owned_contract(contract_id)
    if contract["status"] != "ACTIVE":
        flash("Only ACTIVE contracts can be renewed.", "error")
        return redirect(url_for("contracts.list_contracts"))

    new_start_date = contract["end_date"] + timedelta(days=1)
    form_data = {
        "end_date": (new_start_date + timedelta(days=364)).isoformat(),
        "monthly_salary": f"{contract['monthly_salary']:.2f}",
        "jersey_no": str(contract["jersey_no"]),
    }

    if request.method == "POST":
        new_end_date = _parse_date(request.form.get("end_date", ""))
        monthly_salary = _parse_decimal(request.form.get("monthly_salary", ""))
        jersey_no = _parse_int(request.form.get("jersey_no", ""))
        form_data = {
            "end_date": request.form.get("end_date", ""),
            "monthly_salary": request.form.get("monthly_salary", ""),
            "jersey_no": request.form.get("jersey_no", ""),
        }

        if new_end_date is None:
            flash("Please enter a valid new end date.", "error")
        elif new_end_date <= new_start_date:
            flash(f"New end date must be strictly after {new_start_date.isoformat()}.", "error")
        elif monthly_salary is None or monthly_salary <= 0:
            flash("Monthly salary must be greater than 0.", "error")
        elif jersey_no is None or not (1 <= jersey_no <= 99):
            flash("Jersey number must be between 1 and 99.", "error")
        else:
            try:
                with transaction() as (_conn, cur):
                    cur.execute(
                        "SELECT * FROM contracts WHERE contract_id = %s FOR UPDATE",
                        (contract_id,),
                    )
                    locked = cur.fetchone()
                    if not locked:
                        abort(404)
                    if locked["club_id"] != club_id:
                        abort(403)
                    if locked["status"] != "ACTIVE":
                        flash("This contract is no longer ACTIVE.", "error")
                        raise _AbortTx()

                    cur.execute(
                        "SELECT player_id FROM players WHERE player_id = %s FOR UPDATE",
                        (locked["player_id"],),
                    )
                    calc_start = locked["end_date"] + timedelta(days=1)
                    if new_end_date <= calc_start:
                        flash(f"New end date must be after {calc_start.isoformat()}.", "error")
                        raise _AbortTx()

                    cur.execute(
                        """
                        SELECT contract_id, start_date, end_date
                        FROM contracts
                        WHERE player_id = %s
                          AND contract_id <> %s
                          AND start_date <= %s
                          AND end_date >= %s
                        LIMIT 1
                        """,
                        (locked["player_id"], contract_id, new_end_date, calc_start),
                    )
                    overlap = cur.fetchone()
                    if overlap:
                        flash(
                            f"Renewal period overlaps another contract "
                            f"({overlap['start_date']} to {overlap['end_date']}).",
                            "error",
                        )
                        raise _AbortTx()

                    cur.execute(
                        "UPDATE contracts SET status = 'ENDED' WHERE contract_id = %s",
                        (contract_id,),
                    )
                    cur.execute(
                        """
                        INSERT INTO contracts
                            (player_id, club_id, start_date, end_date, monthly_salary, jersey_no, status)
                        VALUES (%s, %s, %s, %s, %s, %s, 'ACTIVE')
                        """,
                        (
                            locked["player_id"],
                            club_id,
                            calc_start,
                            new_end_date,
                            monthly_salary,
                            jersey_no,
                        ),
                    )

                flash(f"Contract for {contract['player_name']} renewed successfully.", "success")
                return redirect(url_for("contracts.list_contracts"))
            except _AbortTx:
                pass
            except pymysql.err.IntegrityError as exc:
                flash(friendly_db_error(exc), "error")

    return render_template(
        "contract_renew.html",
        contract=contract,
        new_start_date=new_start_date,
        form_data=form_data,
    )


# ---------------------------------------------------------------------------
# 2c. End contract
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts/<int:contract_id>/end", methods=["POST"])
@login_required("club")
def end_contract(contract_id: int):
    club_id = session["user_id"]
    contract = _get_owned_contract(contract_id)
    if contract["status"] != "ACTIVE":
        flash("Contract is already ended.", "error")
        return redirect(url_for("contracts.list_contracts"))

    try:
        rows, _ = execute(
            """
            UPDATE contracts
            SET status = 'ENDED',
                end_date = GREATEST(DATE_ADD(start_date, INTERVAL 1 DAY), LEAST(end_date, CURDATE()))
            WHERE contract_id = %s AND club_id = %s AND status = 'ACTIVE'
            """,
            (contract_id, club_id),
        )
        if rows == 1:
            flash(f"Contract for {contract['player_name']} has been ended.", "success")
        else:
            flash("Contract could not be ended (it may already be ended).", "error")
    except pymysql.err.IntegrityError as exc:
        flash(friendly_db_error(exc), "error")

    return redirect(url_for("contracts.list_contracts"))


# ---------------------------------------------------------------------------
# 3. Expiring contracts (ACTIVE contracts ending within N days, default 60)
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts/expiring")
@login_required("club")
def expiring_contracts():
    club_id = session["user_id"]
    days = _parse_int(request.args.get("days", "60"))
    if days is None or days < 0 or days > 3650:
        flash("Days window must be a number between 0 and 3650. Defaulting to 60.", "error")
        days = 60

    contracts = query_all(
        """
        SELECT
            c.contract_id,
            p.name AS player_name,
            p.position,
            c.start_date,
            c.end_date,
            DATEDIFF(c.end_date, CURDATE()) AS days_remaining,
            c.monthly_salary,
            c.jersey_no
        FROM contracts c
        JOIN players p ON p.player_id = c.player_id
        WHERE c.club_id = %s
          AND c.status = 'ACTIVE'
          AND c.end_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL %s DAY)
        ORDER BY c.end_date ASC, p.name ASC
        """,
        (club_id, days),
    )
    return render_template("expiring_contracts.html", contracts=contracts, days=days)


# ---------------------------------------------------------------------------
# 4. Salary payments (per contract)
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts/<int:contract_id>/payments", methods=["GET", "POST"])
@login_required("club")
def contract_payments(contract_id: int):
    contract = _get_owned_contract(contract_id)
    today = date.today()
    min_month = _first_of_month(contract["start_date"])
    max_month = _first_of_month(contract["end_date"])

    default_month = min(max_month, max(min_month, _first_of_month(today)))
    form_data = {
        "salary_month": default_month.strftime("%Y-%m"),
        "amount": f"{contract['monthly_salary']:.2f}",
        "paid_on": today.isoformat(),
    }

    if request.method == "POST":
        raw_month = request.form.get("salary_month", "").strip()
        amount = _parse_decimal(request.form.get("amount", ""))
        paid_on = _parse_date(request.form.get("paid_on", ""))
        form_data = {
            "salary_month": raw_month,
            "amount": request.form.get("amount", ""),
            "paid_on": request.form.get("paid_on", ""),
        }

        salary_month = None
        if len(raw_month) == 7:  # YYYY-MM from <input type="month">
            salary_month = _parse_date(f"{raw_month}-01")
        elif len(raw_month) == 10:  # YYYY-MM-DD
            parsed = _parse_date(raw_month)
            if parsed is not None and parsed.day == 1:
                salary_month = parsed

        if salary_month is None:
            flash("Salary month must be a valid month (YYYY-MM or first day of month YYYY-MM-01).", "error")
        elif salary_month < min_month or salary_month > max_month:
            flash(
                f"Salary month must lie within the contract period "
                f"({min_month.strftime('%Y-%m')} to {max_month.strftime('%Y-%m')}).",
                "error",
            )
        elif amount is None or amount <= 0:
            flash("Payment amount must be greater than 0.", "error")
        elif paid_on is None:
            flash("Please provide a valid payment date (YYYY-MM-DD).", "error")
        else:
            try:
                execute(
                    """
                    INSERT INTO salary_payments (contract_id, salary_month, amount, paid_on)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (contract_id, salary_month, amount, paid_on),
                )
                flash(
                    f"Recorded salary payment for {salary_month.strftime('%Y-%m')}.",
                    "success",
                )
                return redirect(url_for("contracts.contract_payments", contract_id=contract_id))
            except pymysql.err.IntegrityError as exc:
                flash(friendly_db_error(exc), "error")

    payments = query_all(
        """
        SELECT salary_month, amount, paid_on
        FROM salary_payments
        WHERE contract_id = %s
        ORDER BY salary_month DESC
        """,
        (contract_id,),
    )
    return render_template(
        "salary_payments.html",
        contract=contract,
        payments=payments,
        form_data=form_data,
        min_month=min_month,
        max_month=max_month,
    )


# ---------------------------------------------------------------------------
# 5. Outstanding payments report (recursive CTE month series)
# ---------------------------------------------------------------------------
@contracts_bp.route("/contracts/outstanding")
@login_required("club")
def outstanding_payments():
    club_id = session["user_id"]
    rows = query_all(
        """
        WITH RECURSIVE contract_months AS (
            SELECT
                c.contract_id,
                c.player_id,
                c.monthly_salary,
                c.start_date,
                c.end_date,
                CAST(DATE_FORMAT(c.start_date, '%%Y-%%m-01') AS DATE) AS salary_month,
                LEAST(
                    CAST(DATE_FORMAT(CURDATE(), '%%Y-%%m-01') AS DATE),
                    CAST(DATE_FORMAT(c.end_date, '%%Y-%%m-01') AS DATE)
                ) AS cutoff_month
            FROM contracts c
            WHERE c.club_id = %s
              AND c.status = 'ACTIVE'
              AND CAST(DATE_FORMAT(c.start_date, '%%Y-%%m-01') AS DATE)
                  <= LEAST(
                        CAST(DATE_FORMAT(CURDATE(), '%%Y-%%m-01') AS DATE),
                        CAST(DATE_FORMAT(c.end_date, '%%Y-%%m-01') AS DATE)
                     )
            UNION ALL
            SELECT
                cm.contract_id,
                cm.player_id,
                cm.monthly_salary,
                cm.start_date,
                cm.end_date,
                DATE_ADD(cm.salary_month, INTERVAL 1 MONTH),
                cm.cutoff_month
            FROM contract_months cm
            WHERE DATE_ADD(cm.salary_month, INTERVAL 1 MONTH) <= cm.cutoff_month
        )
        SELECT
            cm.contract_id,
            p.name AS player_name,
            p.position,
            cm.start_date,
            cm.end_date,
            cm.monthly_salary,
            COUNT(*) AS months_owed,
            COUNT(*) * cm.monthly_salary AS total_owed,
            GROUP_CONCAT(
                DATE_FORMAT(cm.salary_month, '%%Y-%%m')
                ORDER BY cm.salary_month
                SEPARATOR ', '
            ) AS unpaid_months
        FROM contract_months cm
        JOIN players p ON p.player_id = cm.player_id
        LEFT JOIN salary_payments sp
            ON sp.contract_id = cm.contract_id
           AND sp.salary_month = cm.salary_month
        WHERE sp.contract_id IS NULL
        GROUP BY
            cm.contract_id,
            p.name,
            p.position,
            cm.start_date,
            cm.end_date,
            cm.monthly_salary
        ORDER BY total_owed DESC, p.name ASC
        """,
        (club_id,),
    )
    grand_total = sum((r["total_owed"] for r in rows), Decimal("0.00"))
    return render_template(
        "outstanding_payments.html",
        rows=rows,
        grand_total=grand_total,
    )


class _AbortTx(Exception):
    """Internal sentinel to cleanly roll back a transaction after flashing a validation error."""
