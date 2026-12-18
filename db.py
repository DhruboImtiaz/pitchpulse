"""Raw PyMySQL database helpers and transaction management (no ORM)."""

from contextlib import contextmanager
import pymysql
from pymysql.cursors import DictCursor

from config import Config

ALLOWED_ISOLATION_LEVELS = {
    "READ UNCOMMITTED",
    "READ COMMITTED",
    "REPEATABLE READ",
    "SERIALIZABLE",
}


def get_connection(*, autocommit: bool = False):
    """Open a new PyMySQL connection using credentials from Config/.env."""
    return pymysql.connect(
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        database=Config.DB_NAME,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=autocommit,
    )


def query_all(sql: str, params=None) -> list[dict]:
    """Run a parameterized SELECT and return all matching rows as dicts."""
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            return list(cur.fetchall())
    finally:
        conn.close()


def query_one(sql: str, params=None) -> dict | None:
    """Run a parameterized SELECT and return a single row dict or None."""
    conn = get_connection(autocommit=True)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params or ())
            return cur.fetchone()
    finally:
        conn.close()


def execute(sql: str, params=None) -> tuple[int, int]:
    """Run a single parameterized write statement in a transaction.

    Returns (rowcount, lastrowid).
    """
    with transaction() as (_conn, cur):
        cur.execute(sql, params or ())
        return cur.rowcount, cur.lastrowid


@contextmanager
def transaction(isolation_level: str | None = None):
    """Context manager for an explicit MySQL transaction with automatic rollback.

    Opens the connection with autocommit=True so SET TRANSACTION ISOLATION LEVEL
    can run before START TRANSACTION without triggering MySQL error 1568.
    """
    conn = get_connection(autocommit=True)
    cur = conn.cursor()
    started = False
    try:
        if isolation_level is not None:
            level = isolation_level.upper().strip()
            if level not in ALLOWED_ISOLATION_LEVELS:
                raise ValueError(f"Unsupported isolation level: {isolation_level}")
            cur.execute(f"SET TRANSACTION ISOLATION LEVEL {level}")
        cur.execute("START TRANSACTION")
        started = True
        yield conn, cur
        conn.commit()
    except Exception:
        if started:
            conn.rollback()
        raise
    finally:
        cur.close()
        conn.close()


def friendly_db_error(exc: pymysql.err.IntegrityError) -> str:
    """Translate MySQL IntegrityError codes (1062, 3819, 1452, 1451) to clear user messages."""
    code = exc.args[0] if exc.args else None
    msg = str(exc.args[1]) if len(exc.args) > 1 else str(exc)

    if code == 1062:
        if "uq_clubs_name" in msg:
            return "A club with that name already exists."
        if "uq_clubs_email" in msg or "uq_fans_email" in msg:
            return "That email address is already registered."
        if "uq_contract_one_active_per_player" in msg:
            return "This player already has an ACTIVE contract."
        if "uq_contract_jersey_per_club" in msg:
            return "That jersey number is already assigned to another active player in your club."
        if "salary_payments.PRIMARY" in msg or "PRIMARY" in msg:
            return "A salary payment for that month has already been recorded for this contract."
        if "uq_match_fixture" in msg:
            return "A match between these two clubs on that date already exists."
        if "uq_one_active_booking_per_fan_match" in msg:
            return "You already have a confirmed booking for this match."
        return "This record duplicates an existing entry."

    if code == 3819:
        if "chk_contract_dates" in msg:
            return "Contract end date must be strictly after the start date."
        if "chk_contract_salary" in msg:
            return "Monthly salary must be greater than 0."
        if "chk_contract_jersey" in msg:
            return "Jersey number must be between 1 and 99."
        if "chk_payment_month" in msg:
            return "Salary month must be the first day of the month."
        if "chk_payment_amount" in msg:
            return "Payment amount must be greater than 0."
        if "chk_match_two_clubs" in msg:
            return "Home club and away club must be different."
        if "chk_match_scores_together" in msg:
            return "Both home and away scores must be provided together."
        if "chk_match_score_needs_accept" in msg:
            return "Scores can only be recorded for ACCEPTED matches."
        if "chk_match_price" in msg:
            return "Ticket price cannot be negative."
        if "chk_booking_qty" in msg:
            return "Booking quantity must be between 1 and 6."
        if "chk_booking_cancel" in msg:
            return "Invalid booking cancellation state."
        return "Input failed a database validation rule."

    if code == 1452:
        return "Referenced record does not exist."

    if code == 1451:
        return "Cannot delete or modify this record because related records depend on it."

    return "A database integrity error occurred. Please check your input and try again."
