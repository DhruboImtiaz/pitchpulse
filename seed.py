"""Seed script to populate PitchPulse with demonstration data.

First-time usage (only runs when tables are empty):
    python seed.py

Intentional reset (deletes existing rows and re-seeds fresh demo data):
    python seed.py --reset

All demonstration accounts use the password: password123
"""

from datetime import datetime, time, timedelta
from decimal import Decimal
import sys

from werkzeug.security import generate_password_hash

import config
from db import get_db_connection

DEMO_PASSWORD = "password123"
TABLES_IN_DELETE_ORDER = ("TICKET_BOOKING", "FOLLOWS", "`MATCH`", "FAN", "CLUB")


def has_existing_data(cursor):
    """Return True if any PitchPulse table already contains rows."""
    for table in TABLES_IN_DELETE_ORDER:
        cursor.execute(f"SELECT COUNT(*) FROM {table}")
        if cursor.fetchone()[0] > 0:
            return True
    return False


def seed_database(database_name=None, reset=False):
    """Insert demonstration data into the target database.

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
                print("To intentionally clear and re-seed, run: python seed.py --reset")
                return False

            for table in TABLES_IN_DELETE_ORDER:
                cursor.execute(f"DELETE FROM {table}")
                if table != "FOLLOWS":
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
        # Dhrubo follows Barcelona, Real Madrid (both sides of Match #4), and Liverpool.
        # fan2 follows Arsenal and Manchester City. fan3 follows no clubs.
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
            # (key, day_offset, kickoff, venue, status, home_score, away_score, price, capacity, home, away)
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
            # Match 4 (cap 50): 5 active booked + 2 cancelled
            (now - timedelta(days=2), 2, Decimal("120.00"), "Booked", None, "dhrubo@example.com", "upcoming_partial"),
            (now - timedelta(days=2), 3, Decimal("120.00"), "Booked", None, "fan2@example.com", "upcoming_partial"),
            (now - timedelta(days=3), 2, Decimal("120.00"), "Cancelled", now - timedelta(days=1), "fan2@example.com", "upcoming_partial"),
            # Match 5 (cap 10): 4 + 6 = 10 booked (Sold Out)
            (now - timedelta(days=3), 4, Decimal("110.00"), "Booked", None, "dhrubo@example.com", "sold_out"),
            (now - timedelta(days=2), 6, Decimal("110.00"), "Booked", None, "fan2@example.com", "sold_out"),
            # Match 7 (cap 10): 4 + 3 = 7 booked (3 remaining)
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

        connection.commit()
        print(f"Database '{target_db}' seeded successfully! (Demo password: {DEMO_PASSWORD})")
        return True
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    reset_requested = "--reset" in sys.argv[1:]
    seed_database(reset=reset_requested)
