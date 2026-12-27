# PitchPulse — Football Club & Fan Management System

## 1. Project Overview
PitchPulse is an undergraduate Database Management Systems (DBMS) course project built with **Python**, **Flask**, and **MySQL 8.0.16+** using raw, parameterized SQL queries (no ORM). Everything runs locally on `127.0.0.1:5000` with locally bundled Bootstrap 5 assets (no internet connection required).

For a short walkthrough, see [One match, three features](MATCH_FLOW.md). It traces a match request, a follow and a booking from HTML through Flask to MySQL.

## 2. Implemented Features (Milestones 1 & 2)
- **Authentication (Club & Fan roles):** Role-based login against separate `CLUB` and `FAN` tables, Werkzeug password hashing, Flask session auth, server-side ownership checks, and CSRF protection on all `POST` forms.
- **Feature 1 — Player Contracts and Salary Payments (Club only):**
  - View the club's current active roster (with SQL-calculated age `TIMESTAMPDIFF`), search by name, filter by position, and inspect scheduled/historical contracts.
  - Register a new `PLAYER` and initial `CONTRACT` together in one atomic transaction.
  - Create subsequent non-overlapping contracts for existing club-linked players, extend active contracts (renewal), end in-force contracts early (`end_date = CURDATE()`, `status = 'Ended'`), and view contracts expiring within 30 days.
  - Record monthly salary payments (`SALARY_PAYMENT` weak entity with composite PK `(contract_id, salary_month)`), always copying the agreed rate from MySQL and preventing duplicate months.
- **Feature 2 — Training and Attendance (Club only):**
  - Schedule single-day training sessions with same-club time-overlap prevention (back-to-back sessions and cross-club simultaneous sessions allowed).
  - Open historical attendance sheets using `CONTRACT` dates covering `session_date` + `LEFT JOIN ATTENDS`, and save batches atomically using MySQL upsert.
  - View per-player attendance reports with optional date-range filtering, conditional aggregation, `Unmarked` visibility, and `attended = Present + Late` percentage (`N/A` when `marked = 0`).
- **Feature 4 — Match Fixtures and Results (Club + Fan):** Friendly match requests (`Pending` / `Accepted` / `Rejected`), incoming request responses, club matches split into Upcoming / Awaiting Results / Completed, home-club score recording (including `0-0`), and fan fixture/result views.
- **Feature 7 — Club Following and Fan Feed (Fan):** Explore/search clubs (`LIKE`), follow/unfollow via `FOLLOWS`, and a duplicate-free personalized Fan Feed (`EXISTS`).
- **Feature 8 — Match Ticket Booking (Club + Fan):** Available upcoming fixtures, row-locked booking transaction (`SELECT ... FOR UPDATE`), `unit_price` snapshot, booking history & pre-kickoff cancellation, and home-club ticket sales & active revenue summary.

## 3. Database Overview (10 Tables)
| Milestone | Table | Primary Key | Key Relationships |
| :--- | :--- | :--- | :--- |
| M1 | `CLUB` | `club_id` | Parent of `` `MATCH` `` (home & away), `FOLLOWS`, `CONTRACT`, `TRAINING_SESSION` |
| M1 | `FAN` | `fan_id` | Parent of `FOLLOWS`, `TICKET_BOOKING` |
| M1 | `` `MATCH` `` | `match_id` | `home_club_id`, `away_club_id` → `CLUB` (`ON DELETE RESTRICT`) |
| M1 | `FOLLOWS` | `(fan_id, club_id)` | M:N junction `FAN` ↔ `CLUB` (`ON DELETE CASCADE`) |
| M1 | `TICKET_BOOKING` | `booking_id` | `fan_id` → `FAN`, `match_id` → `` `MATCH` `` (`ON DELETE RESTRICT`) |
| M2 | `PLAYER` | `player_id` | Independent player entity (no `club_id`); parent of `CONTRACT`, `ATTENDS` |
| M2 | `CONTRACT` | `contract_id` | `player_id` → `PLAYER`, `club_id` → `CLUB` (`ON DELETE RESTRICT`) |
| M2 | `SALARY_PAYMENT` | `(contract_id, salary_month)` | Weak entity of `CONTRACT` (`ON DELETE RESTRICT`) |
| M2 | `TRAINING_SESSION` | `session_id` | `club_id` → `CLUB` (`ON DELETE RESTRICT`) |
| M2 | `ATTENDS` | `(player_id, session_id)` | M:N junction `PLAYER` ↔ `TRAINING_SESSION` (`ON DELETE RESTRICT`) |

