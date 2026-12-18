"""Automated tests for PitchPulse running strictly against the separate pitchpulse_test database.

NEVER modifies or resets the main `pitchpulse` database.

Run with:
    python tests/test_pitchpulse.py
"""

from datetime import date, time, timedelta
import os
import sys
import threading

import mysql.connector

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

import config
import db
from app import app
from seed import seed_database


def setup_test_database():
    """Create the isolated pitchpulse_test database and its 5 tables from database/schema.sql."""
    test_db = config.TEST_DB_NAME
    assert test_db and test_db != config.DB_NAME, (
        "TEST_DB_NAME must be set and different from DB_NAME so tests never touch main data."
    )

    schema_path = os.path.join(PROJECT_ROOT, "database", "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as schema_file:
        schema_sql = schema_file.read()

    # Point the schema statements at pitchpulse_test instead of pitchpulse
    test_schema_sql = schema_sql.replace(
        f"CREATE DATABASE IF NOT EXISTS {config.DB_NAME}",
        f"CREATE DATABASE IF NOT EXISTS {test_db}",
    ).replace(f"USE {config.DB_NAME};", f"USE {test_db};")

    # Strip SQL comment lines before splitting statements on ';'
    non_comment_lines = [
        line for line in test_schema_sql.splitlines() if not line.strip().startswith("--")
    ]
    cleaned_schema = "\n".join(non_comment_lines)

    # Connect without specifying a database first so we can create pitchpulse_test
    connection = mysql.connector.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        user=config.DB_USER,
        password=config.DB_PASSWORD,
        autocommit=True,
    )
    cursor = connection.cursor()
    try:
        # Execute each statement in schema.sql against pitchpulse_test
        for statement in cleaned_schema.split(";"):
            cleaned = statement.strip()
            if cleaned:
                cursor.execute(cleaned)
    finally:
        cursor.close()
        connection.close()

    # Switch PitchPulse's db helpers to use pitchpulse_test for this test process
    db.set_database_name(test_db)
    seed_database(database_name=test_db, reset=True)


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


