"""Concurrency test for PitchPulse ticket booking (Feature 8).

Spawns 10 threads, each with its own MySQL connection, attempting to book
seats on a capacity-5 match simultaneously via `book_tickets_tx`.
Asserts that the confirmed seat count NEVER exceeds match capacity.
"""

from datetime import date, time, timedelta
import os
import sys
import threading

# Allow running directly via: python tests/concurrency_test.py
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from werkzeug.security import generate_password_hash

from blueprints.tickets import book_tickets_tx
from db import execute, query_one, transaction


NUM_THREADS = 10


def _create_temp_fans(count: int, prefix: str) -> list[int]:
    pw_hash = generate_password_hash("password123")
    fan_ids = []
    with transaction() as (_conn, cur):
        for i in range(count):
            email = f"{prefix}_{i}@conc.test"
            cur.execute(
                "INSERT INTO fans (name, email, password_hash) VALUES (%s, %s, %s)",
                (f"Concurrency Fan {i}", email, pw_hash),
            )
            fan_ids.append(cur.lastrowid)
    return fan_ids


def _cleanup_temp_fans_and_bookings(fan_ids: list[int], match_id: int | None = None):
    if not fan_ids:
        return
    placeholders = ", ".join(["%s"] * len(fan_ids))
    with transaction() as (_conn, cur):
        cur.execute(
            f"DELETE FROM ticket_bookings WHERE fan_id IN ({placeholders})",
            tuple(fan_ids),
        )
        cur.execute(
            f"DELETE FROM fans WHERE fan_id IN ({placeholders})",
            tuple(fan_ids),
        )
        if match_id is not None:
            cur.execute("DELETE FROM matches WHERE match_id = %s", (match_id,))


def _run_concurrent_booking(match_id: int, fan_ids: list[int], qty_per_thread: int = 1):
    barrier = threading.Barrier(len(fan_ids))
    results: list[tuple[int, bool, str]] = []
    results_lock = threading.Lock()

    def worker(fan_id: int):
        barrier.wait()
        ok, msg = book_tickets_tx(fan_id, match_id, qty_per_thread)
        with results_lock:
            results.append((fan_id, ok, msg))

    threads = [threading.Thread(target=worker, args=(fid,)) for fid in fan_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    return results


def test_seeded_capacity_5_match():
    """10 threads race for the last 1 remaining seat on the seeded capacity-5 match (4 already sold)."""
    match = query_one(
        """
        SELECT match_id, capacity
        FROM matches
        WHERE request_status = 'ACCEPTED'
          AND capacity = 5
          AND TIMESTAMP(match_date, kickoff_time) > NOW()
        ORDER BY match_id ASC
        LIMIT 1
        """
    )
    assert match is not None, "Seeded upcoming capacity-5 match not found. Run seed.py first."
    match_id = match["match_id"]
    capacity = int(match["capacity"])

    before = query_one(
        "SELECT COALESCE(SUM(quantity), 0) AS sold FROM ticket_bookings WHERE match_id = %s AND status = 'CONFIRMED'",
        (match_id,),
    )
    sold_before = int(before["sold"])
    expected_new_seats = max(capacity - sold_before, 0)

    fan_ids = _create_temp_fans(NUM_THREADS, "seeded_race")
    try:
        results = _run_concurrent_booking(match_id, fan_ids, qty_per_thread=1)

        after = query_one(
            "SELECT COALESCE(SUM(quantity), 0) AS sold FROM ticket_bookings WHERE match_id = %s AND status = 'CONFIRMED'",
            (match_id,),
        )
        sold_after = int(after["sold"])
        successes = [r for r in results if r[1]]
        failures = [r for r in results if not r[1]]

        print(
            f"[Test 1 - Seeded match #{match_id}] capacity={capacity}, "
            f"sold_before={sold_before}, sold_after={sold_after}, "
            f"succeeded={len(successes)}, rejected={len(failures)}"
        )

        assert sold_after <= capacity, f"OVERBOOKED! sold_after={sold_after} > capacity={capacity}"
        assert sold_after == capacity, f"Expected full capacity {capacity}, got {sold_after}"
        assert len(successes) == expected_new_seats, (
            f"Expected {expected_new_seats} successful thread(s), got {len(successes)}"
        )
        assert len(failures) == NUM_THREADS - expected_new_seats
        for _fid, _ok, msg in failures:
            assert "Only 0 seats left" in msg or "Only" in msg, f"Unexpected failure msg: {msg}"
    finally:
        _cleanup_temp_fans_and_bookings(fan_ids)


def test_fresh_capacity_5_match():
    """10 threads race for 5 seats (1 seat each) on a fresh capacity-5 match."""
    clubs = query_one(
        """
        SELECT c1.club_id AS home_id, c2.club_id AS away_id
        FROM clubs c1
        JOIN clubs c2 ON c1.club_id <> c2.club_id
        LIMIT 1
        """
    )
    assert clubs is not None, "Need at least 2 clubs in DB."

    _, temp_match_id = execute(
        """
        INSERT INTO matches
            (home_club_id, away_club_id, match_date, kickoff_time, venue,
             request_status, ticket_price, capacity)
        VALUES (%s, %s, %s, %s, %s, 'ACCEPTED', 500.00, 5)
        """,
        (
            clubs["home_id"],
            clubs["away_id"],
            date.today() + timedelta(days=90),
            time(19, 0),
            "Concurrency Test Stadium",
        ),
    )

    fan_ids = _create_temp_fans(NUM_THREADS, "fresh_race")
    try:
        results = _run_concurrent_booking(temp_match_id, fan_ids, qty_per_thread=1)

        after = query_one(
            "SELECT COALESCE(SUM(quantity), 0) AS sold FROM ticket_bookings WHERE match_id = %s AND status = 'CONFIRMED'",
            (temp_match_id,),
        )
        sold_after = int(after["sold"])
        successes = [r for r in results if r[1]]
        failures = [r for r in results if not r[1]]

        print(
            f"[Test 2 - Fresh match #{temp_match_id}] capacity=5, "
            f"sold_after={sold_after}, succeeded={len(successes)}, rejected={len(failures)}"
        )

        assert sold_after <= 5, f"OVERBOOKED! sold_after={sold_after} > 5"
        assert sold_after == 5, f"Expected 5 confirmed seats, got {sold_after}"
        assert len(successes) == 5, f"Expected 5 successes, got {len(successes)}"
        assert len(failures) == 5, f"Expected 5 rejections, got {len(failures)}"
    finally:
        _cleanup_temp_fans_and_bookings(fan_ids, match_id=temp_match_id)


if __name__ == "__main__":
    test_seeded_capacity_5_match()
    test_fresh_capacity_5_match()
    print("ALL CONCURRENCY TESTS PASSED.")