## 4. Route & File Map
```text
pitchpulse/
├── app.py                 # Flask app, Jinja filters, error handlers, blueprint registration
├── auth_routes.py         # /, /login, /logout, CSRF & check_access()
├── club_routes.py         # /club/dashboard, /club/matches/*, /club/requests/*, /club/ticket-sales
├── fan_routes.py          # /fan/dashboard, /fan/clubs/*, /fan/following, /fan/matches/*, /fan/bookings/*
├── players_routes.py      # /club/players/*, /club/contracts/* (Feature 1)
├── training_routes.py     # /club/training/* (Feature 2)
├── db.py                  # MySQL connection & fetch_one/fetch_all/execute_write helpers
├── config.example.py      # Copy to config.py (gitignored)
├── seed.py                # Safe seeder (plain, --milestone2, or destructive --reset)
├── database/
│   ├── schema.sql         # Non-destructive 10-table schema (CREATE TABLE IF NOT EXISTS)
│   ├── reset_db.sql       # DESTRUCTIVE: drops all 10 tables in child-before-parent order
│   └── sample_queries.sql # Read-only representative SQL queries for all 5 features
├── templates/             # Shared base.html + Bootstrap 5 templates per page
├── static/                # Locally bundled Bootstrap 5 CSS/JS + custom style.css
├── tests/test_pitchpulse.py # Automated MySQL tests (strictly on pitchpulse_test)
└── VIVA_GUIDE.md          # Complete DBMS, SQL, backend, and viva Q&A guide
```

## 5. Fresh Installation (Empty MySQL Server)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp config.example.py config.py   # edit with your local MySQL credentials
mysql -h 127.0.0.1 -P 3306 -u root < database/schema.sql
python seed.py
```
*(Add `-p` after `-u root` if your MySQL `root` user requires a password.)*

## 6. Non-Destructive Milestone 2 Upgrade (Existing Populated Milestone 1 DB)
Preserves all existing Milestone 1 rows (`CLUB`, `FAN`, `` `MATCH` ``, `FOLLOWS`, `TICKET_BOOKING`) and adds only the 5 new tables and their sample data:
```bash
mysql -h 127.0.0.1 -P 3306 -u root < database/schema.sql
python seed.py --milestone2
```
- `database/schema.sql` uses `CREATE TABLE IF NOT EXISTS`, so existing tables and rows are untouched (note: it does not alter columns on already-existing tables).
- `python seed.py --milestone2` locates demo clubs by email, refuses to run if any Milestone 2 table already contains data, and commits all Milestone 2 inserts in one transaction.

## 7. Normal Startup (Everyday Use)
```bash
source .venv/bin/activate
python app.py
```
Open **http://127.0.0.1:5000** in your browser.

## 8. Isolated Automated Testing (`pitchpulse_test`)
Automated tests run **strictly** against `pitchpulse_test` (`TEST_DB_NAME` in `config.py`) and explicitly abort if `TEST_DB_NAME` is misconfigured or matches `DB_NAME`. Your main `pitchpulse` database is never modified:
```bash
python tests/test_pitchpulse.py
```

## 9. DESTRUCTIVE: Intentional Full Database Reset
> **WARNING — DESTRUCTIVE COMMANDS:** The commands below **permanently delete all data** in `pitchpulse`. Only run them when you intentionally want to wipe everything and start fresh.

- **Wipe all 10 tables' rows and re-seed fresh demo data:**
  ```bash
  python seed.py --reset
  ```
- **Drop all 10 tables, rebuild schema, and re-seed:**
  ```bash
  mysql -h 127.0.0.1 -P 3306 -u root < database/reset_db.sql
  mysql -h 127.0.0.1 -P 3306 -u root < database/schema.sql
  python seed.py
  ```

## 10. Demonstration Login Credentials

The fixture and training dates below are relative to the day you ran the seed script. For a new demo, you can schedule a fresh match without resetting the database.
All demo accounts use password **`password123`**:
- **Clubs:** `barcelona@example.com` (rich Milestone 1 + 2 data: expiring/active/ended/scheduled contracts, payments, 5 past sessions including 1 unmarked + 1 future session), `realmadrid@example.com` (3 players, expiring contract, past & future sessions), `liverpool@example.com`, `mancity@example.com`, `arsenal@example.com`, `bayern@example.com`
- **Fans:** `dhrubo@example.com`, `fan2@example.com`, `fan3@example.com`
