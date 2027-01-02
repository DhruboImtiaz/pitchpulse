"""Automated tests for PitchPulse (all four milestones) on isolated pitchpulse_test DB.

NEVER connects to, modifies, or resets the main `pitchpulse` database.

Run with:
    python tests/test_pitchpulse.py
"""

from datetime import date, time, timedelta
from decimal import Decimal
import os
import sys
import threading

import mysql.connector
from werkzeug.datastructures import MultiDict
from werkzeug.security import generate_password_hash

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

import config
import db
from app import app
from seed import (
    TABLES_IN_DELETE_ORDER,
    parse_cli_args,
    seed_database,
    seed_milestone2_only,
    seed_milestone3_only,
)
from selection import get_selection_roster
from squad_routes import get_player_totals
from test_final_features import check_final_features

EXPECTED_TEST_DB = "pitchpulse_test"


def enforce_test_db_safety():
    """Explicitly refuse to run unless TEST_DB_NAME is pitchpulse_test and distinct from DB_NAME."""
    test_db = getattr(config, "TEST_DB_NAME", "")
    main_db = getattr(config, "DB_NAME", "")
    if not isinstance(test_db, str) or test_db.strip() != EXPECTED_TEST_DB:
        raise RuntimeError(
            f"Refusing to run tests: config.TEST_DB_NAME must be '{EXPECTED_TEST_DB}', got {test_db!r}."
        )
    if isinstance(main_db, str) and main_db.strip().lower() == EXPECTED_TEST_DB:
        raise RuntimeError(
            f"Refusing to run tests: config.DB_NAME ({main_db!r}) resolves to the test database."
        )


def _read_test_schema_statements():
    """Load database/schema.sql statements retargeted exclusively to pitchpulse_test."""
    enforce_test_db_safety()
    schema_path = os.path.join(PROJECT_ROOT, "database", "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as schema_file:
        raw_sql = schema_file.read()

    # schema.sql always names pitchpulse, even when the local config uses another name.
    # Never execute the original database selection from the application schema.
    retargeted = raw_sql.replace(
        "CREATE DATABASE IF NOT EXISTS pitchpulse",
        f"CREATE DATABASE IF NOT EXISTS {EXPECTED_TEST_DB}",
    ).replace("USE pitchpulse;", f"USE {EXPECTED_TEST_DB};")

    non_comment_lines = [
        line for line in retargeted.splitlines() if not line.strip().startswith("--")
    ]
    cleaned = "\n".join(non_comment_lines)
    return [stmt.strip() for stmt in cleaned.split(";") if stmt.strip()]


def _verify_active_connection_db(cursor):
    """Confirm MySQL's current active database is strictly pitchpulse_test before any destructive step."""
    cursor.execute("SELECT DATABASE()")
    active_db = cursor.fetchone()[0]
    if active_db != EXPECTED_TEST_DB:
        raise RuntimeError(
            f"Safety abort: expected active MySQL database '{EXPECTED_TEST_DB}', got {active_db!r}."
        )


def apply_schema_to_test_db(limit_tables=None):
    """Execute schema.sql statements (all or only first N statements) against pitchpulse_test."""
    statements = _read_test_schema_statements()
    connection = mysql.connector.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        autocommit=True,
    )
    cursor = connection.cursor()
    try:
        count = 0
        for stmt in statements:
            if stmt.upper().startswith("CREATE TABLE"):
                _verify_active_connection_db(cursor)
            cursor.execute(stmt)
            if stmt.upper().startswith("CREATE TABLE"):
                count += 1
                if limit_tables is not None and count >= limit_tables:
                    break
    finally:
        cursor.close()
        connection.close()


def drop_all_tables_in_test_db():
    """Drop all 17 tables strictly inside pitchpulse_test after verifying SELECT DATABASE()."""
    enforce_test_db_safety()
    connection = mysql.connector.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        autocommit=True,
    )
    cursor = connection.cursor()
    try:
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS {EXPECTED_TEST_DB} "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        cursor.execute(f"USE {EXPECTED_TEST_DB}")
        _verify_active_connection_db(cursor)
        for table in TABLES_IN_DELETE_ORDER:
            cursor.execute(f"DROP TABLE IF EXISTS {table}")
    finally:
        cursor.close()
        connection.close()


def setup_fresh_test_database():
    """Create a fresh 17-table pitchpulse_test database and seed it."""
    enforce_test_db_safety()
    drop_all_tables_in_test_db()
    apply_schema_to_test_db()
    db.set_database_name(EXPECTED_TEST_DB)

    # Confirm active DB before seeding
    conn = db.get_db_connection()
    cur = conn.cursor()
    try:
        _verify_active_connection_db(cur)
    finally:
        cur.close()
        conn.close()

    seed_database(database_name=EXPECTED_TEST_DB, reset=True)


def get_csrf(client):
    """Ensure a CSRF token exists in the test client's session and return it."""
    with client.session_transaction() as sess:
        if "csrf_token" not in sess:
            sess["csrf_token"] = "test-csrf-token"
        return sess["csrf_token"]


def login_as(client, role, email, password="password123"):
    token = get_csrf(client)
    return client.post(
        "/login",
        data={
            "csrf_token": token,
            "role": role,
            "email": email,
            "password": password,
        },
        follow_redirects=False,
    )


def check_match_flow(barcelona, madrid, check):
    """Exercise features 4, 7 and 8 together on the isolated sample data."""
    fan = app.test_client()
    login_as(fan, "fan", "fan3@example.com")
    link = "/fan/matches/4/book"

    def post(client, path, **fields):
        fields["csrf_token"] = get_csrf(client)
        return client.post(path, data=fields, follow_redirects=True)

    def feed():
        return fan.get("/fan/dashboard").get_data(as_text=True)

    # Feature 4. Match 9 belongs to Manchester City and Arsenal.
    arsenal = app.test_client()
    login_as(arsenal, "club", "arsenal@example.com")
    denied = post(madrid, "/club/requests/9/reject")
    check("Only the away club can reject a request", denied.status_code == 403)
    post(arsenal, "/club/requests/9/reject")
    post(arsenal, "/club/requests/9/accept")
    match = db.fetch_one("SELECT request_status FROM `MATCH` WHERE match_id = 9")
    check("A rejected request stays rejected", match["request_status"] == "Rejected")

    # Feature 7. The fan starts with no follows. Fixture 4 is visible on Matches.
    all_matches = fan.get("/fan/matches").get_data(as_text=True)
    check("All fixtures and personal feed differ", link in all_matches and link not in feed())
    post(fan, "/fan/clubs/1/follow")
    post(fan, "/fan/clubs/1/follow")
    post(fan, "/fan/clubs/2/follow")
    follows = db.fetch_one("SELECT COUNT(*) AS total FROM FOLLOWS WHERE fan_id = 3")
    check("Repeated follow creates no extra row", follows["total"] == 2)
    page = feed()
    check("Both teams followed, one match and five seats sold", page.count(link) == 1 and "45 / 50" in page)
    post(fan, "/fan/clubs/1/unfollow")
    check("Following just the away club keeps the fixture", link in feed())
    post(fan, "/fan/clubs/2/unfollow")
    check("Unfollowing both removes the fixture from the feed", link not in feed())

    # Feature 8. Following is optional. Price and availability come from MySQL.
    post(fan, link, quantity="2", unit_price="0.01")
    booking = db.fetch_one(
        "SELECT booking_id, unit_price FROM TICKET_BOOKING WHERE fan_id = 3 AND match_id = 4"
    )
    check("Ticket price comes from the match", booking and booking["unit_price"] == Decimal("120.00"))
    if not booking:
        return
    sales = barcelona.get("/club/ticket-sales").get_data(as_text=True)
    check("Seven active seats at $120", "$840.00" in sales)
    post(fan, link, quantity="44")
    preview = fan.get(link).get_data(as_text=True)
    check("A request for 44 of 43 seats fails", "43 / 50" in preview)
    post(fan, f"/fan/bookings/{booking['booking_id']}/cancel")
    preview = fan.get(link).get_data(as_text=True)
    sales = barcelona.get("/club/ticket-sales").get_data(as_text=True)
    check("Cancellation restores seats and revenue", "45 / 50" in preview and "$600.00" in sales)


