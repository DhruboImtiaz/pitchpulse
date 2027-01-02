"""Seed script to populate PitchPulse with demonstration data.

First-time usage (empty database — seeds all four milestones):
    python seed.py

Non-destructive Milestone 2 upgrade on an existing Milestone 1 database:
    python seed.py --milestone2

Non-destructive Milestone 3 upgrade on an existing Milestone 2 database:
    python seed.py --milestone3

Intentional full reset (DESTRUCTIVE — deletes all 17 tables' rows and re-seeds):
    python seed.py --reset

All demonstration accounts use the password: password123
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
import sys

from werkzeug.security import generate_password_hash

import config
from db import TABLES_IN_DELETE_ORDER, get_db_connection
from shop_routes import save_order

DEMO_PASSWORD = "password123"

# Child tables strictly before parent tables (respects ON DELETE RESTRICT)
MILESTONE2_TABLES_DELETE_ORDER = (
    "ATTENDS",
    "TRAINING_SESSION",
    "SALARY_PAYMENT",
    "CONTRACT",
    "PLAYER",
)

MILESTONE3_TABLES_DELETE_ORDER = (
    "PLAYS_IN",
    "AVAILABILITY_RECORD",
)

COMPOSITE_PK_TABLES = ("ORDER_ITEM", "SHORTLISTS", "PLAYS_IN", "ATTENDS", "SALARY_PAYMENT", "FOLLOWS")


def has_existing_data(cursor, tables=TABLES_IN_DELETE_ORDER):
    """Return True if any table in `tables` already contains rows."""
    for table in tables:
        cursor.execute(f"SELECT COUNT(*) FROM {table}")
        if cursor.fetchone()[0] > 0:
            return True
    return False


def _months_ago_first(today, months_back):
    """Return the first day of the calendar month `months_back` months before `today`."""
    year = today.year
    month = today.month - months_back
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


def _dob_years_ago(today, years, extra_days=0):
    """Return a realistic birth date roughly `years` before `today`."""
    try:
        base = today.replace(year=today.year - years)
    except ValueError:
        base = today.replace(year=today.year - years, day=28)
    return base - timedelta(days=extra_days)


def insert_milestone2_data(cursor, today):
    """Insert compact Milestone 2 sample data (players, contracts, salaries, training, attendance).

    Looks up existing demo clubs by email rather than assuming fixed club IDs.
    """
    required_emails = ("barcelona@example.com", "realmadrid@example.com")
    club_ids = {}
    for email in required_emails:
        cursor.execute("SELECT club_id FROM CLUB WHERE email = %s", (email,))
        row = cursor.fetchone()
        if row is None:
            raise ValueError(
                f"Required demo club '{email}' was not found in CLUB. "
                "Cannot seed Milestone 2 sample data without existing demo clubs."
            )
        club_ids[email] = row[0]

    barca_id = club_ids["barcelona@example.com"]
    madrid_id = club_ids["realmadrid@example.com"]

    # 1. Players (8 total: 5 linked to Barcelona, 3 linked to Real Madrid)
    players_spec = [
        ("ter_stegen", "Marc-Andre ter Stegen", _dob_years_ago(today, 33, 40), "Goalkeeper"),
        ("pedri", "Pedri Gonzalez", _dob_years_ago(today, 23, 85), "Midfielder"),
        ("yamal", "Lamine Yamal", _dob_years_ago(today, 19, 30), "Forward"),
        ("araujo", "Ronald Araujo", _dob_years_ago(today, 27, 120), "Defender"),
        ("gavi", "Gavi Paez", _dob_years_ago(today, 22, 60), "Midfielder"),
        ("courtois", "Thibaut Courtois", _dob_years_ago(today, 33, 150), "Goalkeeper"),
        ("bellingham", "Jude Bellingham", _dob_years_ago(today, 22, 110), "Midfielder"),
        ("vinicius", "Vinicius Junior", _dob_years_ago(today, 25, 70), "Forward"),
    ]
    player_ids = {}
    for key, name, dob, position in players_spec:
        cursor.execute(
            "INSERT INTO PLAYER (name, date_of_birth, position) VALUES (%s, %s, %s)",
            (name, dob, position),
        )
        player_ids[key] = cursor.lastrowid

    # 2. Contracts covering every Milestone 2 state:
    # - Active expiring within 30 days (ter_stegen: +15d, courtois: +20d)
    # - Active ending outside 30-day window (pedri, bellingham, vinicius)
    # - Active joined recently after older past sessions (yamal: -3d)
    # - Ended contract for a former player eligible on earlier sessions (araujo: -150d to -5d)
    # - Scheduled future contract (gavi: +10d to +365d)
    contracts_spec = [
        ("c_ter_stegen", -200, 15, Decimal("180000.00"), 1, "Active", "ter_stegen", barca_id),
        ("c_pedri", -180, 180, Decimal("220000.00"), 8, "Active", "pedri", barca_id),
        ("c_yamal", -3, 300, Decimal("160000.00"), 19, "Active", "yamal", barca_id),
        ("c_araujo", -150, -5, Decimal("175000.00"), 4, "Ended", "araujo", barca_id),
        ("c_gavi", 10, 365, Decimal("150000.00"), 6, "Active", "gavi", barca_id),
        ("c_courtois", -190, 20, Decimal("210000.00"), 1, "Active", "courtois", madrid_id),
        ("c_bellingham", -200, 240, Decimal("260000.00"), 5, "Active", "bellingham", madrid_id),
        ("c_vinicius", -200, 260, Decimal("280000.00"), 7, "Active", "vinicius", madrid_id),
    ]
    contract_ids = {}
    for key, s_off, e_off, salary, jersey, status, p_key, c_id in contracts_spec:
        cursor.execute(
            """
            INSERT INTO CONTRACT
                (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                today + timedelta(days=s_off),
                today + timedelta(days=e_off),
                salary,
                jersey,
                status,
                player_ids[p_key],
                c_id,
            ),
        )
        contract_ids[key] = cursor.lastrowid

    # 3. Salary payments (at least 1 paid month and eligible unpaid months per contract)
    two_months_ago = _months_ago_first(today, 2)
    one_month_ago = _months_ago_first(today, 1)

    payments_spec = [
        ("c_ter_stegen", two_months_ago, Decimal("180000.00"), min(today, two_months_ago + timedelta(days=27))),
        ("c_pedri", one_month_ago, Decimal("220000.00"), min(today, one_month_ago + timedelta(days=25))),
        ("c_araujo", two_months_ago, Decimal("175000.00"), min(today, two_months_ago + timedelta(days=26))),
        ("c_courtois", one_month_ago, Decimal("210000.00"), min(today, one_month_ago + timedelta(days=25))),
        ("c_bellingham", one_month_ago, Decimal("260000.00"), min(today, one_month_ago + timedelta(days=25))),
        ("c_vinicius", one_month_ago, Decimal("280000.00"), min(today, one_month_ago + timedelta(days=25))),
    ]
    for c_key, salary_month, amount, paid_on in payments_spec:
        cursor.execute(
            """
            INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on)
            VALUES (%s, %s, %s, %s)
            """,
            (contract_ids[c_key], salary_month, amount, paid_on),
        )

    # 4. Training sessions (past, past unmarked for manual entry, and future)
    sessions_spec = [
        # Barcelona: 5 past sessions (session 5 left unmarked!) + 1 future session
        ("b_s1", -14, time(9, 30), time(11, 0), "Ciutat Esportiva Pitch 1", "Ball Possession & Pressing", barca_id),
        ("b_s2", -10, time(10, 0), time(11, 30), "Ciutat Esportiva Pitch 1", "Defensive Transitions", barca_id),
        ("b_s3", -7, time(9, 0), time(10, 30), "Ciutat Esportiva Pitch 2", "Set Pieces & Corners", barca_id),
        ("b_s4", -4, time(16, 0), time(17, 30), "Ciutat Esportiva Gym", "Recovery & Conditioning", barca_id),
        ("b_s5_unmarked", -2, time(10, 0), time(11, 30), "Ciutat Esportiva Pitch 1", "Match Preparation", barca_id),
        ("b_future", 3, time(10, 0), time(11, 30), "Ciutat Esportiva Pitch 1", "Tactical Shape", barca_id),
        # Real Madrid: 1 past session + 1 future session
        ("m_s1", -6, time(10, 0), time(11, 30), "Valdebebas Pitch 1", "Counter-Attacking", madrid_id),
        ("m_future", 4, time(10, 0), time(11, 30), "Valdebebas Pitch 1", "Finishing Drills", madrid_id),
    ]
    session_ids = {}
    for key, day_off, s_time, e_time, loc, focus, c_id in sessions_spec:
        cursor.execute(
            """
            INSERT INTO TRAINING_SESSION
                (session_date, start_time, end_time, location, focus, club_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (today + timedelta(days=day_off), s_time, e_time, loc, focus, c_id),
        )
        session_ids[key] = cursor.lastrowid

    # 5. Attendance marks
    # Note: Ter Stegen has 5 eligible started sessions (b_s1..b_s5_unmarked):
    #   2 Present (b_s1, b_s3), 1 Late (b_s2), 1 Absent (b_s4), 1 Unmarked (b_s5_unmarked)
    #   => 3 attended / 4 marked = 75.00% (exact worked example!).
    # Note: b_s5_unmarked has ZERO rows so it is ready for live attendance entry.
    attendance_rows = [
        ("ter_stegen", "b_s1", "Present"),
        ("pedri", "b_s1", "Present"),
        ("araujo", "b_s1", "Present"),
        ("ter_stegen", "b_s2", "Late"),
        ("pedri", "b_s2", "Present"),
        ("araujo", "b_s2", "Absent"),
        ("ter_stegen", "b_s3", "Present"),
        ("pedri", "b_s3", "Late"),
        ("araujo", "b_s3", "Late"),
        ("ter_stegen", "b_s4", "Absent"),
        ("pedri", "b_s4", "Absent"),
        ("courtois", "m_s1", "Present"),
        ("bellingham", "m_s1", "Present"),
        ("vinicius", "m_s1", "Late"),
    ]
    for p_key, s_key, status in attendance_rows:
        cursor.execute(
            "INSERT INTO ATTENDS (player_id, session_id, attendance_status) VALUES (%s, %s, %s)",
            (player_ids[p_key], session_ids[s_key], status),
        )


def _find_unique_contracted_player(cursor, club_id, player_name, target_date):
    """Look up a single player by name whose contract at `club_id` covers `target_date`."""
    cursor.execute(
        """
        SELECT p.player_id, c.start_date, c.end_date
        FROM PLAYER AS p
        JOIN CONTRACT AS c ON c.player_id = p.player_id
        WHERE c.club_id = %s
          AND p.name = %s
          AND c.start_date <= %s
          AND c.end_date >= %s
        """,
        (club_id, player_name, target_date, target_date),
    )
    rows = cursor.fetchall()
    if len(rows) != 1:
        raise ValueError(
            f"Expected exactly 1 contracted player named '{player_name}' for club #{club_id} "
            f"covering {target_date}, found {len(rows)}."
        )
    return {"player_id": rows[0][0], "start_date": rows[0][1], "end_date": rows[0][2]}


def insert_milestone3_data(cursor, today):
    """Insert Milestone 3 sample data into AVAILABILITY_RECORD and PLAYS_IN only.

    Identifies clubs by email, fixtures by clubs/status/dates/scores, and players by
    name plus contract coverage without assuming fixed numeric IDs.
    """
    required_emails = ("barcelona@example.com", "realmadrid@example.com")
    club_ids = {}
    for email in required_emails:
        cursor.execute("SELECT club_id FROM CLUB WHERE email = %s", (email,))
        row = cursor.fetchone()
        if row is None:
            raise ValueError(
                f"Required demo club '{email}' was not found in CLUB. "
                "Cannot seed Milestone 3 sample data without existing demo clubs."
            )
        club_ids[email] = row[0]

    barca_id = club_ids["barcelona@example.com"]
    madrid_id = club_ids["realmadrid@example.com"]

    # 1. Locate the completed Barcelona 2-1 Real Madrid match
    cursor.execute(
        """
        SELECT match_id, match_date
        FROM `MATCH`
        WHERE home_club_id = %s
          AND away_club_id = %s
          AND request_status = 'Accepted'
          AND home_score = 2
          AND away_score = 1
          AND TIMESTAMP(match_date, kickoff_time) <= NOW()
        ORDER BY match_date DESC
        """,
        (barca_id, madrid_id),
    )
    completed_matches = cursor.fetchall()
    if len(completed_matches) != 1:
        raise ValueError(
            f"Expected exactly 1 completed Accepted Barcelona 2-1 Real Madrid fixture, "
            f"found {len(completed_matches)}."
        )
    completed_match_id, completed_match_date = completed_matches[0]

    # 2. Locate the upcoming Accepted Barcelona vs Real Madrid match
    cursor.execute(
        """
        SELECT match_id, match_date
        FROM `MATCH`
        WHERE home_club_id = %s
          AND away_club_id = %s
          AND request_status = 'Accepted'
          AND home_score IS NULL
          AND away_score IS NULL
          AND TIMESTAMP(match_date, kickoff_time) > NOW()
        ORDER BY match_date ASC
        """,
        (barca_id, madrid_id),
    )
    upcoming_matches = cursor.fetchall()
    if len(upcoming_matches) != 1:
        raise ValueError(
            "Expected exactly 1 upcoming Accepted Barcelona vs Real Madrid fixture (no recorded score), "
            f"found {len(upcoming_matches)}. If older demo dates have passed, create a new future fixture "
            "using the Create Match and Match Requests pages."
        )
    _upcoming_match_id, upcoming_match_date = upcoming_matches[0]

    # 3. Verify contracted players on the completed match date (excludes Lamine Yamal who joined later)
    ter_stegen = _find_unique_contracted_player(cursor, barca_id, "Marc-Andre ter Stegen", completed_match_date)
    pedri = _find_unique_contracted_player(cursor, barca_id, "Pedri Gonzalez", completed_match_date)
    araujo = _find_unique_contracted_player(cursor, barca_id, "Ronald Araujo", completed_match_date)

    courtois = _find_unique_contracted_player(cursor, madrid_id, "Thibaut Courtois", completed_match_date)
    bellingham = _find_unique_contracted_player(cursor, madrid_id, "Jude Bellingham", completed_match_date)
    vinicius = _find_unique_contracted_player(cursor, madrid_id, "Vinicius Junior", completed_match_date)

    # Verify Barcelona and Real Madrid still have at least 2 eligible players on the upcoming match date
    _find_unique_contracted_player(cursor, barca_id, "Marc-Andre ter Stegen", upcoming_match_date)
    _find_unique_contracted_player(cursor, barca_id, "Pedri Gonzalez", upcoming_match_date)
    _find_unique_contracted_player(cursor, madrid_id, "Thibaut Courtois", upcoming_match_date)
    _find_unique_contracted_player(cursor, madrid_id, "Jude Bellingham", upcoming_match_date)

    # Verify Lamine Yamal has an active contract covering yesterday (for open injury starting yesterday)
    yamal_injury_start = today - timedelta(days=1)
    yamal_expected_return = today + timedelta(days=2)
    yamal = _find_unique_contracted_player(cursor, barca_id, "Lamine Yamal", yamal_injury_start)
    _find_unique_contracted_player(cursor, barca_id, "Lamine Yamal", today)

    # Pedri closed suspension: strictly inside Pedri's contract and finished before completed_match_date
    pedri_susp_start = completed_match_date - timedelta(days=20)
    pedri_susp_expected = pedri_susp_start + timedelta(days=5)
    pedri_susp_actual = pedri_susp_start + timedelta(days=6)
    if pedri_susp_start < pedri["start_date"] or pedri_susp_actual > completed_match_date:
        raise ValueError(
            "Pedri's contract dates cannot fit a closed suspension before the completed match."
        )

    # Vinicius overdue open injury: starts after completed_match_date, expected return before today
    vin_start = today - timedelta(days=5)
    if vin_start <= completed_match_date:
        vin_start = completed_match_date + timedelta(days=1)
    vin_expected = today - timedelta(days=1)
    if vin_start >= vin_expected or vin_start < vinicius["start_date"] or vin_start > vinicius["end_date"]:
        raise ValueError(
            "Cannot place an overdue open injury for Vinicius Junior after the completed match."
        )

    # 4. Insert PLAYS_IN rows for the completed Barcelona 2-1 Real Madrid match
    # Barcelona (Home): recorded performance matching official score (2 goals, 1 assist)
    # Real Madrid (Away): saved lineup with all 5 performance fields NULL for manual entry
    plays_in_rows = [
        (ter_stegen["player_id"], completed_match_id, "Home", "Starter", "Goalkeeper", 90, 0, 0, 0, 0),
        (pedri["player_id"], completed_match_id, "Home", "Starter", "Midfielder", 90, 2, 0, 0, 0),
        (araujo["player_id"], completed_match_id, "Home", "Substitute", "Defender", 20, 0, 1, 1, 0),
        (courtois["player_id"], completed_match_id, "Away", "Starter", "Goalkeeper", None, None, None, None, None),
        (bellingham["player_id"], completed_match_id, "Away", "Starter", "Midfielder", None, None, None, None, None),
        (vinicius["player_id"], completed_match_id, "Away", "Substitute", "Forward", None, None, None, None, None),
    ]
    insert_plays_in_sql = """
        INSERT INTO PLAYS_IN (
            player_id, match_id, side, lineup_role, position_played,
            minutes_played, goals, assists, yellow_cards, red_cards
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    for row in plays_in_rows:
        cursor.execute(insert_plays_in_sql, row)

    # 5. Insert AVAILABILITY_RECORD rows (1 open Yamal injury, 1 closed Pedri suspension, 1 overdue Vinicius injury)
    availability_rows = [
        ("Injury", "Hamstring strain during training", yamal_injury_start, yamal_expected_return, None, yamal["player_id"]),
        ("Suspension", "Yellow card accumulation suspension", pedri_susp_start, pedri_susp_expected, pedri_susp_actual, pedri["player_id"]),
        ("Injury", "Ankle sprain — overdue medical review", vin_start, vin_expected, None, vinicius["player_id"]),
    ]
    insert_avail_sql = """
        INSERT INTO AVAILABILITY_RECORD
            (`type`, description, start_date, expected_return, actual_return, player_id)
        VALUES (%s, %s, %s, %s, %s, %s)
    """
    for row in availability_rows:
        cursor.execute(insert_avail_sql, row)


def seed_milestone3_only(database_name=None):
    """Add Milestone 3 sample rows into AVAILABILITY_RECORD and PLAYS_IN only.

    Refuses if either new table already contains data or if required Milestone 1/2
    demo clubs, players, contracts, or fixtures are missing or ambiguous.
    """
    target_db = database_name if database_name is not None else config.DB_NAME
    today = date.today()

    connection = get_db_connection(database_name=target_db)
    cursor = connection.cursor()
    try:
        if has_existing_data(cursor, tables=MILESTONE3_TABLES_DELETE_ORDER):
            print(
                f"Milestone 3 tables in '{target_db}' already contain data. "
                "Add-only seeding cancelled to prevent duplicates or overwrites."
            )
            return False

        insert_milestone3_data(cursor, today)
        connection.commit()
        print(
            f"Milestone 3 sample data added to '{target_db}' successfully "
            "(existing Milestone 1 & 2 rows preserved)."
        )
        return True
    except ValueError as err:
        connection.rollback()
        print(f"ERROR: {err}")
        return False
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def seed_milestone2_only(database_name=None):
    """Add Milestone 2 sample data to an already-populated Milestone 1 database without touching Milestone 1 rows."""
    target_db = database_name if database_name is not None else config.DB_NAME
    today = date.today()

    connection = get_db_connection(database_name=target_db)
    cursor = connection.cursor()
    try:
        if has_existing_data(cursor, tables=MILESTONE2_TABLES_DELETE_ORDER):
            print(
                f"Milestone 2 tables in '{target_db}' already contain data. "
                "Add-only seeding cancelled to prevent duplicates or overwrites."
            )
            return False

        insert_milestone2_data(cursor, today)
        connection.commit()
        print(f"Milestone 2 sample data added to '{target_db}' successfully (existing Milestone 1 rows preserved).")
        return True
    except ValueError as err:
        connection.rollback()
        print(f"ERROR: {err}")
        return False
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def insert_market_data(cursor, today, club_ids, fan_ids):
    """Give both clubs and a fan a transaction they can view immediately."""
    barcelona = club_ids["Barcelona"]
    madrid = club_ids["Real Madrid"]
    pedri = _find_unique_contracted_player(cursor, barcelona, "Pedri Gonzalez", today)
    cursor.execute(
        """
        INSERT INTO SHORTLISTS (club_id, player_id, added_on, priority, note, trial_date, trial_result)
        VALUES (%s, %s, %s, 'High', 'Creative midfielder', %s, 'Excellent passing')
        """,
        (madrid, pedri["player_id"], today - timedelta(days=7), today - timedelta(days=2)),
    )
    cursor.execute(
        """
        INSERT INTO TRANSFER_OFFER (offer_date, transfer_fee, player_id, buying_club_id, selling_club_id)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (today, Decimal("50000000.00"), pedri["player_id"], madrid, barcelona),
    )

    products = [
        ("Home jersey", "Jersey", "M", Decimal("65.00"), 6, barcelona),
        ("Club scarf", "Scarf", "One size", Decimal("15.50"), 11, barcelona),
        ("Away jersey", "Jersey", "L", Decimal("60.00"), 4, madrid),
    ]
    product_ids = {}
    for product in products:
        cursor.execute(
            "INSERT INTO PRODUCT (name, category, size, price, stock_qty, club_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            product,
        )
        product_ids[product[0]] = cursor.lastrowid

    # Use the same checkout as the shop so stock is reduced exactly once.
    items = [
        (product_ids["Home jersey"], 1, Decimal("65.00"), "ARIF", 8),
        (product_ids["Club scarf"], 1, Decimal("15.50"), None, None),
    ]
    save_order(cursor, fan_ids["dhrubo@example.com"], items)


def seed_database(database_name=None, reset=False):
    """Insert full demonstration data for all milestones into the target database.

    If existing rows are found and reset is False, refuses to overwrite data
    and returns False. Returns True when seeding succeeds.
    """
    target_db = database_name if database_name is not None else config.DB_NAME
    now = datetime.now()
    today = now.date()
    password_hash = generate_password_hash(DEMO_PASSWORD)

    connection = get_db_connection(database_name=target_db)
    cursor = connection.cursor()

    try:
        if has_existing_data(cursor):
            if not reset:
                print(
                    f"Database '{target_db}' already contains data. "
                    "Seeding cancelled to protect existing records."
                )
                print("To add only Milestone 2 sample data to an existing Milestone 1 DB, run: python seed.py --milestone2")
                print("To intentionally clear all tables and re-seed, run: python seed.py --reset")
                return False

            for table in TABLES_IN_DELETE_ORDER:
                cursor.execute(f"DELETE FROM {table}")
                if table not in COMPOSITE_PK_TABLES:
                    cursor.execute(f"ALTER TABLE {table} AUTO_INCREMENT = 1")

        # 1. Clubs (6)
        clubs = [
            ("Barcelona", "Barcelona", "barcelona@example.com"),
            ("Real Madrid", "Madrid", "realmadrid@example.com"),
            ("Liverpool", "Liverpool", "liverpool@example.com"),
            ("Manchester City", "Manchester", "mancity@example.com"),
            ("Arsenal", "London", "arsenal@example.com"),
            ("Bayern Munich", "Munich", "bayern@example.com"),
        ]
        club_ids = {}
        for name, city, email in clubs:
            cursor.execute(
                "INSERT INTO CLUB (name, city, email, password_hash) VALUES (%s, %s, %s, %s)",
                (name, city, email, password_hash),
            )
            club_ids[name] = cursor.lastrowid

        # 2. Fans (3)
        fans = [
            ("Dhrubo", "dhrubo@example.com"),
            ("Aisha Rahman", "fan2@example.com"),
            ("Rafiq Islam", "fan3@example.com"),
        ]
        fan_ids = {}
        for name, email in fans:
            cursor.execute(
                "INSERT INTO FAN (name, email, password_hash) VALUES (%s, %s, %s)",
                (name, email, password_hash),
            )
            fan_ids[email] = cursor.lastrowid

        # 3. Follows relationships
        follows_rows = [
            (fan_ids["dhrubo@example.com"], club_ids["Barcelona"], now - timedelta(days=30)),
            (fan_ids["dhrubo@example.com"], club_ids["Real Madrid"], now - timedelta(days=25)),
            (fan_ids["dhrubo@example.com"], club_ids["Liverpool"], now - timedelta(days=15)),
            (fan_ids["fan2@example.com"], club_ids["Arsenal"], now - timedelta(days=20)),
            (fan_ids["fan2@example.com"], club_ids["Manchester City"], now - timedelta(days=10)),
        ]
        for fan_id, club_id, followed_on in follows_rows:
            cursor.execute(
                "INSERT INTO FOLLOWS (fan_id, club_id, followed_on) VALUES (%s, %s, %s)",
                (fan_id, club_id, followed_on),
            )

        # 4. Matches (10 scenarios covering every match state)
        matches_spec = [
            ("completed_1", -10, time(20, 0), "Spotify Camp Nou", "Accepted", 2, 1, Decimal("85.00"), 500, "Barcelona", "Real Madrid"),
            ("completed_0_0", -6, time(17, 30), "Anfield", "Accepted", 0, 0, Decimal("70.00"), 400, "Liverpool", "Arsenal"),
            ("awaiting_result", -2, time(19, 45), "Spotify Camp Nou", "Accepted", None, None, Decimal("90.00"), 300, "Barcelona", "Liverpool"),
            ("upcoming_partial", 5, time(20, 30), "Spotify Camp Nou", "Accepted", None, None, Decimal("120.00"), 50, "Barcelona", "Real Madrid"),
            ("sold_out", 7, time(18, 0), "Anfield", "Accepted", None, None, Decimal("110.00"), 10, "Liverpool", "Manchester City"),
            ("no_bookings", 12, time(19, 0), "Emirates Stadium", "Accepted", None, None, Decimal("75.00"), 200, "Arsenal", "Bayern Munich"),
            ("limited_seats", 14, time(21, 0), "Santiago Bernabeu", "Accepted", None, None, Decimal("95.00"), 10, "Real Madrid", "Bayern Munich"),
            ("pending_1", 18, time(20, 0), "Santiago Bernabeu", "Pending", None, None, Decimal("100.00"), 300, "Real Madrid", "Barcelona"),
            ("pending_2", 20, time(16, 30), "Etihad Stadium", "Pending", None, None, Decimal("80.00"), 250, "Manchester City", "Arsenal"),
            ("rejected_1", 22, time(19, 30), "Allianz Arena", "Rejected", None, None, Decimal("90.00"), 200, "Bayern Munich", "Liverpool"),
        ]
        match_ids = {}
        insert_match_sql = """
            INSERT INTO `MATCH` (
                match_date, kickoff_time, venue, request_status,
                home_score, away_score, ticket_price, capacity,
                home_club_id, away_club_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        for (
            key, day_offset, kickoff, venue, status,
            h_score, a_score, price, cap, home_name, away_name,
        ) in matches_spec:
            cursor.execute(
                insert_match_sql,
                (
                    today + timedelta(days=day_offset), kickoff, venue, status,
                    h_score, a_score, price, cap,
                    club_ids[home_name], club_ids[away_name],
                ),
            )
            match_ids[key] = cursor.lastrowid

        # 5. Ticket bookings (active + cancelled)
        bookings = [
            (now - timedelta(days=14), 2, Decimal("85.00"), "Booked", None, "dhrubo@example.com", "completed_1"),
            (now - timedelta(days=9), 3, Decimal("70.00"), "Booked", None, "fan2@example.com", "completed_0_0"),
            (now - timedelta(days=5), 1, Decimal("90.00"), "Booked", None, "dhrubo@example.com", "awaiting_result"),
            (now - timedelta(days=2), 2, Decimal("120.00"), "Booked", None, "dhrubo@example.com", "upcoming_partial"),
            (now - timedelta(days=2), 3, Decimal("120.00"), "Booked", None, "fan2@example.com", "upcoming_partial"),
            (now - timedelta(days=3), 2, Decimal("120.00"), "Cancelled", now - timedelta(days=1), "fan2@example.com", "upcoming_partial"),
            (now - timedelta(days=3), 4, Decimal("110.00"), "Booked", None, "dhrubo@example.com", "sold_out"),
            (now - timedelta(days=2), 6, Decimal("110.00"), "Booked", None, "fan2@example.com", "sold_out"),
            (now - timedelta(days=1), 4, Decimal("95.00"), "Booked", None, "fan2@example.com", "limited_seats"),
            (now - timedelta(hours=12), 3, Decimal("95.00"), "Booked", None, "fan3@example.com", "limited_seats"),
        ]
        insert_booking_sql = """
            INSERT INTO TICKET_BOOKING (
                booked_at, quantity, unit_price, status, cancelled_at, fan_id, match_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        for booked_at, qty, price, status, cancelled_at, fan_email, match_key in bookings:
            cursor.execute(
                insert_booking_sql,
                (booked_at, qty, price, status, cancelled_at, fan_ids[fan_email], match_ids[match_key]),
            )

        # 6. Milestone 2 sample data (players, contracts, salaries, training, attendance)
        insert_milestone2_data(cursor, today)

        # 7. Milestone 3 sample data (availability records and match lineups/performance)
        insert_milestone3_data(cursor, today)

        # 8. Scouting, an incoming transfer offer and a merchandise order
        insert_market_data(cursor, today, club_ids, fan_ids)

        connection.commit()
        print(f"Database '{target_db}' seeded successfully! (Demo password: {DEMO_PASSWORD})")
        return True
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def parse_cli_args(argv):
    """Validate CLI flags for seed.py. Returns (mode, error_message)."""
    allowed_flags = {"--reset", "--milestone2", "--milestone3"}
    unknown = [arg for arg in argv if arg not in allowed_flags]
    if unknown:
        return None, f"ERROR: Unsupported flag(s): {', '.join(unknown)}. Allowed: --milestone2, --milestone3, --reset."

    selected = [flag for flag in ("--reset", "--milestone2", "--milestone3") if flag in argv]
    if len(selected) > 1:
        return None, f"ERROR: Options {', '.join(selected)} are mutually exclusive."

    return (selected[0] if selected else "default"), None


if __name__ == "__main__":
    mode, cli_error = parse_cli_args(sys.argv[1:])
    if cli_error is not None:
        print(cli_error)
        sys.exit(1)

    if mode == "--milestone2":
        ok = seed_milestone2_only()
        sys.exit(0 if ok else 1)

    if mode == "--milestone3":
        ok = seed_milestone3_only()
        sys.exit(0 if ok else 1)

    ok = seed_database(reset=(mode == "--reset"))
    sys.exit(0 if ok else 1)
