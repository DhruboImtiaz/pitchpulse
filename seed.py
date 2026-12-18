"""Idempotent seed script for PitchPulse.

Clears all table rows in reverse FK order, resets AUTO_INCREMENT counters,
and populates demo data using dates relative to today.
All demo accounts use password: password123
"""

from datetime import date, time, timedelta
import os
import sys

from dotenv import load_dotenv
import pymysql
from werkzeug.security import generate_password_hash

load_dotenv()


def get_connection():
    return pymysql.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "pitchpulse"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


def first_of_month(d: date) -> date:
    return d.replace(day=1)


def next_month(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def months_in_range(start_d: date, end_d: date) -> list[date]:
    cur = first_of_month(start_d)
    last = first_of_month(end_d)
    result = []
    while cur <= last:
        result.append(cur)
        cur = next_month(cur)
    return result


def dob_for_age(today: date, years: int, extra_days: int = 0) -> date:
    try:
        base = today.replace(year=today.year - years)
    except ValueError:
        # Handle Feb 29 on leap years
        base = today.replace(year=today.year - years, day=28)
    return base - timedelta(days=extra_days)


def seed():
    today = date.today()
    pw_hash = generate_password_hash("password123")

    try:
        conn = get_connection()
    except pymysql.MySQLError as exc:
        print(f"ERROR: Could not connect to MySQL: {exc}", file=sys.stderr)
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            # Clear tables in reverse FK dependency order
            for table in (
                "ticket_bookings",
                "matches",
                "salary_payments",
                "contracts",
                "players",
                "fans",
                "clubs",
            ):
                cur.execute(f"DELETE FROM {table}")
                if table != "salary_payments":
                    cur.execute(f"ALTER TABLE {table} AUTO_INCREMENT = 1")

            # 1. Clubs (4)
            clubs_data = [
                ("Dhaka Strikers", "Dhaka", "dhaka@club.test", pw_hash),
                ("Chattogram Lions", "Chattogram", "chattogram@club.test", pw_hash),
                ("Sylhet Hawks", "Sylhet", "sylhet@club.test", pw_hash),
                ("Khulna Tigers", "Khulna", "khulna@club.test", pw_hash),
            ]
            club_ids = {}
            for name, city, email, ph in clubs_data:
                cur.execute(
                    "INSERT INTO clubs (name, city, email, password_hash) VALUES (%s, %s, %s, %s)",
                    (name, city, email, ph),
                )
                club_ids[name] = cur.lastrowid

            # 2. Fans (3)
            fans_data = [
                ("Arif Hasan", "fan1@pitch.test", pw_hash),
                ("Nadia Rahman", "fan2@pitch.test", pw_hash),
                ("Tariq Mahmud", "fan3@pitch.test", pw_hash),
            ]
            fan_ids = {}
            for name, email, ph in fans_data:
                cur.execute(
                    "INSERT INTO fans (name, email, password_hash) VALUES (%s, %s, %s)",
                    (name, email, ph),
                )
                fan_ids[email] = cur.lastrowid

            # 3. Players (16: 4 per club)
            players_spec = [
                # Dhaka Strikers (0..3)
                ("Mahmudul Karim", dob_for_age(today, 27, 40), "GK"),
                ("Sajidul Islam", dob_for_age(today, 25, 110), "DF"),
                ("Rafiqul Alam", dob_for_age(today, 26, 20), "MF"),
                ("Tanvir Hossain", dob_for_age(today, 24, 90), "FW"),
                # Chattogram Lions (4..7)
                ("Imran Chowdhury", dob_for_age(today, 29, 15), "GK"),
                ("Naimur Rahman", dob_for_age(today, 23, 200), "DF"),
                ("Farhan Kabir", dob_for_age(today, 22, 60), "MF"),
                ("Mehedi Hasan", dob_for_age(today, 28, 130), "FW"),
                # Sylhet Hawks (8..11)
                ("Ashraful Haque", dob_for_age(today, 30, 50), "GK"),
                ("Kamrul Ahsan", dob_for_age(today, 26, 175), "DF"),
                ("Shafiq Ahmed", dob_for_age(today, 21, 80), "MF"),
                ("Rashedul Mia", dob_for_age(today, 24, 140), "FW"),
                # Khulna Tigers (12..15)
                ("Sohel Rana", dob_for_age(today, 28, 30), "GK"),
                ("Biplob Dey", dob_for_age(today, 25, 160), "DF"),
                ("Zahidul Haque", dob_for_age(today, 23, 75), "MF"),
                ("Faisal Mahmud", dob_for_age(today, 22, 190), "FW"),
            ]
            player_ids = []
            for name, dob, pos in players_spec:
                cur.execute(
                    "INSERT INTO players (name, date_of_birth, position) VALUES (%s, %s, %s)",
                    (name, dob, pos),
                )
                player_ids.append(cur.lastrowid)

            # 4. Contracts
            # Required scenarios:
            # - 2 expiring (in ~20 and ~45 days) -> Dhaka players 0 & 1
            # - 1 renewal chain (ENDED then ACTIVE for same player) -> Dhaka player 2
            # - 1 ACTIVE but already expired -> Dhaka player 3
            # - 1 standalone ENDED -> Chattogram player 7 (also gives a free agent for testing)
            dhaka = club_ids["Dhaka Strikers"]
            chattogram = club_ids["Chattogram Lions"]
            sylhet = club_ids["Sylhet Hawks"]
            khulna = club_ids["Khulna Tigers"]

            contracts_spec = [
                # (key, player_idx, club_id, start_date, end_date, salary, jersey, status, skip_last_n, skip_indices)
                # Dhaka Strikers
                ("dhaka_exp20", 0, dhaka, today - timedelta(days=200), today + timedelta(days=20), 85000.00, 1, "ACTIVE", 2, set()),
                ("dhaka_exp45", 1, dhaka, today - timedelta(days=220), today + timedelta(days=45), 95000.00, 4, "ACTIVE", 1, {2}),
                ("dhaka_renew_old", 2, dhaka, today - timedelta(days=450), today - timedelta(days=150), 100000.00, 8, "ENDED", 0, set()),
                ("dhaka_renew_new", 2, dhaka, today - timedelta(days=149), today + timedelta(days=215), 120000.00, 8, "ACTIVE", 1, set()),
                ("dhaka_expired", 3, dhaka, today - timedelta(days=240), today - timedelta(days=15), 110000.00, 9, "ACTIVE", 2, set()),
                # Chattogram Lions
                ("ctg_gk", 4, chattogram, today - timedelta(days=180), today + timedelta(days=185), 80000.00, 1, "ACTIVE", 1, set()),
                ("ctg_df", 5, chattogram, today - timedelta(days=190), today + timedelta(days=175), 90000.00, 5, "ACTIVE", 0, {1}),
                ("ctg_mf", 6, chattogram, today - timedelta(days=160), today + timedelta(days=205), 105000.00, 10, "ACTIVE", 2, set()),
                ("ctg_ended", 7, chattogram, today - timedelta(days=360), today - timedelta(days=45), 98000.00, 11, "ENDED", 0, set()),
                # Sylhet Hawks
                ("syl_gk", 8, sylhet, today - timedelta(days=150), today + timedelta(days=215), 78000.00, 1, "ACTIVE", 1, set()),
                ("syl_df", 9, sylhet, today - timedelta(days=150), today + timedelta(days=215), 88000.00, 3, "ACTIVE", 0, set()),
                ("syl_mf", 10, sylhet, today - timedelta(days=150), today + timedelta(days=215), 92000.00, 6, "ACTIVE", 2, set()),
                ("syl_fw", 11, sylhet, today - timedelta(days=150), today + timedelta(days=215), 102000.00, 7, "ACTIVE", 0, set()),
                # Khulna Tigers
                ("khl_gk", 12, khulna, today - timedelta(days=140), today + timedelta(days=225), 76000.00, 1, "ACTIVE", 0, set()),
                ("khl_df", 13, khulna, today - timedelta(days=140), today + timedelta(days=225), 84000.00, 2, "ACTIVE", 1, set()),
                ("khl_mf", 14, khulna, today - timedelta(days=140), today + timedelta(days=225), 94000.00, 14, "ACTIVE", 0, set()),
                ("khl_fw", 15, khulna, today - timedelta(days=140), today + timedelta(days=225), 108000.00, 9, "ACTIVE", 1, set()),
            ]

            for (
                _key,
                p_idx,
                c_id,
                s_date,
                e_date,
                salary,
                jersey,
                status,
                skip_last_n,
                skip_indices,
            ) in contracts_spec:
                cur.execute(
                    """
                    INSERT INTO contracts
                        (player_id, club_id, start_date, end_date, monthly_salary, jersey_no, status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (player_ids[p_idx], c_id, s_date, e_date, salary, jersey, status),
                )
                contract_id = cur.lastrowid

                # 5. Salary payments with deliberate gaps for outstanding report
                cutoff = min(today, e_date)
                all_months = months_in_range(s_date, cutoff)
                pay_count = max(0, len(all_months) - skip_last_n)
                for idx, m_date in enumerate(all_months[:pay_count]):
                    if idx in skip_indices:
                        continue
                    paid_on = min(today, m_date + timedelta(days=25))
                    cur.execute(
                        """
                        INSERT INTO salary_payments (contract_id, salary_month, amount, paid_on)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (contract_id, m_date, salary, paid_on),
                    )

            # 6. Matches (4)
            # a) Past ACCEPTED with a score
            cur.execute(
                """
                INSERT INTO matches
                    (home_club_id, away_club_id, match_date, kickoff_time, venue,
                     request_status, home_score, away_score, ticket_price, capacity)
                VALUES (%s, %s, %s, %s, %s, 'ACCEPTED', %s, %s, %s, %s)
                """,
                (
                    dhaka,
                    sylhet,
                    today - timedelta(days=14),
                    time(16, 0),
                    "Bangabandhu National Stadium, Dhaka",
                    2,
                    1,
                    400.00,
                    100,
                ),
            )
            past_match_id = cur.lastrowid

            # b) Upcoming ACCEPTED with capacity 5, price 500, and 4 seats already sold
            cur.execute(
                """
                INSERT INTO matches
                    (home_club_id, away_club_id, match_date, kickoff_time, venue,
                     request_status, home_score, away_score, ticket_price, capacity)
                VALUES (%s, %s, %s, %s, %s, 'ACCEPTED', NULL, NULL, %s, %s)
                """,
                (
                    dhaka,
                    khulna,
                    today + timedelta(days=10),
                    time(18, 30),
                    "Bangabandhu National Stadium, Dhaka",
                    500.00,
                    5,
                ),
            )
            upcoming_match_id = cur.lastrowid

            # c) PENDING request from Dhaka Strikers to Chattogram Lions
            cur.execute(
                """
                INSERT INTO matches
                    (home_club_id, away_club_id, match_date, kickoff_time, venue,
                     request_status, home_score, away_score, ticket_price, capacity)
                VALUES (%s, %s, %s, %s, %s, 'PENDING', NULL, NULL, 0.00, 0)
                """,
                (
                    dhaka,
                    chattogram,
                    today + timedelta(days=25),
                    time(17, 0),
                    "Dhaka",
                ),
            )

            # d) REJECTED match
            cur.execute(
                """
                INSERT INTO matches
                    (home_club_id, away_club_id, match_date, kickoff_time, venue,
                     request_status, home_score, away_score, ticket_price, capacity)
                VALUES (%s, %s, %s, %s, %s, 'REJECTED', NULL, NULL, 0.00, 0)
                """,
                (
                    sylhet,
                    khulna,
                    today + timedelta(days=30),
                    time(15, 30),
                    "Sylhet District Stadium",
                ),
            )

            # 7. Ticket bookings
            # 4 seats sold on the capacity-5 upcoming match (2 + 2 = 4, leaving 1 seat)
            cur.execute(
                """
                INSERT INTO ticket_bookings (fan_id, match_id, quantity, unit_price, status)
                VALUES (%s, %s, %s, %s, 'CONFIRMED')
                """,
                (fan_ids["fan1@pitch.test"], upcoming_match_id, 2, 500.00),
            )
            cur.execute(
                """
                INSERT INTO ticket_bookings (fan_id, match_id, quantity, unit_price, status)
                VALUES (%s, %s, %s, %s, 'CONFIRMED')
                """,
                (fan_ids["fan2@pitch.test"], upcoming_match_id, 2, 500.00),
            )
            # Past match booking for fan1 (shows revenue & past booking history)
            cur.execute(
                """
                INSERT INTO ticket_bookings (fan_id, match_id, quantity, unit_price, status)
                VALUES (%s, %s, %s, %s, 'CONFIRMED')
                """,
                (fan_ids["fan1@pitch.test"], past_match_id, 3, 400.00),
            )

        conn.commit()
        print("Seed completed successfully.")
        print("Demo login password for all clubs and fans: password123")
        print("Clubs: dhaka@club.test, chattogram@club.test, sylhet@club.test, khulna@club.test")
        print("Fans:  fan1@pitch.test, fan2@pitch.test, fan3@pitch.test")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    seed()