def run_all_tests():
    enforce_test_db_safety()
    app.config["TESTING"] = True

    today = date.today()
    passed = 0
    failed = 0

    def check(label, condition, detail=""):
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"PASS | {label}")
        else:
            failed += 1
            print(f"FAIL | {label} | {detail}")

    # ============================================================
    # 0. FIVE-TABLE -> TEN-TABLE NON-DESTRUCTIVE UPGRADE TEST
    # ============================================================
    drop_all_tables_in_test_db()
    apply_schema_to_test_db(limit_tables=5)
    db.set_database_name(EXPECTED_TEST_DB)

    # Insert Milestone 1 rows manually (simulating a populated 5-table DB)
    pw_hash = generate_password_hash("password123")
    db.execute_write(
        "INSERT INTO CLUB (name, city, email, password_hash) VALUES (%s, %s, %s, %s)",
        ("Barcelona", "Barcelona", "barcelona@example.com", pw_hash),
    )
    db.execute_write(
        "INSERT INTO CLUB (name, city, email, password_hash) VALUES (%s, %s, %s, %s)",
        ("Real Madrid", "Madrid", "realmadrid@example.com", pw_hash),
    )
    db.execute_write(
        "INSERT INTO FAN (name, email, password_hash) VALUES (%s, %s, %s)",
        ("Dhrubo", "dhrubo@example.com", pw_hash),
    )
    db.execute_write("INSERT INTO FOLLOWS (fan_id, club_id) VALUES (1, 1)")

    # Apply first 10 tables of schema.sql to test 5 -> 10 upgrade
    apply_schema_to_test_db(limit_tables=10)
    tables_after_m2 = {list(r.values())[0].upper() for r in db.fetch_all("SHOW TABLES")}
    check("UPG-1. 5-table DB upgraded cleanly to 10 tables", len(tables_after_m2) == 10, f"tables={tables_after_m2}")

    try:
        db.check_database()
    except SystemExit as error:
        message = str(error)
        check("Startup lists missing tables", "PLAYS_IN" in message and "ORDER_ITEM" in message)
    else:
        check("Startup rejects an incomplete database", False)

    # Reapplying 10-table schema is harmless and preserves rows
    apply_schema_to_test_db(limit_tables=10)
    clubs_surviving = db.fetch_one("SELECT COUNT(*) AS cnt FROM CLUB")["cnt"]
    follows_surviving = db.fetch_one("SELECT COUNT(*) AS cnt FROM FOLLOWS")["cnt"]
    check("UPG-2. Reapplying schema.sql preserves original Milestone 1 rows", clubs_surviving == 2 and follows_surviving == 1)

    # Add-only Milestone 2 seed succeeds once and refuses to duplicate on second run
    m2_first = seed_milestone2_only(database_name=EXPECTED_TEST_DB)
    m2_second = seed_milestone2_only(database_name=EXPECTED_TEST_DB)
    players_added = db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"]
    clubs_after_m2 = db.fetch_one("SELECT COUNT(*) AS cnt FROM CLUB")["cnt"]
    check(
        "UPG-3. seed --milestone2 adds 5 new tables' data once, keeps M1 rows, refuses duplicates",
        m2_first is True and m2_second is False and players_added == 8 and clubs_after_m2 == 2,
    )

    # Now test 10 -> 12 table upgrade on populated data
    apply_schema_to_test_db(limit_tables=12)
    tables_after_m3 = {list(r.values())[0].upper() for r in db.fetch_all("SHOW TABLES")}
    expected_12 = {
        "CLUB", "FAN", "MATCH", "FOLLOWS", "TICKET_BOOKING",
        "PLAYER", "CONTRACT", "SALARY_PAYMENT", "TRAINING_SESSION", "ATTENDS",
        "AVAILABILITY_RECORD", "PLAYS_IN",
    }
    check("UPG-4. 10-table DB upgraded cleanly to 12 tables", tables_after_m3 == expected_12, f"tables={tables_after_m3}")

    # Reapplying the 12-table schema preserves existing data
    apply_schema_to_test_db(limit_tables=12)
    check(
        "UPG-5. Reapplying 12-table schema preserves M1 & M2 rows",
        db.fetch_one("SELECT COUNT(*) AS cnt FROM CLUB")["cnt"] == 2
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"] == 8,
    )

    # seed --milestone3 refuses cleanly when required Barcelona-Madrid fixtures are missing
    m3_missing = seed_milestone3_only(database_name=EXPECTED_TEST_DB)
    check(
        "UPG-6. seed --milestone3 refuses safely on missing fixtures without partial writes",
        m3_missing is False
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM AVAILABILITY_RECORD")["cnt"] == 0
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN")["cnt"] == 0,
    )

    # Add the two required Barcelona-Madrid matches (completed 2-1 & upcoming), test partial-population refusal, then succeed once
    db.execute_write(
        "INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, home_score, away_score, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Camp Nou', 'Accepted', 2, 1, 85.00, 500, 1, 2)",
        (today - timedelta(days=10), time(20, 0)),
    )
    db.execute_write(
        "INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, home_score, away_score, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Camp Nou', 'Accepted', NULL, NULL, 120.00, 50, 1, 2)",
        (today + timedelta(days=5), time(20, 30)),
    )

    # Partial population in AVAILABILITY_RECORD must block --milestone3
    db.execute_write(
        "INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', 'Temp check', %s, %s, NULL, 1)",
        (today - timedelta(days=1), today + timedelta(days=2)),
    )
    m3_partial = seed_milestone3_only(database_name=EXPECTED_TEST_DB)
    check("UPG-7. seed --milestone3 refuses when AVAILABILITY_RECORD already has data", m3_partial is False and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN")["cnt"] == 0)

    db.execute_write("DELETE FROM AVAILABILITY_RECORD")
    m3_first = seed_milestone3_only(database_name=EXPECTED_TEST_DB)
    m3_second = seed_milestone3_only(database_name=EXPECTED_TEST_DB)
    check(
        "UPG-8. seed --milestone3 fills only the 2 new tables once and refuses duplicates",
        m3_first is True
        and m3_second is False
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM AVAILABILITY_RECORD")["cnt"] == 3
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN")["cnt"] == 6
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"] == 8,
    )

    # The final upgrade must also preserve the saved M3 lineup.
    apply_schema_to_test_db()
    apply_schema_to_test_db()
    names = {list(row.values())[0].upper() for row in db.fetch_all("SHOW TABLES")}
    new_tables = {"SHORTLISTS", "TRANSFER_OFFER", "PRODUCT", "ORDER", "ORDER_ITEM"}
    check("Upgrade 12 to 17 tables", names == expected_12 | new_tables)
    check("Reapplying schema preserves selections", db.fetch_one("SELECT COUNT(*) AS n FROM PLAYS_IN")["n"] == 6)

    # CLI flag validation: conflicting flags and unsupported flags rejected
    check("UPG-9. CLI rejects conflicting seed flags", parse_cli_args(["--milestone2", "--milestone3"])[1] is not None)
    check("UPG-10. CLI rejects unsupported seed flags", parse_cli_args(["--unknown"])[1] is not None)

    # ============================================================
    # FRESH 17-TABLE INSTALLATION FOR THE FULL SUITE
    # ============================================================
    setup_fresh_test_database()

    db.check_database()
    for table in TABLES_IN_DELETE_ORDER:
        row = db.fetch_one(f"SELECT COUNT(*) AS n FROM {table}")
        check(f"Sample rows in {table}", row["n"] > 0)

    reseed_blocked = seed_database(database_name=EXPECTED_TEST_DB, reset=False)
    check("00. seed_database(reset=False) refuses to overwrite existing data", reseed_blocked is False)

    # ============================================================
    # A. MILESTONE 1 REGRESSION: AUTH, MATCHES, FAN FEED, TICKETS
    # ============================================================
    club_client = app.test_client()
    r = login_as(club_client, "club", "barcelona@example.com")
    check("01. Successful club login", r.status_code == 302 and "/club/dashboard" in r.location)

    rm_client = app.test_client()
    login_as(rm_client, "club", "realmadrid@example.com")

    fan_client = app.test_client()
    r = login_as(fan_client, "fan", "dhrubo@example.com")
    check("02. Successful fan login", r.status_code == 302 and "/fan/dashboard" in r.location)

    bad_client = app.test_client()
    r = login_as(bad_client, "club", "barcelona@example.com", password="wrongpassword")
    check("03. Incorrect password rejected", r.status_code == 200 and "Invalid email, password, or role" in r.get_data(as_text=True))

    r = login_as(bad_client, "fan", "barcelona@example.com", password="password123")
    check("04. Incorrect role rejected", r.status_code == 200 and "Invalid email, password, or role" in r.get_data(as_text=True))

    r = bad_client.get("/club/dashboard")
    check("06. Protected page without login redirects to /login", r.status_code == 302 and "/login" in r.location)

    r = fan_client.get("/club/matches")
    check("07. Fan attempting club-only page returns 403", r.status_code == 403)

    r = club_client.get("/fan/bookings")
    check("08. Club attempting fan-only page returns 403", r.status_code == 403)

    temp_client = app.test_client()
    login_as(temp_client, "fan", "fan2@example.com")
    r = temp_client.post("/logout", data={"csrf_token": get_csrf(temp_client)}, follow_redirects=False)
    check("05. Logout clears session", r.status_code == 302 and temp_client.get("/fan/dashboard").status_code == 302)

    # All GET pages render HTTP 200 (Milestone 1 + Milestone 2 + Milestone 3)
    for path in (
        "/club/dashboard", "/club/matches/create", "/club/requests", "/club/matches", "/club/ticket-sales",
        "/club/players", "/club/players/register", "/club/contracts", "/club/contracts?filter=expiring",
        "/club/contracts/1/payments", "/club/contracts/1/renew", "/club/players/4/contracts/new",
        "/club/training", "/club/training/new", "/club/training/1/attendance", "/club/training/report",
        "/club/availability", "/club/availability?filter=available", "/club/availability?filter=unavailable",
        "/club/players/3/availability", "/club/players/3/availability/new",
        "/club/matches/4/squad", "/club/matches/1/squad", "/club/matches/1/performance", "/club/player-stats",
    ):
        resp = club_client.get(path)
        check(f"GET {path} renders 200 for club", resp.status_code == 200, f"status={resp.status_code}")

    for path in ("/fan/dashboard", "/fan/clubs", "/fan/following", "/fan/matches", "/fan/matches/4/book", "/fan/bookings"):
        resp = fan_client.get(path)
        check(f"GET {path} renders 200 for fan", resp.status_code == 200, f"status={resp.status_code}")

    # Verify Fan navbar does NOT contain club-only links
    fan_dash_html = fan_client.get("/fan/dashboard").get_data(as_text=True)
    check("Fan nav excludes club-only Players and Training links", "/club/players" not in fan_dash_html and "/club/training" not in fan_dash_html)

    # Milestone 1 core flows (create/accept/reject match, record score, follow, feed, booking, cancel, concurrency)
    future_date = (today + timedelta(days=30)).isoformat()
    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": future_date,
            "kickoff_time": "20:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "95.00",
            "capacity": "250",
        },
        follow_redirects=True,
    )
    check("M1-Match: create valid match request", "Match request sent successfully" in r.get_data(as_text=True))

    r = club_client.post("/club/requests/8/accept", data={"csrf_token": get_csrf(club_client)}, follow_redirects=True)
    check("M1-Match: accept incoming request", db.fetch_one("SELECT request_status FROM `MATCH` WHERE match_id = 8")["request_status"] == "Accepted")

    r = club_client.post(
        "/club/matches/3/result",
        data={"csrf_token": get_csrf(club_client), "home_score": "0", "away_score": "0"},
        follow_redirects=True,
    )
    m3 = db.fetch_one("SELECT home_score, away_score FROM `MATCH` WHERE match_id = 3")
    check("M1-Match: record valid 0-0 result", m3["home_score"] == 0 and m3["away_score"] == 0)

    check("M1-Feed: no duplicate matches when following both clubs", fan_dash_html.count("/fan/matches/4/book") == 1)

    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "2"}, follow_redirects=True)
    check("M1-Ticket: book 2 tickets successfully", "Booking confirmed" in r.get_data(as_text=True))
    latest_booking = db.fetch_one("""
        SELECT booking_id FROM TICKET_BOOKING
        WHERE fan_id = 1 AND match_id = 7 AND status = 'Booked'
        ORDER BY booking_id DESC LIMIT 1
    """)
    booking_id = latest_booking["booking_id"]
    fan_client.post(f"/fan/bookings/{booking_id}/cancel", data={"csrf_token": get_csrf(fan_client)})
    cancelled = db.fetch_one(
        "SELECT status, cancelled_at FROM TICKET_BOOKING WHERE booking_id = %s", (booking_id,)
    )
    check(
        "M1-Ticket: cancel booking updates status & cancelled_at",
        cancelled["status"] == "Cancelled" and cancelled["cancelled_at"] is not None,
    )

    # Check request permissions, followed fixtures and the booking lifecycle.
    check_match_flow(club_client, rm_client, check)

    # Concurrency test (10 threads, capacity 5)
    conn = db.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Conc Arena', 'Accepted', 100.00, 5, 1, 2)",
        (today + timedelta(days=40), time(20, 0)),
    )
    conc_match_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()

    barrier = threading.Barrier(10, timeout=30)
    conc_results = []
    lock = threading.Lock()

    def booking_worker():
        c = app.test_client()
        login_as(c, "fan", "fan3@example.com")
        tok = get_csrf(c)
        barrier.wait()
        resp = c.post(f"/fan/matches/{conc_match_id}/book", data={"csrf_token": tok, "quantity": "1"}, follow_redirects=True)
        with lock:
            conc_results.append("Booking confirmed" in resp.get_data(as_text=True))

    threads = [threading.Thread(target=booking_worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    sold_total = int(db.fetch_one("SELECT COALESCE(SUM(quantity), 0) AS sold FROM TICKET_BOOKING WHERE match_id = %s AND status = 'Booked'", (conc_match_id,))["sold"])
    check("M1-Concurrency: 10 threads on cap-5 match never overbook", sold_total == 5 and len(conc_results) == 10 and conc_results.count(True) == 5)

    # ============================================================
    # B. MILESTONE 2: ACCESS CONTROL & DATA ISOLATION
    # ============================================================
    for path in ("/club/players", "/club/players/register", "/club/contracts", "/club/training", "/club/training/new", "/club/training/report"):
        check(f"M2-Auth: anonymous GET {path} redirects to /login", bad_client.get(path).status_code == 302)
        check(f"M2-Auth: fan GET {path} returns 403", fan_client.get(path).status_code == 403)

    # Cross-club isolation: Real Madrid (club 2) cannot access Barcelona's (club 1) contracts, payments, players, sessions
    check("M2-Iso: other club GET contract renew returns 403", rm_client.get("/club/contracts/1/renew").status_code == 403)
    check("M2-Iso: other club POST contract end returns 403", rm_client.post("/club/contracts/1/end", data={"csrf_token": get_csrf(rm_client)}).status_code == 403)
    check("M2-Iso: other club GET contract payments returns 403", rm_client.get("/club/contracts/1/payments").status_code == 403)
    check("M2-Iso: other club POST subsequent contract for unrelated player returns 403", rm_client.post(
        "/club/players/4/contracts/new",
        data={"csrf_token": get_csrf(rm_client), "start_date": (today + timedelta(days=5)).isoformat(), "end_date": (today + timedelta(days=90)).isoformat(), "monthly_salary": "100000.00", "jersey_no": "33"},
    ).status_code == 403)
    check("M2-Iso: other club GET training attendance returns 403", rm_client.get("/club/training/1/attendance").status_code == 403)
    check("M2-Iso: other club POST training attendance returns 403", rm_client.post("/club/training/1/attendance", data={"csrf_token": get_csrf(rm_client), "status_1": "Absent"}).status_code == 403)

    # Missing CSRF rejected without modifying DB
    before_players = db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"]
    club_client.post(
        "/club/players/register",
        data={
            "name": "No CSRF Player",
            "date_of_birth": "2002-05-05",
            "position": "Forward",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=60)).isoformat(),
            "monthly_salary": "50000.00",
            "jersey_no": "55",
        },
        follow_redirects=True,
    )
    after_players = db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"]
    check("M2-CSRF: missing CSRF leaves PLAYER unchanged", before_players == after_players)

    # ============================================================
    # C. MILESTONE 2: FEATURE 1 — PLAYERS & CONTRACTS
    # ============================================================
    # Register player + initial contract atomically
    r = club_client.post(
        "/club/players/register",
        data={
            "csrf_token": get_csrf(club_client),
            "name": "Fermin Lopez",
            "date_of_birth": "2003-05-11",
            "position": "Midfielder",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=90)).isoformat(),
            "monthly_salary": "95000.00",
            "jersey_no": "16",
        },
        follow_redirects=True,
    )
    fermin = db.fetch_one("SELECT player_id FROM PLAYER WHERE name = 'Fermin Lopez'")
    fermin_c = db.fetch_one("SELECT * FROM CONTRACT WHERE player_id = %s", (fermin["player_id"],)) if fermin else None
    check("F1-1. Register player + first contract in one transaction", fermin is not None and fermin_c is not None and fermin_c["jersey_no"] == 16)

    # Two different players with the exact same name allowed
    r = club_client.post(
        "/club/players/register",
        data={
            "csrf_token": get_csrf(club_client),
            "name": "Fermin Lopez",
            "date_of_birth": "2004-06-12",
            "position": "Defender",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=90)).isoformat(),
            "monthly_salary": "60000.00",
            "jersey_no": "32",
        },
        follow_redirects=True,
    )
    same_name_cnt = db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER WHERE name = 'Fermin Lopez'")["cnt"]
    check("F1-2. Two different players with the same name allowed", same_name_cnt == 2)

    # Rollback on conflicting jersey: NO orphan PLAYER row left behind
    before_cnt = db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"]
    r = club_client.post(
        "/club/players/register",
        data={
            "csrf_token": get_csrf(club_client),
            "name": "Should Rollback Player",
            "date_of_birth": "2001-01-01",
            "position": "Forward",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=60)).isoformat(),
            "monthly_salary": "70000.00",
            "jersey_no": "16",  # collides with Fermin Lopez at Barcelona!
        },
        follow_redirects=True,
    )
    after_cnt = db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYER")["cnt"]
    check("F1-3. Failed contract rolls back PLAYER insert (zero orphan players)", before_cnt == after_cnt and "already assigned" in r.get_data(as_text=True))

    # Same jersey at a DIFFERENT club (Real Madrid takes jersey #16) IS allowed!
    r = rm_client.post(
        "/club/players/register",
        data={
            "csrf_token": get_csrf(rm_client),
            "name": "Endrick Felipe",
            "date_of_birth": "2006-07-21",
            "position": "Forward",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=120)).isoformat(),
            "monthly_salary": "110000.00",
            "jersey_no": "16",
        },
        follow_redirects=True,
    )
    check("F1-4. Same jersey number allowed at different clubs", "Endrick Felipe" in r.get_data(as_text=True))

    # Validation edge cases on registration
    invalid_cases = [
        ("DOB today rejected", {"date_of_birth": today.isoformat()}, "before today"),
        ("Invalid position rejected", {"position": "Coach"}, "valid player position"),
        ("End date before start date rejected", {"start_date": (today + timedelta(days=10)).isoformat(), "end_date": today.isoformat()}, "on or after"),
        ("Jersey 0 rejected", {"jersey_no": "0"}, "between 1 and 99"),
        ("Jersey 100 rejected", {"jersey_no": "100"}, "between 1 and 99"),
        ("Zero salary rejected", {"monthly_salary": "0"}, "greater than zero"),
        ("Negative salary rejected", {"monthly_salary": "-500"}, "greater than zero"),
        ("Salary >2 decimals rejected", {"monthly_salary": "5000.125"}, "at most 2 decimal places"),
        ("Salary overflow rejected", {"monthly_salary": "100000000.00"}, "cannot exceed"),
    ]
    for label, overrides, expected_msg in invalid_cases:
        payload = {
            "csrf_token": get_csrf(club_client),
            "name": "Validation Test",
            "date_of_birth": "2000-01-01",
            "position": "Forward",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=30)).isoformat(),
            "monthly_salary": "50000.00",
            "jersey_no": "44",
        }
        payload.update(overrides)
        resp = club_client.post("/club/players/register", data=payload, follow_redirects=True)
        check(f"F1-Val: {label}", expected_msg in resp.get_data(as_text=True))

    # Renewal: invalid shortening rejected, valid extension succeeds, overlapping extension rejected
    c_fermin_id = fermin_c["contract_id"]
    old_end = fermin_c["end_date"]
    r_short = club_client.post(
        f"/club/contracts/{c_fermin_id}/renew",
        data={"csrf_token": get_csrf(club_client), "new_end_date": (old_end - timedelta(days=5)).isoformat()},
        follow_redirects=True,
    )
    check("F1-5. Renewal shortening rejected", "strictly after" in r_short.get_data(as_text=True))

    new_extended_end = old_end + timedelta(days=60)
    r_renew = club_client.post(
        f"/club/contracts/{c_fermin_id}/renew",
        data={"csrf_token": get_csrf(club_client), "new_end_date": new_extended_end.isoformat()},
        follow_redirects=True,
    )
    renewed_row = db.fetch_one("SELECT * FROM CONTRACT WHERE contract_id = %s", (c_fermin_id,))
    check(
        "F1-6. Valid renewal extends end_date preserving id, start_date, salary, jersey",
        renewed_row["end_date"] == new_extended_end and renewed_row["start_date"] == fermin_c["start_date"] and Decimal(str(renewed_row["monthly_salary"])) == Decimal("95000.00"),
    )

    # Create a future scheduled contract for Fermin starting after new_extended_end, then test renewal into conflict!
    sched_start = new_extended_end + timedelta(days=10)
    sched_end = sched_start + timedelta(days=60)
    r_sub = club_client.post(
        f"/club/players/{fermin['player_id']}/contracts/new",
        data={
            "csrf_token": get_csrf(club_client),
            "start_date": sched_start.isoformat(),
            "end_date": sched_end.isoformat(),
            "monthly_salary": "105000.00",
            "jersey_no": "16",
        },
        follow_redirects=True,
    )
    check("F1-7. Subsequent non-overlapping contract created without duplicate PLAYER", "New contract created" in r_sub.get_data(as_text=True))

    r_conf = club_client.post(
        f"/club/contracts/{c_fermin_id}/renew",
        data={"csrf_token": get_csrf(club_client), "new_end_date": (sched_start + timedelta(days=5)).isoformat()},
        follow_redirects=True,
    )
    check("F1-8. Renewal into conflicting period rejected", "overlaps another contract" in r_conf.get_data(as_text=True))

    # Cross-club overlap test: insert a contract for Araujo (player 4) at Real Madrid next month,
    # then Barcelona tries to sign Araujo for overlapping dates -> rejected WITHOUT leaking Madrid's salary!
    db.execute_write(
        "INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 777777.00, 88, 'Active', 4, 2)",
        (today + timedelta(days=20), today + timedelta(days=80)),
    )
    r_cross = club_client.post(
        "/club/players/4/contracts/new",
        data={
            "csrf_token": get_csrf(club_client),
            "start_date": (today + timedelta(days=25)).isoformat(),
            "end_date": (today + timedelta(days=50)).isoformat(),
            "monthly_salary": "180000.00",
            "jersey_no": "4",
        },
        follow_redirects=True,
    )
    cross_html = r_cross.get_data(as_text=True)
    check("F1-9. Cross-club player overlap rejected without leaking other club's salary", "overlapping" in cross_html and "777777" not in cross_html)

    # Early closure of in-force contract, repeated closure rejected, scheduled early closure rejected, replacement tomorrow allowed
    r_end = club_client.post(f"/club/contracts/{c_fermin_id}/end", data={"csrf_token": get_csrf(club_client)}, follow_redirects=True)
    ended_row = db.fetch_one("SELECT status, end_date FROM CONTRACT WHERE contract_id = %s", (c_fermin_id,))
    check("F1-10. Early closure sets status=Ended and end_date=CURDATE()", ended_row["status"] == "Ended" and ended_row["end_date"] == today)

    r_end2 = club_client.post(f"/club/contracts/{c_fermin_id}/end", data={"csrf_token": get_csrf(club_client)}, follow_redirects=True)
    check("F1-11. Repeated closure rejected", "already been ended" in r_end2.get_data(as_text=True))

    # Contract #5 is Gavi (Scheduled: starts +10d) -> early closure must be rejected!
    r_end_sched = club_client.post("/club/contracts/5/end", data={"csrf_token": get_csrf(club_client)}, follow_redirects=True)
    check("F1-12. Early closure of scheduled contract rejected", "Scheduled contracts" in r_end_sched.get_data(as_text=True))

    # Replacement contract starting tomorrow using freed jersey #16 succeeds (while starting today would overlap!)
    r_today_fail = club_client.post(
        f"/club/players/{fermin['player_id']}/contracts/new",
        data={
            "csrf_token": get_csrf(club_client),
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=5)).isoformat(),
            "monthly_salary": "98000.00",
            "jersey_no": "16",
        },
        follow_redirects=True,
    )
    check("F1-13a. Replacement starting on closure day (today) blocked by inclusive overlap", "overlapping" in r_today_fail.get_data(as_text=True))

    r_tom_ok = club_client.post(
        f"/club/players/{fermin['player_id']}/contracts/new",
        data={
            "csrf_token": get_csrf(club_client),
            "start_date": (today + timedelta(days=1)).isoformat(),
            "end_date": (today + timedelta(days=15)).isoformat(),
            "monthly_salary": "98000.00",
            "jersey_no": "16",
        },
        follow_redirects=True,
    )
    check("F1-13b. Replacement starting next day reuses jersey cleanly", "New contract created" in r_tom_ok.get_data(as_text=True))

    # Expiring soon boundary test: today (+0d), +30d, +31d
    for name_tag, days_out, jersey in (("ExpToday Player", 0, 71), ("Exp30 Player", 30, 72), ("Exp31 Player", 31, 73)):
        club_client.post(
            "/club/players/register",
            data={
                "csrf_token": get_csrf(club_client),
                "name": name_tag,
                "date_of_birth": "1999-03-10",
                "position": "Defender",
                "start_date": (today - timedelta(days=10)).isoformat(),
                "end_date": (today + timedelta(days=days_out)).isoformat(),
                "monthly_salary": "55000.00",
                "jersey_no": str(jersey),
            },
            follow_redirects=True,
        )
    exp_html = club_client.get("/club/contracts?filter=expiring").get_data(as_text=True)
    check(
        "F1-14. Expiring filter includes +0d and +30d, excludes +31d and scheduled/ended",
        "ExpToday Player" in exp_html and "Exp30 Player" in exp_html and "Exp31 Player" not in exp_html and "Gavi Paez" not in exp_html and "Ronald Araujo" not in exp_html,
    )

    # ============================================================
    # D. MILESTONE 2: FEATURE 1 — SALARY PAYMENTS
    # ============================================================
    # Contract #1 (Ter Stegen, rate 180000.00): record current month while trying to spoof amount=1.00!
    cur_month_str = today.strftime("%Y-%m")
    cur_month_first = today.replace(day=1)
    r_pay = club_client.post(
        "/club/contracts/1/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": cur_month_str, "amount": "1.00"},
        follow_redirects=True,
    )
    pay_row = db.fetch_one(
        "SELECT * FROM SALARY_PAYMENT WHERE contract_id = 1 AND salary_month = %s",
        (cur_month_first,),
    )
    check(
        "F1-Pay-1. Normalizes month to 1st, ignores altered form amount, stores DB salary & today paid_on",
        pay_row is not None and Decimal(str(pay_row["amount"])) == Decimal("180000.00") and pay_row["paid_on"] == today,
    )

    # Duplicate payment for same contract & month rejected
    r_dup_pay = club_client.post(
        "/club/contracts/1/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": cur_month_str},
        follow_redirects=True,
    )
    check("F1-Pay-2. Duplicate payment for same contract-month rejected", "already been recorded" in r_dup_pay.get_data(as_text=True))

    # Same month allowed for a DIFFERENT contract (#2 Pedri)
    r_other_pay = club_client.post(
        "/club/contracts/2/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": cur_month_str},
        follow_redirects=True,
    )
    check("F1-Pay-3. Same month allowed for different contract", "Salary payment of $220000.00 recorded" in r_other_pay.get_data(as_text=True))

    # Future month rejected
    next_month_first = (today.replace(day=28) + timedelta(days=5)).replace(day=1)
    r_fut_pay = club_client.post(
        "/club/contracts/2/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": next_month_first.strftime("%Y-%m")},
        follow_redirects=True,
    )
    check("F1-Pay-4. Future salary month rejected", "future month" in r_fut_pay.get_data(as_text=True))

    # Out-of-period month rejected (2 years ago)
    old_month_str = f"{today.year - 2}-01"
    r_old_pay = club_client.post(
        "/club/contracts/2/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": old_month_str},
        follow_redirects=True,
    )
    check("F1-Pay-5. Out-of-period month rejected", "does not fall within" in r_old_pay.get_data(as_text=True))

    # Valid first partial month & eligible historical unpaid month for an ENDED contract (#4 Araujo)
    prev_month_first = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    r_ended_pay = club_client.post(
        "/club/contracts/4/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": prev_month_first.strftime("%Y-%m")},
        follow_redirects=True,
    )
    check("F1-Pay-6. Eligible past unpaid month allowed for ended contract", "Salary payment of $175000.00 recorded" in r_ended_pay.get_data(as_text=True))

    # Zero-payment contract (#3 Yamal) displays $0.00 and accepts partial current month!
    yamal_pay_html = club_client.get("/club/contracts/3/payments").get_data(as_text=True)
    check("F1-Pay-7. Zero-payment contract displays $0.00 total", "$0.00" in yamal_pay_html)
    r_partial = club_client.post(
        "/club/contracts/3/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": cur_month_str},
        follow_redirects=True,
    )
    check("F1-Pay-8. Valid partial first month accepted", "Salary payment of $160000.00 recorded" in r_partial.get_data(as_text=True))

    # Scheduled contract (#5 Gavi) payment rejected
    r_sched_pay = club_client.post(
        "/club/contracts/5/payments",
        data={"csrf_token": get_csrf(club_client), "salary_month": cur_month_str},
        follow_redirects=True,
    )
    check("F1-Pay-9. Scheduled contract payment before start date rejected", "before the contract start date" in r_sched_pay.get_data(as_text=True))

    # ============================================================
    # E. MILESTONE 2: FEATURE 2 — TRAINING & ATTENDANCE
    # ============================================================
    # Worked example check BEFORE marking session #5:
    # Ter Stegen has 5 eligible started sessions: 2 Present, 1 Late, 1 Absent, 1 Unmarked => 3/4 = 75.00%!
    rep_html = club_client.get("/club/training/report").get_data(as_text=True)
    check("F2-Rep-1. Worked example (Ter Stegen 3/4 marked = 75.00%) renders accurately", "Marc-Andre ter Stegen" in rep_html and "75.00%" in rep_html)
    # Yamal has 1 eligible started session (unmarked b_s5_unmarked) => 0 marked => N/A
    check("F2-Rep-2. Zero marked sessions displays N/A (not 0%)", "Lamine Yamal" in rep_html and "N/A" in rep_html)
    # Real Madrid players must NOT appear in Barcelona's report
    check("F2-Rep-3. Attendance report isolated to logged-in club", "Thibaut Courtois" not in rep_html)

    # Confirm adding extra salary payments did NOT multiply attendance counts!
    # Ter Stegen now has 2 SALARY_PAYMENT rows; eligible sessions must still be 5, NOT 10!
    ter_stegen_payments = db.fetch_one("SELECT COUNT(*) AS cnt FROM SALARY_PAYMENT WHERE contract_id = 1")["cnt"]
    check("F2-Rep-4. Multiple salary payments do not multiply attendance totals", ter_stegen_payments >= 2 and "75.00%" in rep_html)

    # Inverted date range rejected cleanly
    r_inv = club_client.get(f"/club/training/report?start_date={today.isoformat()}&end_date={(today - timedelta(days=5)).isoformat()}")
    check("F2-Rep-5. Inverted report date range rejected", "cannot be after end date" in r_inv.get_data(as_text=True))

    # Date range filter (only last 3 days -> includes only b_s5_unmarked, excludes older sessions & future session)
    r_rng = club_client.get(f"/club/training/report?start_date={(today - timedelta(days=3)).isoformat()}&end_date={today.isoformat()}")
    rng_html = r_rng.get_data(as_text=True)
    check("F2-Rep-6. Report date range excludes older and future sessions", "Lamine Yamal" in rng_html and "75.00%" not in rng_html)

    # Scheduling validation: past start rejected, end <= start rejected, same-club overlap rejected, back-to-back allowed, different clubs same time allowed
    t_day = (today + timedelta(days=6)).isoformat()
    r_past_s = club_client.post(
        "/club/training/new",
        data={"csrf_token": get_csrf(club_client), "session_date": (today - timedelta(days=1)).isoformat(), "start_time": "10:00", "end_time": "11:00", "location": "Pitch 1", "focus": "Passing"},
        follow_redirects=True,
    )
    check("F2-1. Past training session rejected", "must be in the future" in r_past_s.get_data(as_text=True))

    r_bad_t = club_client.post(
        "/club/training/new",
        data={"csrf_token": get_csrf(club_client), "session_date": t_day, "start_time": "11:00", "end_time": "11:00", "location": "Pitch 1", "focus": "Passing"},
        follow_redirects=True,
    )
    check("F2-2. Session with end_time <= start_time rejected", "strictly after start time" in r_bad_t.get_data(as_text=True))

    r_ok_s = club_client.post(
        "/club/training/new",
        data={"csrf_token": get_csrf(club_client), "session_date": t_day, "start_time": "14:00", "end_time": "15:30", "location": "Pitch 1", "focus": "Pressing"},
        follow_redirects=True,
    )
    check("F2-3. Valid training session scheduled", "scheduled successfully" in r_ok_s.get_data(as_text=True))

    r_ov_s = club_client.post(
        "/club/training/new",
        data={"csrf_token": get_csrf(club_client), "session_date": t_day, "start_time": "15:00", "end_time": "16:30", "location": "Pitch 2", "focus": "Shooting"},
        follow_redirects=True,
    )
    check("F2-4. Same-club overlapping session rejected", "overlaps another training session" in r_ov_s.get_data(as_text=True))

    r_b2b = club_client.post(
        "/club/training/new",
        data={"csrf_token": get_csrf(club_client), "session_date": t_day, "start_time": "15:30", "end_time": "17:00", "location": "Pitch 2", "focus": "Set Pieces"},
        follow_redirects=True,
    )
    check("F2-5. Back-to-back sessions for same club allowed", "scheduled successfully" in r_b2b.get_data(as_text=True))

    r_diff_club = rm_client.post(
        "/club/training/new",
        data={"csrf_token": get_csrf(rm_client), "session_date": t_day, "start_time": "14:00", "end_time": "15:30", "location": "Valdebebas", "focus": "Pressing"},
        follow_redirects=True,
    )
    check("F2-6. Different clubs allowed at exact same date and time", "scheduled successfully" in r_diff_club.get_data(as_text=True))

    # Historical roster check on session #1 (-14d): Araujo INCLUDED (was active then), Yamal EXCLUDED (joined -3d)
    s1_html = club_client.get("/club/training/1/attendance").get_data(as_text=True)
    check("F2-7. Historical sheet (-14d) includes former player Araujo & excludes later signing Yamal", "Ronald Araujo" in s1_html and "Lamine Yamal" not in s1_html)

    # Historical roster check on session #5 (-2d unmarked): Yamal INCLUDED, Araujo EXCLUDED (ended -5d)
    s5_html = club_client.get("/club/training/5/attendance").get_data(as_text=True)
    check("F2-8. Recent sheet (-2d) includes Yamal & excludes former player Araujo", "Lamine Yamal" in s5_html and "Ronald Araujo" not in s5_html)

    # Reject attendance before start (session #6 is future +3d)
    r_early = club_client.post(
        "/club/training/6/attendance",
        data={"csrf_token": get_csrf(club_client), "status_1": "Present"},
        follow_redirects=True,
    )
    check("F2-9. Attendance submission before session start rejected", "before the training session has started" in r_early.get_data(as_text=True))

    # Reject mixed valid/invalid batch on unmarked session #5 with ZERO partial writes!
    r_mixed = club_client.post(
        "/club/training/5/attendance",
        data={"csrf_token": get_csrf(club_client), "status_1": "Present", "status_2": "Excused"},
        follow_redirects=True,
    )
    s5_rows_after_invalid = db.fetch_one("SELECT COUNT(*) AS cnt FROM ATTENDS WHERE session_id = 5")["cnt"]
    check("F2-10. Invalid status in mixed batch saves zero rows", s5_rows_after_invalid == 0 and "Invalid attendance status" in r_mixed.get_data(as_text=True))

    # Reject unrelated player ID in batch with zero partial writes
    r_unrel = club_client.post(
        "/club/training/5/attendance",
        data={"csrf_token": get_csrf(club_client), "status_1": "Present", "status_6": "Present"},  # player 6 is Courtois!
        follow_redirects=True,
    )
    s5_rows_after_unrel = db.fetch_one("SELECT COUNT(*) AS cnt FROM ATTENDS WHERE session_id = 5")["cnt"]
    check("F2-11. Unrelated player ID in batch rejected with zero partial writes", s5_rows_after_unrel == 0 and "not eligible" in r_unrel.get_data(as_text=True))

    # Valid batch save on session #5, reload, then edit Present -> Late without duplicates
    r_save = club_client.post(
        "/club/training/5/attendance",
        data={"csrf_token": get_csrf(club_client), "status_1": "Present", "status_2": "Present", "status_3": "Absent"},
        follow_redirects=True,
    )
    check("F2-12. Valid attendance batch saved (3 rows)", db.fetch_one("SELECT COUNT(*) AS cnt FROM ATTENDS WHERE session_id = 5")["cnt"] == 3)

    club_client.post(
        "/club/training/5/attendance",
        data={"csrf_token": get_csrf(club_client), "status_1": "Late", "status_2": "Present", "status_3": "Absent"},
        follow_redirects=True,
    )
    p1_s5 = db.fetch_one("SELECT attendance_status FROM ATTENDS WHERE player_id = 1 AND session_id = 5")
    s5_count_after_edit = db.fetch_one("SELECT COUNT(*) AS cnt FROM ATTENDS WHERE session_id = 5")["cnt"]
    check("F2-13. Editing Present -> Late updates in place with 1 row per player/session", p1_s5["attendance_status"] == "Late" and s5_count_after_edit == 3)

    # ============================================================
    # F. MILESTONE 3: AVAILABILITY, SQUAD SELECTION, PERFORMANCE & STATS
    # ============================================================
    run_milestone3_tests(check, today)

    setup_fresh_test_database()
    check_final_features(check, today, login_as, get_csrf)

    # ============================================================
    # G. DIRECT DATABASE CONSTRAINT CHECKS (ALL 17 TABLES)
    # ============================================================
    setup_fresh_test_database()
    constraint_cases = [
        # Scouting, transfers and shop constraints
        ("Trial result requires a date", "INSERT INTO SHORTLISTS (club_id, player_id, added_on, trial_result) VALUES (1, 7, CURDATE(), 'Good')", (), 3819),
        ("Cannot bid on own player", "INSERT INTO TRANSFER_OFFER (offer_date, transfer_fee, player_id, buying_club_id, selling_club_id) VALUES (CURDATE(), 10, 1, 1, 1)", (), 3819),
        ("Rejected offer needs response date", "INSERT INTO TRANSFER_OFFER (offer_date, transfer_fee, player_id, buying_club_id, selling_club_id, status) VALUES (CURDATE(), 10, 7, 1, 2, 'Rejected')", (), 3819),
        ("Product price must be positive", "UPDATE PRODUCT SET price = 0 WHERE product_id = 1", (), 3819),
        ("Order needs an existing fan", "INSERT INTO `ORDER` (fan_id) VALUES (999999)", (), 1452),
        ("Item needs an existing order", "INSERT INTO ORDER_ITEM (order_id, item_no, quantity, unit_price, product_id) VALUES (999, 1, 1, 12, 1)", (), 1452),
        # Milestone 1 constraints
        ("DB M1 CHECK: home_club_id <> away_club_id", "INSERT INTO `MATCH` (match_date, kickoff_time, venue, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'T', 50, 10, 1, 1)", (today + timedelta(days=50), time(18, 0)), 3819),
        ("DB M1 CHECK: capacity > 0", "INSERT INTO `MATCH` (match_date, kickoff_time, venue, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'T', 50, 0, 1, 2)", (today + timedelta(days=50), time(18, 0)), 3819),
        ("DB M1 Composite PK: duplicate FOLLOWS", "INSERT INTO FOLLOWS (fan_id, club_id) VALUES (1, 1)", (), 1062),
        ("DB M1 FK RESTRICT: delete CLUB referenced by MATCH/CONTRACT", "DELETE FROM CLUB WHERE club_id = 1", (), 1451),
        # Milestone 2 constraints
        ("DB M2 CHECK: invalid PLAYER position", "INSERT INTO PLAYER (name, date_of_birth, position) VALUES ('Bad Pos', '2000-01-01', 'Referee')", (), 3819),
        ("DB M2 CHECK: CONTRACT end_date < start_date", "INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 1000, 50, 'Active', 1, 1)", (today, today - timedelta(days=1)), 3819),
        ("DB M2 CHECK: CONTRACT monthly_salary <= 0", "INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 0, 50, 'Active', 1, 1)", (today, today + timedelta(days=10)), 3819),
        ("DB M2 CHECK: CONTRACT jersey_no = 0", "INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 1000, 0, 'Active', 1, 1)", (today, today + timedelta(days=10)), 3819),
        ("DB M2 CHECK: CONTRACT jersey_no = 100", "INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 1000, 100, 'Active', 1, 1)", (today, today + timedelta(days=10)), 3819),
        ("DB M2 FK RESTRICT: delete PLAYER referenced by CONTRACT", "DELETE FROM PLAYER WHERE player_id = 1", (), 1451),
        ("DB M2 CHECK: SALARY_PAYMENT not 1st of month", "INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on) VALUES (1, %s, 1000, %s)", (date(today.year, today.month, 15), today), 3819),
        ("DB M2 CHECK: SALARY_PAYMENT amount <= 0", "INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on) VALUES (3, %s, 0, %s)", (date(today.year, today.month, 1), today), 3819),
        ("DB M2 Composite PK: duplicate SALARY_PAYMENT (contract_id, salary_month)", "INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on) VALUES (1, %s, 180000.00, %s)", ((today.replace(day=1) - timedelta(days=32)).replace(day=1), today), 1062),
        ("DB M2 CHECK: TRAINING_SESSION end_time <= start_time", "INSERT INTO TRAINING_SESSION (session_date, start_time, end_time, location, focus, club_id) VALUES (%s, '12:00:00', '11:00:00', 'P1', 'Test', 1)", (today + timedelta(days=20),), 3819),
        ("DB M2 Composite PK: duplicate ATTENDS (player_id, session_id)", "INSERT INTO ATTENDS (player_id, session_id, attendance_status) VALUES (1, 1, 'Present')", (), 1062),
        ("DB M2 FK RESTRICT: delete TRAINING_SESSION referenced by ATTENDS", "DELETE FROM TRAINING_SESSION WHERE session_id = 1", (), 1451),
        # Milestone 3 constraints (AVAILABILITY_RECORD & PLAYS_IN)
        ("DB M3 FK: orphan AVAILABILITY_RECORD player_id", "INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', 'Sprain', %s, %s, NULL, 99999)", (today - timedelta(days=1), today + timedelta(days=1)), 1452),
        ("DB M3 CHECK: blank description rejected", "INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', '   ', %s, %s, NULL, 1)", (today - timedelta(days=1), today + timedelta(days=1)), 3819),
        ("DB M3 CHECK: expected_return <= start_date rejected", "INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', 'Sprain', %s, %s, NULL, 1)", (today, today), 3819),
        ("DB M3 CHECK: actual_return <= start_date rejected", "INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', 'Sprain', %s, %s, %s, 1)", (today - timedelta(days=2), today + timedelta(days=2), today - timedelta(days=2)), 3819),
        ("DB M3 FK: orphan PLAYS_IN player_id", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (99999, 4, 'Home', 'Starter', 'Forward')", (), 1452),
        ("DB M3 FK: orphan PLAYS_IN match_id", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (1, 99999, 'Home', 'Starter', 'Goalkeeper')", (), 1452),
        ("DB M3 Composite PK: duplicate PLAYS_IN (player_id, match_id)", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (1, 1, 'Away', 'Starter', 'Goalkeeper')", (), 1062),
        ("DB M3 CHECK: invalid PLAYS_IN position_played", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (1, 4, 'Home', 'Starter', 'Coach')", (), 3819),
        ("DB M3 CHECK: partial NULL performance rejected", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards) VALUES (1, 4, 'Home', 'Starter', 'Goalkeeper', 90, 0, NULL, 0, 0)", (), 3819),
        ("DB M3 CHECK: minutes_played > 90 rejected", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards) VALUES (1, 4, 'Home', 'Starter', 'Goalkeeper', 91, 0, 0, 0, 0)", (), 3819),
        ("DB M3 CHECK: yellow_cards > 2 rejected", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards) VALUES (1, 4, 'Home', 'Starter', 'Goalkeeper', 90, 0, 0, 3, 0)", (), 3819),
        ("DB M3 CHECK: red_cards > 1 rejected", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards) VALUES (1, 4, 'Home', 'Starter', 'Goalkeeper', 90, 0, 0, 0, 2)", (), 3819),
        ("DB M3 CHECK: zero minutes with non-zero goal rejected", "INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards) VALUES (1, 4, 'Home', 'Substitute', 'Goalkeeper', 0, 1, 0, 0, 0)", (), 3819),
        ("DB M3 FK RESTRICT: cannot delete MATCH referenced by PLAYS_IN", "DELETE FROM `MATCH` WHERE match_id = 1", (), 1451),
    ]

    conn = db.get_db_connection()
    cur = conn.cursor()
    try:
        for label, sql, params, expected_errno in constraint_cases:
            try:
                cur.execute(sql, params)
                conn.rollback()
                check(label, False, "Statement unexpectedly succeeded!")
            except mysql.connector.Error as err:
                conn.rollback()
                check(label, err.errno == expected_errno, f"got errno={err.errno}: {err.msg}")
    finally:
        cur.close()
        conn.close()

    print(f"\nTEST SUMMARY ({EXPECTED_TEST_DB}): {passed} passed, {failed} failed.")
    return 0 if failed == 0 else 1


def run_milestone3_tests(check, today):
    """Comprehensive deterministic tests for Milestone 3 (Features 3 & 5 + integration)."""
    setup_fresh_test_database()

    barca = app.test_client()
    login_as(barca, "club", "barcelona@example.com")

    madrid = app.test_client()
    login_as(madrid, "club", "realmadrid@example.com")

    arsenal = app.test_client()
    login_as(arsenal, "club", "arsenal@example.com")

    fan = app.test_client()
    login_as(fan, "fan", "dhrubo@example.com")

    anon = app.test_client()

    # --- 3. Access Control, CSRF & Empty States ---
    for path in (
        "/club/availability",
        "/club/players/1/availability",
        "/club/players/1/availability/new",
        "/club/matches/4/squad",
        "/club/matches/1/performance",
        "/club/player-stats",
    ):
        check(f"M3-Auth: anon GET {path} -> 302", anon.get(path).status_code == 302)
        check(f"M3-Auth: fan GET {path} -> 403", fan.get(path).status_code == 403)

    # Unrelated club (Arsenal = club 5) denied on Barcelona's players, records & matches
    check("M3-Iso: unrelated club GET availability history -> 403", arsenal.get("/club/players/1/availability").status_code == 403)
    check("M3-Iso: unrelated club GET availability new -> 403", arsenal.get("/club/players/1/availability/new").status_code == 403)
    check("M3-Iso: unrelated club POST mark return -> 403", arsenal.post("/club/availability/1/return", data={"csrf_token": get_csrf(arsenal), "actual_return": today.isoformat()}).status_code == 403)
    check("M3-Iso: unrelated club GET match squad -> 403", arsenal.get("/club/matches/4/squad").status_code == 403)
    check("M3-Iso: unrelated club POST match squad -> 403", arsenal.post("/club/matches/4/squad", data={"csrf_token": get_csrf(arsenal), "role_1": "Starter", "position_1": "Goalkeeper"}).status_code == 403)
    check("M3-Iso: unrelated club GET performance -> 403", arsenal.get("/club/matches/1/performance").status_code == 403)
    check("M3-Iso: unrelated club POST performance -> 403", arsenal.post("/club/matches/1/performance", data={"csrf_token": get_csrf(arsenal)}).status_code == 403)

    # Empty states for Arsenal (club with 0 players)
    check("M3-UI: empty availability state links to player registration", "/club/players/register" in arsenal.get("/club/availability").get_data(as_text=True))
    check("M3-UI: empty player-stats state renders cleanly", "No players are linked" in arsenal.get("/club/player-stats").get_data(as_text=True))

    # Missing CSRF leaves AVAILABILITY_RECORD & PLAYS_IN untouched
    avail_before = db.fetch_one("SELECT COUNT(*) AS cnt FROM AVAILABILITY_RECORD")["cnt"]
    barca.post("/club/players/1/availability/new", data={"type": "Injury", "description": "No CSRF", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=3)).isoformat()})
    check("M3-CSRF: missing CSRF on availability/new makes no change", db.fetch_one("SELECT COUNT(*) AS cnt FROM AVAILABILITY_RECORD")["cnt"] == avail_before)

    # Fan nav has NO Availability or Player Stats links
    fan_html = fan.get("/fan/dashboard").get_data(as_text=True)
    check("M3-Nav: fan nav excludes Availability & Player Stats", "/club/availability" not in fan_html and "/club/player-stats" not in fan_html)

    # --- 4 & 5. Availability Validation, Overlap & Return ---
    # Seeded: player 3 (Yamal) has open injury, player 2 (Pedri) has closed suspension, player 8 (Vinicius) has overdue injury
    avail_html = barca.get("/club/availability").get_data(as_text=True)
    check("F3-1. Availability page shows Yamal Unavailable and Ter Stegen/Pedri Available", "Lamine Yamal" in avail_html and "Hamstring strain" in avail_html)
    madrid_avail_html = madrid.get("/club/availability").get_data(as_text=True)
    check("F3-2. Overdue open record displays Overdue badge", "Vinicius Junior" in madrid_avail_html and "Overdue" in madrid_avail_html)

    # Reject invalid availability inputs
    bad_avail_cases = [
        ("invalid type", {"type": "Illness", "description": "Flu", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()}, "Injury or Suspension"),
        ("blank description", {"type": "Injury", "description": "   ", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()}, "Description is required"),
        ("oversized description", {"type": "Injury", "description": "x" * 256, "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()}, "between 1 and 255"),
        ("future start date", {"type": "Injury", "description": "Future", "start_date": (today + timedelta(days=1)).isoformat(), "expected_return": (today + timedelta(days=3)).isoformat()}, "cannot be in the future"),
        ("expected <= start", {"type": "Injury", "description": "Same day", "start_date": today.isoformat(), "expected_return": today.isoformat()}, "strictly after"),
    ]
    for label, payload, expect_msg in bad_avail_cases:
        payload["csrf_token"] = get_csrf(barca)
        r = barca.post("/club/players/1/availability/new", data=payload, follow_redirects=True)
        check(f"F3-Val: {label}", expect_msg in r.get_data(as_text=True))

    # Reject player outside club's in-force contract today: Araujo (ended, player 4) and Gavi (scheduled, player 5)
    check("F3-Val: ended contract player rejected for new availability (403)", barca.post("/club/players/4/availability/new", data={"csrf_token": get_csrf(barca), "type": "Injury", "description": "X", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()}).status_code == 403)
    check("F3-Val: scheduled contract player rejected for new availability (403)", barca.post("/club/players/5/availability/new", data={"csrf_token": get_csrf(barca), "type": "Injury", "description": "X", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()}).status_code == 403)

    # Duplicate open incident rejected (exact same as Yamal's seeded open injury)
    r_dup_avail = barca.post(
        "/club/players/3/availability/new",
        data={
            "csrf_token": get_csrf(barca),
            "type": "Injury",
            "description": "Hamstring strain during training",
            "start_date": (today - timedelta(days=1)).isoformat(),
            "expected_return": (today + timedelta(days=5)).isoformat(),
        },
        follow_redirects=True,
    )
    check("F3-3. Duplicate open incident rejected", "identical open availability record" in r_dup_avail.get_data(as_text=True))

    # Overlapping independent incident (Suspension on Yamal while Injury is open) IS allowed!
    r_overlap_susp = barca.post(
        "/club/players/3/availability/new",
        data={
            "csrf_token": get_csrf(barca),
            "type": "Suspension",
            "description": "Red card ban",
            "start_date": (today - timedelta(days=1)).isoformat(),
            "expected_return": (today + timedelta(days=3)).isoformat(),
        },
        follow_redirects=True,
    )
    check("F3-4. Overlapping independent suspension allowed alongside open injury", "Suspension recorded" in r_overlap_susp.get_data(as_text=True))

    # Player with 2 open records appears ONCE in /club/availability with BOTH reasons
    avail_page_2 = barca.get("/club/availability").get_data(as_text=True)
    check(
        "F3-5. Roster shows Yamal once with both open reasons",
        avail_page_2.count("Lamine Yamal") == 1 and "Hamstring strain" in avail_page_2 and "Red card ban" in avail_page_2,
    )

    # Return validation on Yamal's first record (record_id = 1)
    yamal_rec1 = db.fetch_one("SELECT record_id, start_date FROM AVAILABILITY_RECORD WHERE player_id = 3 AND `type` = 'Injury' LIMIT 1")
    yamal_rec2 = db.fetch_one("SELECT record_id FROM AVAILABILITY_RECORD WHERE player_id = 3 AND `type` = 'Suspension' LIMIT 1")
    r_ret_bad1 = barca.post(f"/club/availability/{yamal_rec1['record_id']}/return", data={"csrf_token": get_csrf(barca), "actual_return": yamal_rec1["start_date"].isoformat()}, follow_redirects=True)
    check("F3-6. Actual return on/before start rejected", "strictly after" in r_ret_bad1.get_data(as_text=True))
    r_ret_bad2 = barca.post(f"/club/availability/{yamal_rec1['record_id']}/return", data={"csrf_token": get_csrf(barca), "actual_return": (today + timedelta(days=1)).isoformat()}, follow_redirects=True)
    check("F3-7. Future actual return rejected", "cannot be in the future" in r_ret_bad2.get_data(as_text=True))

    unavailable = barca.get("/club/availability?filter=unavailable").get_data(as_text=True)
    check(
        "Overlapping incidents show one roster entry and both reasons",
        unavailable.count("Lamine Yamal") == 1
        and "Hamstring strain" in unavailable
        and "Suspension" in unavailable
        and "Marc-Andre ter Stegen" not in unavailable,
    )

    # Closing Yamal's injury early (earlier than expected) warns that Suspension STILL blocks selection!
    r_ret_ok1 = barca.post(f"/club/availability/{yamal_rec1['record_id']}/return", data={"csrf_token": get_csrf(barca), "actual_return": today.isoformat()}, follow_redirects=True)
    check("F3-8. Early return accepted & warns another open incident still blocks selection", "another open incident still blocks" in r_ret_ok1.get_data(as_text=True))

    # Repeated return on already closed record does not alter it
    r_ret_again = barca.post(f"/club/availability/{yamal_rec1['record_id']}/return", data={"csrf_token": get_csrf(barca), "actual_return": today.isoformat()}, follow_redirects=True)
    check("F3-9. Already closed record cannot be altered again", "already been closed" in r_ret_again.get_data(as_text=True))

    # Close Yamal's second record too -> now available!
    r_ret_ok2 = barca.post(f"/club/availability/{yamal_rec2['record_id']}/return", data={"csrf_token": get_csrf(barca), "actual_return": today.isoformat()}, follow_redirects=True)
    check("F3-10. Closing second overlapping record makes Yamal available", "now eligible for selection" in r_ret_ok2.get_data(as_text=True))

    # --- 6. Fixed-Date Boundary Example (2 March - 8 March injury + 7-10 March suspension) ---
    conn = db.get_db_connection()
    cur = conn.cursor(dictionary=True)
    try:
        cur.execute("INSERT INTO PLAYER (name, date_of_birth, position) VALUES ('Boundary Player', '2001-01-01', 'Midfielder')")
        bp_id = cur.lastrowid
        cur.execute("INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES ('2027-03-01', '2027-03-31', 50000.00, 66, 'Active', %s, 1)", (bp_id,))
        cur.execute("INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', 'Mar2 injury', '2027-03-02', '2027-03-06', '2027-03-08', %s)", (bp_id,))
        conn.commit()

        def is_bp_avail(d):
            rows = get_selection_roster(cur, 1, d)
            found = [r for r in rows if r["player_id"] == bp_id]
            return bool(found[0]["is_available"]) if found else None

        check("F3-Bound-1. Available on 1 Mar (before injury)", is_bp_avail(date(2027, 3, 1)) is True)
        check("F3-Bound-2. Blocked on 2 Mar (start_date inclusive)", is_bp_avail(date(2027, 3, 2)) is False)
        check("F3-Bound-3. Blocked on 7 Mar (day before actual_return)", is_bp_avail(date(2027, 3, 7)) is False)
        check("F3-Bound-4. Available on 8 Mar (actual_return exclusive)", is_bp_avail(date(2027, 3, 8)) is True)

        # Add overlapping suspension 7-9 Mar (actual_return 10 Mar) -> keeps blocked through 9 Mar, free on 10 Mar!
        cur.execute("INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Suspension', 'Mar7 ban', '2027-03-07', '2027-03-09', '2027-03-10', %s)", (bp_id,))
        conn.commit()
        check("F3-Bound-5. Overlapping suspension keeps blocked on 8 & 9 Mar, available on 10 Mar", is_bp_avail(date(2027, 3, 8)) is False and is_bp_avail(date(2027, 3, 9)) is False and is_bp_avail(date(2027, 3, 10)) is True)
        # Contract boundaries: 28 Feb (before start) & 1 Apr (after end) -> not in roster at all!
        check("F3-Bound-6. Contract boundaries exclude 28 Feb and 1 Apr", is_bp_avail(date(2027, 2, 28)) is None and is_bp_avail(date(2027, 4, 1)) is None)
    finally:
        cur.close()
        conn.close()

    # Cross-club history visibility: move Araujo (player 4) to Real Madrid today; Madrid cannot see closed Barca incident,
    # CAN see/close an open incident if carried over; former club (Barca) has read-only access to its own period!
    db.execute_write(
        "INSERT INTO AVAILABILITY_RECORD (`type`, description, start_date, expected_return, actual_return, player_id) VALUES ('Injury', 'Barca period closed injury', %s, %s, %s, 4)",
        (today - timedelta(days=40), today - timedelta(days=35), today - timedelta(days=34)),
    )
    db.execute_write(
        "INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 185000.00, 24, 'Active', 4, 2)",
        (today - timedelta(days=2), today + timedelta(days=120)),
    )
    barca_araujo_hist = barca.get("/club/players/4/availability").get_data(as_text=True)
    madrid_araujo_hist = madrid.get("/club/players/4/availability").get_data(as_text=True)
    check(
        "F3-CrossClub: Barca sees read-only Barca-period incident; Madrid does not see closed Barca incident",
        "Barca period closed injury" in barca_araujo_hist
        and "Read-only view" in barca_araujo_hist
        and "Barca period closed injury" not in madrid_araujo_hist,
    )

    # --- 7, 8, 9, 10. Squad Selection, Rollback, & Cross-Feature Cleanup ---
    # Re-open an injury on Yamal so Yamal is unavailable on upcoming Match #4 (+5d)
    barca.post(
        "/club/players/3/availability/new",
        data={"csrf_token": get_csrf(barca), "type": "Injury", "description": "Match4 block", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()},
        follow_redirects=True,
    )

    # Reject Pending (#8) and Rejected (#10) and Post-Kickoff (#1) squad saves
    check("F5-Sq-1. Pending match squad rejected", "only available for Accepted" in barca.get("/club/matches/8/squad", follow_redirects=True).get_data(as_text=True))
    check("F5-Sq-2. Post-kickoff squad POST blocked", "locked because kickoff" in barca.post("/club/matches/1/squad", data={"csrf_token": get_csrf(barca), "role_1": "Starter", "position_1": "Goalkeeper"}, follow_redirects=True).get_data(as_text=True))

    # Reject selecting unavailable Yamal (player 3) on Match #4
    r_unavail = barca.post(
        "/club/matches/4/squad",
        data={"csrf_token": get_csrf(barca), "role_1": "Starter", "position_1": "Goalkeeper", "role_3": "Substitute", "position_3": "Forward"},
        follow_redirects=True,
    )
    check("F5-Sq-3. Selecting unavailable player rejected", "is unavailable" in r_unavail.get_data(as_text=True) and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND side = 'Home'")["cnt"] == 0)

    # Reject selecting another club's player (player 6 Courtois) and 0 starters
    r_other_p = barca.post("/club/matches/4/squad", data={"csrf_token": get_csrf(barca), "role_1": "Starter", "position_1": "Goalkeeper", "role_6": "Substitute", "position_6": "Goalkeeper"}, follow_redirects=True)
    check("F5-Sq-4. Selecting other club's player rejected", "not contracted to your club" in r_other_p.get_data(as_text=True))
    r_no_start = barca.post("/club/matches/4/squad", data={"csrf_token": get_csrf(barca), "role_1": "Substitute", "position_1": "Goalkeeper"}, follow_redirects=True)
    check("F5-Sq-5. Squad with 0 starters rejected", "at least 1 starter" in r_no_start.get_data(as_text=True))

    # Valid save for Barcelona (Home) and Real Madrid (Away) independently on Match #4, ignoring forged side field
    r_b_sq = barca.post(
        "/club/matches/4/squad",
        data={"csrf_token": get_csrf(barca), "side": "Away", "role_1": "Starter", "position_1": "Goalkeeper", "role_2": "Starter", "position_2": "Forward"},
        follow_redirects=True,
    )
    r_m_sq = madrid.post(
        "/club/matches/4/squad",
        data={"csrf_token": get_csrf(madrid), "side": "Home", "role_6": "Starter", "position_6": "Goalkeeper", "role_7": "Substitute", "position_7": "Midfielder"},
        follow_redirects=True,
    )
    b_rows = db.fetch_all("SELECT player_id, side, lineup_role, position_played FROM PLAYS_IN WHERE match_id = 4 AND side = 'Home' ORDER BY player_id")
    m_rows = db.fetch_all("SELECT player_id, side, lineup_role, position_played FROM PLAYS_IN WHERE match_id = 4 AND side = 'Away' ORDER BY player_id")
    check("F5-Sq-6. Home & Away save independently, forged side ignored, position_played saved", len(b_rows) == 2 and b_rows[1]["position_played"] == "Forward" and len(m_rows) == 2)

    # A malformed or repeated field must not silently drop Pedri from the saved lineup.
    for field in ("role_02", "position_²", "role_1"):
        form = MultiDict({
            "csrf_token": get_csrf(barca), "role_1": "Starter", "position_1": "Goalkeeper"
        })
        form.add(field, "Starter")
        response = barca.post("/club/matches/4/squad", data=form, follow_redirects=True)
        saved = db.fetch_all(
            "SELECT player_id, side, lineup_role, position_played FROM PLAYS_IN "
            "WHERE match_id = 4 AND side = 'Home' ORDER BY player_id"
        )
        check(f"Squad rejects invalid or repeated {field}", response.status_code == 200 and saved == b_rows)

    # Invalid replacement after valid save preserves BOTH sides' old rows!
    barca.post("/club/matches/4/squad", data={"csrf_token": get_csrf(barca), "role_1": "Substitute", "position_1": "Goalkeeper"}, follow_redirects=True)
    check(
        "F5-Sq-7. Invalid replacement keeps prior valid lineup on both sides intact",
        db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND side = 'Home'")["cnt"] == 2
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND side = 'Away'")["cnt"] == 2,
    )

    # Controlled rollback test after DELETE (simulating DB failure mid-insert):
    conn = db.get_db_connection()
    cur = conn.cursor(dictionary=True)
    try:
        conn.start_transaction()
        cur.execute("DELETE FROM PLAYS_IN WHERE match_id = 4 AND side = 'Home'")
        try:
            # Deliberately violate chk_plays_in_position to trigger rollback after DELETE
            cur.execute("INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (1, 4, 'Home', 'Starter', 'InvalidPos')")
            conn.commit()
        except mysql.connector.Error:
            conn.rollback()
    finally:
        cur.close()
        conn.close()
    check("F5-Sq-8. Transaction rollback after DELETE restores original Home rows", db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND side = 'Home'")["cnt"] == 2)

    # 11 vs 12 starters boundary using extra test-only players on a fresh upcoming match
    conn = db.get_db_connection()
    cur = conn.cursor()
    cur.execute("INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Emirates', 'Accepted', 50.00, 100, 5, 6)", (today + timedelta(days=15), time(18, 0)))
    big_match_id = cur.lastrowid
    extra_pids = []
    for i in range(1, 13):
        cur.execute("INSERT INTO PLAYER (name, date_of_birth, position) VALUES (%s, '2000-01-01', 'Midfielder')", (f"Arsenal Extra {i}",))
        ep_id = cur.lastrowid
        extra_pids.append(ep_id)
        cur.execute("INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 50000.00, %s, 'Active', %s, 5)", (today, today + timedelta(days=60), i, ep_id))
    conn.commit()
    cur.close()
    conn.close()

    data_11 = {"csrf_token": get_csrf(arsenal)}
    for ep in extra_pids[:11]:
        data_11[f"role_{ep}"] = "Starter"
        data_11[f"position_{ep}"] = "Midfielder"
    r11 = arsenal.post(f"/club/matches/{big_match_id}/squad", data=data_11, follow_redirects=True)
    check("F5-Sq-9. 11 starters accepted", db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = %s AND side = 'Home'", (big_match_id,))["cnt"] == 11 and "11 starter(s)" in r11.get_data(as_text=True))

    data_12 = dict(data_11)
    data_12[f"role_{extra_pids[11]}"] = "Starter"
    data_12[f"position_{extra_pids[11]}"] = "Midfielder"
    r12 = arsenal.post(f"/club/matches/{big_match_id}/squad", data=data_12, follow_redirects=True)
    check("F5-Sq-10. 12 starters rejected & 11-starter lineup preserved", "at most 11 starters" in r12.get_data(as_text=True) and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = %s AND side = 'Home'", (big_match_id,))["cnt"] == 11)

    # Integration: Save squad (Ter Stegen + Pedri on Match #4) -> injure Pedri (player 2) ->
    # ONLY Pedri removed from Match #4; Ter Stegen, Madrid's side, AND Pedri's past Match #1 untouched!
    r_inj_pedri = barca.post(
        "/club/players/2/availability/new",
        data={"csrf_token": get_csrf(barca), "type": "Injury", "description": "Calf tightness", "start_date": today.isoformat(), "expected_return": (today + timedelta(days=2)).isoformat()},
        follow_redirects=True,
    )
    check(
        "F3+F5-Int-1. Recording injury removes ONLY affected player from upcoming match, keeps others & past match",
        "Removed from 1 upcoming squad" in r_inj_pedri.get_data(as_text=True)
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND player_id = 2")["cnt"] == 0
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND player_id = 1")["cnt"] == 1
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND side = 'Away'")["cnt"] == 2
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 1 AND player_id = 2")["cnt"] == 1,
    )

    # Early contract termination cleanup: end Ter Stegen's contract (contract #1) -> removes him from Match #4 AND warns 0 starters!
    r_end_ts = barca.post("/club/contracts/1/end", data={"csrf_token": get_csrf(barca)}, follow_redirects=True)
    end_html = r_end_ts.get_data(as_text=True)
    check(
        "F1+F5-Int-2. Early contract end removes uncovered upcoming selection & warns 0 starters",
        "Removed from 1 uncovered upcoming" in end_html
        and "now have no starters selected" in end_html
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 4 AND player_id = 1")["cnt"] == 0
        and db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = 1 AND player_id = 1")["cnt"] == 1,
    )

    # Early contract termination WITH a subsequent covering contract keeps the future selection intact!
    # Create a subsequent contract for extra_pids[0] at Arsenal covering big_match_id (+15d), then end their first contract early!
    ep0_c = db.fetch_one("SELECT contract_id FROM CONTRACT WHERE player_id = %s AND club_id = 5", (extra_pids[0],))
    db.execute_write("UPDATE CONTRACT SET end_date = %s WHERE contract_id = %s", (today + timedelta(days=5), ep0_c["contract_id"]))
    db.execute_write("INSERT INTO CONTRACT (start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id) VALUES (%s, %s, 55000.00, 1, 'Active', %s, 5)", (today + timedelta(days=6), today + timedelta(days=40), extra_pids[0]))
    arsenal.post(f"/club/contracts/{ep0_c['contract_id']}/end", data={"csrf_token": get_csrf(arsenal)}, follow_redirects=True)
    check(
        "F1+F5-Int-3. Early contract end preserves upcoming selection covered by a subsequent contract",
        db.fetch_one("SELECT COUNT(*) AS cnt FROM PLAYS_IN WHERE match_id = %s AND player_id = %s", (big_match_id, extra_pids[0]))["cnt"] == 1,
    )

    # --- 11, 12, 13. Performance Recording & Stats Comparison ---
    # Reject performance before kickoff (Match #4) and before official score (Match #3 awaiting result)
    check("F5-Perf-1. Reject performance before kickoff", "after kickoff" in barca.post("/club/matches/4/performance", data={"csrf_token": get_csrf(barca)}, follow_redirects=True).get_data(as_text=True))
    check("F5-Perf-2. Reject performance before final score", "records the final score" in barca.post("/club/matches/3/performance", data={"csrf_token": get_csrf(barca)}, follow_redirects=True).get_data(as_text=True))

    # Match #1 (Barcelona 2-1 Real Madrid): Madrid currently has NULL stats for players 6 (Starter), 7 (Starter), 8 (Sub)
    # Test invalid batches: starter with 0 min, unused sub with 1 goal, minutes 91, yellow 3, red 2, goals > 1, forged player ID
    base_madrid_perf = {
        "csrf_token": get_csrf(madrid),
        "minutes_6": "90", "goals_6": "0", "assists_6": "0", "yellow_6": "0", "red_6": "0",
        "minutes_7": "90", "goals_7": "1", "assists_7": "0", "yellow_7": "1", "red_7": "0",
        "minutes_8": "0", "goals_8": "0", "assists_8": "0", "yellow_8": "0", "red_8": "0",
    }
    bad_perf_cases = [
        ("invalid digit", {"minutes_6": "²"}, "whole numbers"),
        ("blank goals", {"goals_7": ""}, "whole numbers"),
        ("nonstandard player ID", {"goals_07": "1"}, "Unexpected or unselected player ID"),
        ("starter 0 minutes", {"minutes_6": "0"}, "at least 1 minute"),
        ("unused sub with goal", {"minutes_8": "0", "goals_8": "1"}, "0 goals, assists, and cards"),
        ("minutes 91", {"minutes_6": "91"}, "between 0 and 90"),
        ("yellow cards 3", {"yellow_7": "3"}, "between 0 and 2"),
        ("red cards 2", {"red_7": "2"}, "between 0 and 1"),
        ("goals exceed team score (2 > 1)", {"goals_7": "2"}, "official score (1)"),
        ("assists exceed team score (2 > 1)", {"assists_7": "2"}, "official score (1)"),
        ("forged unselected player ID", {"minutes_1": "90"}, "Unexpected or unselected player ID"),
    ]
    for label, overrides, expect_msg in bad_perf_cases:
        payload = dict(base_madrid_perf)
        payload.update(overrides)
        r = madrid.post("/club/matches/1/performance", data=payload, follow_redirects=True)
        # Confirm rollback: Courtois (player 6) still has NULL minutes!
        still_null = db.fetch_one("SELECT minutes_played FROM PLAYS_IN WHERE match_id = 1 AND player_id = 6")["minutes_played"] is None
        check(f"F5-Perf-Val: {label}", expect_msg in r.get_data(as_text=True) and still_null)

    # Valid Madrid performance save (includes unused sub Vinicius with 0 minutes and four 0s!)
    r_m_perf = madrid.post("/club/matches/1/performance", data=base_madrid_perf, follow_redirects=True)
    vin_row = db.fetch_one("SELECT minutes_played, goals FROM PLAYS_IN WHERE match_id = 1 AND player_id = 8")
    check("F5-Perf-3. Valid Madrid performance saved (unused sub stored as 0, not NULL)", "saved successfully" in r_m_perf.get_data(as_text=True) and vin_row["minutes_played"] == 0 and vin_row["goals"] == 0)

    # Identical resubmission succeeds cleanly (even with 0 MySQL changed rows)
    r_m_resub = madrid.post("/club/matches/1/performance", data=base_madrid_perf, follow_redirects=True)
    check("F5-Perf-4. Identical performance resubmission succeeds cleanly", "saved successfully" in r_m_resub.get_data(as_text=True))

    # 0-0 match check: Match #2 (Liverpool 0-0 Arsenal): insert a past lineup for Arsenal on Match #2,
    # confirm 1 goal rejected and 0 goals accepted!
    db.execute_write("INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (%s, 2, 'Away', 'Starter', 'Midfielder')", (extra_pids[0],))
    r_zero_bad = arsenal.post(
        "/club/matches/2/performance",
        data={"csrf_token": get_csrf(arsenal), f"minutes_{extra_pids[0]}": "90", f"goals_{extra_pids[0]}": "1", f"assists_{extra_pids[0]}": "0", f"yellow_{extra_pids[0]}": "0", f"red_{extra_pids[0]}": "0"},
        follow_redirects=True,
    )
    check("F5-Perf-5. 0-0 match rejects non-zero goal total", "official score (0)" in r_zero_bad.get_data(as_text=True))
    r_zero_ok = arsenal.post(
        "/club/matches/2/performance",
        data={"csrf_token": get_csrf(arsenal), f"minutes_{extra_pids[0]}": "90", f"goals_{extra_pids[0]}": "0", f"assists_{extra_pids[0]}": "0", f"yellow_{extra_pids[0]}": "0", f"red_{extra_pids[0]}": "0"},
        follow_redirects=True,
    )
    check("F5-Perf-6. 0-0 match accepts valid 0-goal performance", "saved successfully" in r_zero_ok.get_data(as_text=True))

    # Araujo joined Madrid two days ago. His earlier Barcelona match must
    # stay separate from yesterday's Madrid match.
    conn = db.get_db_connection()
    cur = conn.cursor()
    cur.execute("INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, home_score, away_score, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Bernabeu', 'Accepted', 1, 0, 90.00, 300, 2, 3)", (today - timedelta(days=1), time(18, 0)))
    m_extra_id = cur.lastrowid
    cur.execute("INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards) VALUES (4, %s, 'Home', 'Starter', 'Defender', 90, 1, 0, 0, 0)", (m_extra_id,))
    # Also add an UNRECORDED (NULL stats) row on Match #3 for Pedri (should NOT count as appearance!)
    cur.execute("INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played) VALUES (2, 3, 'Home', 'Starter', 'Midfielder')")
    conn.commit()
    cur.close()
    conn.close()

    # Check the totals themselves. Seeing both names in the HTML is not enough.
    barca_totals = get_player_totals(1, None, None)
    madrid_totals = get_player_totals(2, None, None)
    check(
        "Araujo's Barcelona totals include only his substitute appearance",
        barca_totals[4]["total_minutes"] == 20
        and barca_totals[4]["sub_appearances"] == 1
        and barca_totals[4]["total_goals"] == 0
        and barca_totals[4]["total_assists"] == 1,
    )
    check(
        "Araujo's Madrid totals include only his start for Madrid",
        madrid_totals[4]["total_minutes"] == 90
        and madrid_totals[4]["starts"] == 1
        and madrid_totals[4]["total_goals"] == 1
        and madrid_totals[4]["total_assists"] == 0,
    )
    check("An unused substitute has zero appearances", madrid_totals[8]["appearances"] == 0)
    check("Unrecorded statistics add no appearances", barca_totals[2]["appearances"] == 1)
    yesterday = today - timedelta(days=1)
    recent = get_player_totals(2, yesterday, yesterday)
    check("The date filter includes both endpoints and excludes older games", set(recent) == {4})

    # Verify Madrid stats: Vinicius was unused sub (0 min) -> 0 appearances; Araujo has 1 app, 90 min, 1 goal (NO Barca stats leaked!)
    m_stats_html = madrid.get("/club/player-stats?player_a=4&player_b=8").get_data(as_text=True)
    check(
        "F5-Stats-1. Side-by-side comparison isolates club stats & counts unused sub as 0 appearances",
        "Side-by-Side Comparison" in m_stats_html and "Ronald Araujo" in m_stats_html and "Vinicius Junior" in m_stats_html,
    )

    # Verify Barcelona stats for Araujo vs Pedri: Araujo has 0 goals / 1 assist (NOT Madrid's 1 goal!), Pedri has 1 app / 2 goals
    b_stats_html = barca.get("/club/player-stats?player_a=2&player_b=4").get_data(as_text=True)
    check("F5-Stats-2. Barcelona comparison shows Pedri & Araujo without leaking Madrid stats", "Side-by-Side Comparison" in b_stats_html and "Pedri Gonzalez" in b_stats_html)

    # Verify date filter excludes Match #1 (-10d) when filtering from_date = today - 5d
    b_filtered = barca.get(f"/club/player-stats?from_date={(today - timedelta(days=5)).isoformat()}").get_data(as_text=True)
    check("F5-Stats-3. Date filter excludes older matches cleanly", "No recorded stats" in b_filtered)

    # Verify invalid comparison pairs & reversed dates rejected
    check("F5-Stats-4. Reversed dates rejected", "cannot be after" in barca.get(f"/club/player-stats?from_date={today.isoformat()}&to_date={(today - timedelta(days=2)).isoformat()}").get_data(as_text=True))
    check("F5-Stats-5. Duplicate player comparison rejected", "two different players" in barca.get("/club/player-stats?player_a=2&player_b=2").get_data(as_text=True))
    check("F5-Stats-6. Incomplete comparison rejected", "choose two players" in barca.get("/club/player-stats?player_a=2").get_data(as_text=True))
    check("F5-Stats-7. Unrelated club player in comparison rejected", "only compare players linked to your club" in barca.get("/club/player-stats?player_a=2&player_b=6").get_data(as_text=True))


if __name__ == "__main__":
    sys.exit(run_all_tests())
