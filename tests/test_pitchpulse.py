"""Automated tests for PitchPulse (Milestone 1 + Milestone 2) on isolated pitchpulse_test DB.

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
from werkzeug.security import generate_password_hash

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

import config
import db
from app import app
from seed import TABLES_IN_DELETE_ORDER, seed_database, seed_milestone2_only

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
    """Drop all 10 tables strictly inside pitchpulse_test after verifying SELECT DATABASE()."""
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
    """Create a fresh 10-table pitchpulse_test database and seed it."""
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

    # Apply full 10-table schema.sql to upgrade 5 -> 10 tables
    apply_schema_to_test_db()
    tables_after_upgrade = {list(r.values())[0].upper() for r in db.fetch_all("SHOW TABLES")}
    check("UPG-1. 5-table DB upgraded cleanly to 10 tables", len(tables_after_upgrade) == 10, f"tables={tables_after_upgrade}")

    # Reapplying schema.sql is harmless and preserves rows
    apply_schema_to_test_db()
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

    # ============================================================
    # FRESH 10-TABLE INSTALLATION FOR FULL MILESTONE 1 + 2 SUITE
    # ============================================================
    setup_fresh_test_database()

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

    # All GET pages render HTTP 200 (Milestone 1 + Milestone 2)
    for path in (
        "/club/dashboard", "/club/matches/create", "/club/requests", "/club/matches", "/club/ticket-sales",
        "/club/players", "/club/players/register", "/club/contracts", "/club/contracts?filter=expiring",
        "/club/contracts/1/payments", "/club/contracts/1/renew", "/club/players/4/contracts/new",
        "/club/training", "/club/training/new", "/club/training/1/attendance", "/club/training/report",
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
    # F. DIRECT DATABASE CONSTRAINT CHECKS (ALL 10 TABLES)
    # ============================================================
    constraint_cases = [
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
        ("DB M2 Composite PK: duplicate SALARY_PAYMENT (contract_id, salary_month)", "INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on) VALUES (1, %s, 180000.00, %s)", (cur_month_first, today), 1062),
        ("DB M2 CHECK: TRAINING_SESSION end_time <= start_time", "INSERT INTO TRAINING_SESSION (session_date, start_time, end_time, location, focus, club_id) VALUES (%s, '12:00:00', '11:00:00', 'P1', 'Test', 1)", (today + timedelta(days=20),), 3819),
        ("DB M2 Composite PK: duplicate ATTENDS (player_id, session_id)", "INSERT INTO ATTENDS (player_id, session_id, attendance_status) VALUES (1, 1, 'Present')", (), 1062),
        ("DB M2 FK RESTRICT: delete TRAINING_SESSION referenced by ATTENDS", "DELETE FROM TRAINING_SESSION WHERE session_id = 1", (), 1451),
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


if __name__ == "__main__":
    sys.exit(run_all_tests())