def run_all_tests():
    app.config["TESTING"] = True
    setup_test_database()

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

    # Safety check: seed_database without reset=True must NOT delete existing data
    reseed_blocked = seed_database(database_name=config.TEST_DB_NAME, reset=False)
    check("00. seed_database(reset=False) refuses to overwrite existing data", reseed_blocked is False)

    # ============================================================
    # A. AUTHENTICATION (Scenarios 1 - 8)
    # ============================================================
    club_client = app.test_client()
    r = login_as(club_client, "club", "barcelona@example.com")
    check("01. Successful club login", r.status_code == 302 and "/club/dashboard" in r.location)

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
    r_after = temp_client.get("/fan/dashboard", follow_redirects=False)
    check("05. Logout clears session", r.status_code == 302 and "/login" in r.location and r_after.status_code == 302)

    # Verify all main GET pages render HTTP 200
    for path in ("/club/dashboard", "/club/matches/create", "/club/requests", "/club/matches", "/club/ticket-sales"):
        check(f"GET {path} renders 200 for club", club_client.get(path).status_code == 200)
    for path in ("/fan/dashboard", "/fan/clubs", "/fan/following", "/fan/matches", "/fan/matches/4/book", "/fan/bookings"):
        check(f"GET {path} renders 200 for fan", fan_client.get(path).status_code == 200)

    # ============================================================
    # B. MATCH MANAGEMENT & NUMERIC VALIDATION (Scenarios 9 - 21)
    # ============================================================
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
    check("09. Create valid match request", r.status_code == 200 and "Match request sent successfully" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "1",
            "match_date": future_date,
            "kickoff_time": "21:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "50.00",
            "capacity": "100",
        },
        follow_redirects=True,
    )
    check("10. Reject match against same club", "cannot create a match against itself" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": (today - timedelta(days=2)).isoformat(),
            "kickoff_time": "18:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "50.00",
            "capacity": "100",
        },
        follow_redirects=True,
    )
    check("11. Reject match in the past", "must be in the future" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": future_date,
            "kickoff_time": "21:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "-10.00",
            "capacity": "100",
        },
        follow_redirects=True,
    )
    check("12. Reject negative ticket price", "cannot be negative" in r.get_data(as_text=True))

    # MySQL DECIMAL(10, 2) max & precision validation + INT UNSIGNED capacity max validation
    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": future_date,
            "kickoff_time": "21:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "100000000.00",
            "capacity": "100",
        },
        follow_redirects=True,
    )
    check("12b. Reject ticket price exceeding DECIMAL(10,2) max", "cannot exceed 99999999.99" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": future_date,
            "kickoff_time": "21:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "50.125",
            "capacity": "100",
        },
        follow_redirects=True,
    )
    check("12c. Reject ticket price with >2 decimal places", "at most 2 decimal places" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": future_date,
            "kickoff_time": "21:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "50.00",
            "capacity": "0",
        },
        follow_redirects=True,
    )
    check("13. Reject zero capacity", "between 1 and 4294967295" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/create",
        data={
            "csrf_token": get_csrf(club_client),
            "away_club_id": "5",
            "match_date": future_date,
            "kickoff_time": "21:00",
            "venue": "Spotify Camp Nou",
            "ticket_price": "50.00",
            "capacity": "4294967296",
        },
        follow_redirects=True,
    )
    check("13b. Reject capacity exceeding INT UNSIGNED max", "between 1 and 4294967295" in r.get_data(as_text=True))

    rm_client = app.test_client()
    login_as(rm_client, "club", "realmadrid@example.com")
    r = rm_client.post("/club/requests/8/accept", data={"csrf_token": get_csrf(rm_client)})
    check("16. Unauthorized club accepting request returns 403", r.status_code == 403)

    r = club_client.post("/club/requests/8/accept", data={"csrf_token": get_csrf(club_client)}, follow_redirects=True)
    m8 = db.fetch_one("SELECT request_status FROM `MATCH` WHERE match_id = 8")
    check("14. Accept pending match request", m8["request_status"] == "Accepted" and "accepted" in r.get_data(as_text=True).lower())

    r = club_client.post("/club/requests/8/reject", data={"csrf_token": get_csrf(club_client)}, follow_redirects=True)
    check("17. Reject responding to already processed request", "already been processed" in r.get_data(as_text=True))

    arsenal_client = app.test_client()
    login_as(arsenal_client, "club", "arsenal@example.com")
    r = arsenal_client.post("/club/requests/9/reject", data={"csrf_token": get_csrf(arsenal_client)}, follow_redirects=True)
    m9 = db.fetch_one("SELECT request_status FROM `MATCH` WHERE match_id = 9")
    check("15. Reject pending match request", m9["request_status"] == "Rejected")

    r = club_client.post(
        "/club/matches/3/result",
        data={"csrf_token": get_csrf(club_client), "home_score": "-1", "away_score": "2"},
        follow_redirects=True,
    )
    check("20. Reject negative score", "between 0 and 255" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/4/result",
        data={"csrf_token": get_csrf(club_client), "home_score": "1", "away_score": "0"},
        follow_redirects=True,
    )
    check("21. Reject recording result before kickoff", "before the scheduled kickoff" in r.get_data(as_text=True))

    r = club_client.post(
        "/club/matches/3/result",
        data={"csrf_token": get_csrf(club_client), "home_score": "3", "away_score": "1"},
        follow_redirects=True,
    )
    m3 = db.fetch_one("SELECT home_score, away_score FROM `MATCH` WHERE match_id = 3")
    check("18. Record valid match result", (m3["home_score"], m3["away_score"]) == (3, 1))

    conn = db.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, ticket_price, capacity, home_club_id, away_club_id)
        VALUES (%s, %s, 'Camp Nou', 'Accepted', 50.00, 100, 1, 6)
        """,
        (today - timedelta(days=1), time(15, 0)),
    )
    zero_match_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()

    club_client.post(
        f"/club/matches/{zero_match_id}/result",
        data={"csrf_token": get_csrf(club_client), "home_score": "0", "away_score": "0"},
        follow_redirects=True,
    )
    mz = db.fetch_one("SELECT home_score, away_score FROM `MATCH` WHERE match_id = %s", (zero_match_id,))
    check("19. Record valid 0-0 result (not treated as NULL)", mz["home_score"] == 0 and mz["away_score"] == 0)

    # ============================================================
    # C. CLUB FOLLOWING & FAN FEED (Scenarios 22 - 29)
    # ============================================================
    r = fan_client.get("/fan/clubs?search=London")
    body = r.get_data(as_text=True)
    check("22. Search clubs by name or city", r.status_code == 200 and "Arsenal" in body and "Barcelona" not in body)

    r = fan_client.post("/fan/clubs/5/follow", data={"csrf_token": get_csrf(fan_client)}, follow_redirects=True)
    check("23. Follow a club", "now following Arsenal" in r.get_data(as_text=True))

    r = fan_client.post("/fan/clubs/5/follow", data={"csrf_token": get_csrf(fan_client)}, follow_redirects=True)
    check("24. Duplicate follow handled gracefully", "already following" in r.get_data(as_text=True))

    r = fan_client.get("/fan/following")
    check("26. View followed clubs", r.status_code == 200 and "Arsenal" in r.get_data(as_text=True))

    r = fan_client.post("/fan/clubs/5/unfollow", data={"csrf_token": get_csrf(fan_client), "next": "following"}, follow_redirects=True)
    check("25. Unfollow a club", "unfollowed" in r.get_data(as_text=True).lower())

    r = fan_client.get("/fan/dashboard")
    feed_html = r.get_data(as_text=True)
    check("27. View personalized fixtures & results", r.status_code == 200 and "Barcelona" in feed_html and "2 - 1" in feed_html)
    check("28. Following both clubs produces no duplicate feed entries", feed_html.count("/fan/matches/4/book") == 1)

    fan3_client = app.test_client()
    login_as(fan3_client, "fan", "fan3@example.com")
    r = fan3_client.get("/fan/dashboard")
    check("29. Dashboard with no followed clubs shows empty state", "not following any clubs yet" in r.get_data(as_text=True))

    # ============================================================
    # D. TICKET BOOKING (Scenarios 30 - 45)
    # ============================================================
    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "0"}, follow_redirects=True)
    check("31. Reject booking 0 tickets", "between 1 and 4294967295" in r.get_data(as_text=True))

    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "-3"}, follow_redirects=True)
    check("32. Reject booking negative quantity", "between 1 and 4294967295" in r.get_data(as_text=True))

    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "4294967296"}, follow_redirects=True)
    check("32b. Reject booking quantity exceeding INT UNSIGNED max", "between 1 and 4294967295" in r.get_data(as_text=True))

    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "5"}, follow_redirects=True)
    check("33. Reject booking more than remaining capacity", "Only 3 ticket(s) remaining" in r.get_data(as_text=True))

    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "1"}, follow_redirects=True)
    check("30. Successfully book tickets", "Booking confirmed" in r.get_data(as_text=True) and "$95.00" in r.get_data(as_text=True))

    r = fan_client.post("/fan/matches/7/book", data={"csrf_token": get_csrf(fan_client), "quantity": "2"}, follow_redirects=True)
    check("34. Book exact remaining capacity", "Booking confirmed" in r.get_data(as_text=True) and "$190.00" in r.get_data(as_text=True))

    r = fan_client.post("/fan/matches/5/book", data={"csrf_token": get_csrf(fan_client), "quantity": "1"}, follow_redirects=True)
    check("35. Reject booking a sold-out match", "sold out" in r.get_data(as_text=True).lower())

    r = fan_client.post("/fan/matches/1/book", data={"csrf_token": get_csrf(fan_client), "quantity": "1"}, follow_redirects=True)
    check("36. Reject booking a past match", "kickoff has already passed" in r.get_data(as_text=True).lower())

    r = fan_client.post("/fan/matches/10/book", data={"csrf_token": get_csrf(fan_client), "quantity": "1"}, follow_redirects=True)
    check("37. Reject booking a pending or rejected match", "only be booked for accepted matches" in r.get_data(as_text=True).lower())

    latest_b = db.fetch_one("SELECT booking_id FROM TICKET_BOOKING WHERE fan_id = 1 AND match_id = 7 AND status = 'Booked' ORDER BY booking_id DESC LIMIT 1")
    b_id = latest_b["booking_id"]

    r = fan3_client.post(f"/fan/bookings/{b_id}/cancel", data={"csrf_token": get_csrf(fan3_client)})
    check("40. Reject cancelling another fan's booking (403)", r.status_code == 403)

    fan_client.post(f"/fan/bookings/{b_id}/cancel", data={"csrf_token": get_csrf(fan_client)}, follow_redirects=True)
    b_after = db.fetch_one("SELECT status, cancelled_at FROM TICKET_BOOKING WHERE booking_id = %s", (b_id,))
    check("38. Cancel active booking preserves row & sets cancelled_at", b_after["status"] == "Cancelled" and b_after["cancelled_at"] is not None)

    r = fan_client.post(f"/fan/bookings/{b_id}/cancel", data={"csrf_token": get_csrf(fan_client)}, follow_redirects=True)
    check("39. Reject cancelling already cancelled booking", "already been cancelled" in r.get_data(as_text=True))

    rem = db.fetch_one(
        "SELECT m.capacity - COALESCE(SUM(tb.quantity), 0) AS rem FROM `MATCH` m LEFT JOIN TICKET_BOOKING tb ON m.match_id = tb.match_id AND tb.status = 'Booked' WHERE m.match_id = 7 GROUP BY m.capacity"
    )["rem"]
    check("41. Availability restored automatically after cancellation", int(rem) == 2, f"rem={rem}")

    sales_html = club_client.get("/club/ticket-sales").get_data(as_text=True)
    check("42-44. Ticket sales & revenue exclude cancelled bookings ($600.00)", "$600.00" in sales_html and "$840.00" not in sales_html)

    ars_html = arsenal_client.get("/club/ticket-sales").get_data(as_text=True)
    check("Matches with zero bookings appear in club ticket sales ($0.00)", "Bayern Munich" in ars_html and "$0.00" in ars_html)

    # ============================================================
    # E. CONCURRENT BOOKING TEST (Scenario 45: SELECT ... FOR UPDATE)
    # ============================================================
    conn = db.get_db_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO `MATCH` (match_date, kickoff_time, venue, request_status, ticket_price, capacity, home_club_id, away_club_id)
        VALUES (%s, %s, 'Concurrency Arena', 'Accepted', 100.00, 5, 1, 2)
        """,
        (today + timedelta(days=40), time(20, 0)),
    )
    conc_match_id = cur.lastrowid
    conn.commit()
    cur.close()
    conn.close()

    barrier = threading.Barrier(10)
    thread_results = []
    lock = threading.Lock()

    def booking_worker():
        c = app.test_client()
        login_as(c, "fan", "fan3@example.com")
        tok = get_csrf(c)
        barrier.wait()
        resp = c.post(
            f"/fan/matches/{conc_match_id}/book",
            data={"csrf_token": tok, "quantity": "1"},
            follow_redirects=True,
        )
        ok = "Booking confirmed" in resp.get_data(as_text=True)
        with lock:
            thread_results.append(ok)

    threads = [threading.Thread(target=booking_worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    sold_total = int(
        db.fetch_one(
            "SELECT COALESCE(SUM(quantity), 0) AS sold FROM TICKET_BOOKING WHERE match_id = %s AND status = 'Booked'",
            (conc_match_id,),
        )["sold"]
    )
    check(
        "45. Simultaneous bookings (10 threads, capacity 5) never exceed capacity",
        sold_total == 5 and thread_results.count(True) == 5 and thread_results.count(False) == 5,
        f"sold={sold_total}, successes={thread_results.count(True)}",
    )

    # ============================================================
    # F. DIRECT DATABASE CONSTRAINT CHECKS (FK, PK, CHECK)
    # ============================================================
    constraint_cases = [
        ("DB CHECK: home_club_id <> away_club_id", "INSERT INTO `MATCH` (match_date, kickoff_time, venue, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Test', 50, 10, 1, 1)", (today + timedelta(days=50), time(18, 0)), 3819),
        ("DB CHECK: capacity > 0", "INSERT INTO `MATCH` (match_date, kickoff_time, venue, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Test', 50, 0, 1, 2)", (today + timedelta(days=50), time(18, 0)), 3819),
        ("DB CHECK: ticket_price >= 0", "INSERT INTO `MATCH` (match_date, kickoff_time, venue, ticket_price, capacity, home_club_id, away_club_id) VALUES (%s, %s, 'Test', -5, 10, 1, 2)", (today + timedelta(days=50), time(18, 0)), 3819),
        ("DB CHECK: scores must both be NULL or both NOT NULL", "UPDATE `MATCH` SET home_score = 1, away_score = NULL WHERE match_id = 1", (), 3819),
        ("DB CHECK: scores only on Accepted matches", "UPDATE `MATCH` SET home_score = 1, away_score = 0 WHERE match_id = 10", (), 3819),
        ("DB Composite PK: duplicate FOLLOWS row rejected", "INSERT INTO FOLLOWS (fan_id, club_id) VALUES (1, 1)", (), 1062),
        ("DB CHECK: TICKET_BOOKING quantity > 0", "INSERT INTO TICKET_BOOKING (quantity, unit_price, status, cancelled_at, fan_id, match_id) VALUES (0, 50, 'Booked', NULL, 1, 4)", (), 3819),
        ("DB CHECK: Cancelled booking must have non-NULL cancelled_at", "INSERT INTO TICKET_BOOKING (quantity, unit_price, status, cancelled_at, fan_id, match_id) VALUES (1, 50, 'Cancelled', NULL, 1, 4)", (), 3819),
        ("DB FK RESTRICT: cannot delete club referenced by MATCH", "DELETE FROM CLUB WHERE club_id = 1", (), 1451),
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

    print(f"\nTEST SUMMARY ({config.TEST_DB_NAME}): {passed} passed, {failed} failed.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(run_all_tests())
