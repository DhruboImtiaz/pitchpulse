# PitchPulse — Football Club & Fan Management System

## 1. Project Overview
PitchPulse is an undergraduate Database Management Systems (DBMS) course project built with **Python**, **Flask**, and **MySQL 8.0.16+** using raw, parameterized SQL queries (no ORM). Everything runs locally on `127.0.0.1:5000` with locally bundled Bootstrap 5 assets (no internet connection required).

Follow a form through Flask and MySQL in [One match, three features](MATCH_FLOW.md) or [How availability and squad selection connect](VIVA_GUIDE.md#m-how-availability-and-squad-selection-connect).

## 2. Implemented Features (all nine features)
- **Authentication (Club & Fan roles):** Role-based login against separate `CLUB` and `FAN` tables, Werkzeug password hashing, Flask session auth, server-side ownership checks, and CSRF protection on all `POST` forms.
- **Feature 1 — Player Contracts and Salary Payments (Club only):** Current active roster with SQL-calculated age (`TIMESTAMPDIFF`), atomic player + first contract registration, subsequent non-overlapping contracts, active contract renewal, early closure (`end_date = CURDATE()`, `status = 'Ended'`, also cleaning up uncovered future squad selections), 30-day expiring contracts view, and weak-entity monthly salary payments.
- **Feature 2 — Training and Attendance (Club only):** Single-day session scheduling with same-club overlap prevention, historical attendance sheets (`LEFT JOIN ATTENDS`), atomic batch upsert, and per-player attendance reports.
- **Feature 3 — Injury and Player Availability (Club only):**
  - View the current active roster's availability today (All / Available / Unavailable filter, Overdue badges, multiple open reasons displayed without duplicating players).
  - Record injuries and suspensions (`AVAILABILITY_RECORD`) for players with an active contract today; automatically removes the player from affected upcoming `PLAYS_IN` squad selections inside the same transaction.
  - View club-scoped incident history and record `actual_return` dates (`start_date < actual_return <= today`) without overwriting previous incidents.
- **Feature 4 — Match Fixtures and Results (Club + Fan):** Friendly match requests (`Pending` / `Accepted` / `Rejected`), incoming request responses, club matches split into Upcoming / Awaiting Results / Completed, home-club score recording (including `0-0`), and fan fixture/result views.
- **Feature 5 — Squad Selection and Performance (Club only):**
  - Select matchday squads (`PLAYS_IN`) before kickoff for Accepted fixtures: **1–11 starters** plus optional substitutes (supporting small demo rosters), checking contract coverage and `NOT EXISTS` availability on `match_date`. Lineups freeze at kickoff.
  - Record and edit per-side match performance (`minutes_played`, `goals`, `assists`, `yellow_cards`, `red_cards`) after kickoff and after the home club saves the official final score, enforcing team goal/assist caps and unused-substitute (`0` minutes, four `0`s) rules.
  - View club-attributed player totals and compare any two club-linked players side by side with optional inclusive date filters (`from_date`, `to_date`).
- **[Feature 6 — Scouting and Transfers](VIVA_GUIDE.md#p-scouting-and-transfers)** lets a club search players, save private notes and trial results, make offers and respond as the selling club. Accepting an offer closes competing bids for that contract. It leaves the contract itself unchanged.
- **Feature 7 — Club Following and Fan Feed (Fan):** Explore/search clubs (`LIKE`), follow/unfollow via `FOLLOWS`, and duplicate-free personalized Fan Feed (`EXISTS`).
- **Feature 8 — Match Ticket Booking (Club + Fan):** Upcoming fixture booking inside a row-locked MySQL transaction (`SELECT ... FOR UPDATE`), `unit_price` snapshot, booking history & cancellation, and home-club ticket sales summary.
- **[Feature 9 — Merchandise and Jersey Orders](VIVA_GUIDE.md#q-merchandise-and-jersey-orders)** lets clubs list products, restock and track orders. Fans can order several items from one club at a time, add optional jersey printing and follow delivery.

### Key Date & Selection Rules
- **Contract dates are inclusive** (`start_date <= match_date <= end_date`). Ending a contract early sets `end_date = CURDATE()`, so today remains its final covered date and a replacement can begin tomorrow.
- **Availability blocking is `[start_date, actual_return)`:** an incident blocks selection starting on `start_date` inclusive until `actual_return` exclusive. `expected_return` is an estimate only; an open record (`actual_return IS NULL`) still blocks selection even past `expected_return`.
- **Kickoff freezes lineups:** post-kickoff squads are read-only; recording a retrospective injury never alters an already-played match's lineup, score, or performance.
- **Small-squad rule:** 1–11 starters plus optional substitutes (no fixed 11-player or goalkeeper requirement).

## 3. Database Overview (17 Tables)
| Milestone | Table | Primary Key | Key Relationships |
| :--- | :--- | :--- | :--- |
| M1 | `CLUB` | `club_id` | Parent of `` `MATCH` `` (home & away), `FOLLOWS`, `CONTRACT`, `TRAINING_SESSION` |
| M1 | `FAN` | `fan_id` | Parent of `FOLLOWS`, `TICKET_BOOKING` |
| M1 | `` `MATCH` `` | `match_id` | `home_club_id`, `away_club_id` → `CLUB` (`ON DELETE RESTRICT`) |
| M1 | `FOLLOWS` | `(fan_id, club_id)` | M:N junction `FAN` ↔ `CLUB` (`ON DELETE CASCADE`) |
| M1 | `TICKET_BOOKING` | `booking_id` | `fan_id` → `FAN`, `match_id` → `` `MATCH` `` (`ON DELETE RESTRICT`) |
| M2 | `PLAYER` | `player_id` | Independent player entity (no `club_id`); parent of `CONTRACT`, `ATTENDS`, `AVAILABILITY_RECORD`, `PLAYS_IN` |
| M2 | `CONTRACT` | `contract_id` | `player_id` → `PLAYER`, `club_id` → `CLUB` (`ON DELETE RESTRICT`) |
| M2 | `SALARY_PAYMENT` | `(contract_id, salary_month)` | Weak entity of `CONTRACT` (`ON DELETE RESTRICT`) |
| M2 | `TRAINING_SESSION` | `session_id` | `club_id` → `CLUB` (`ON DELETE RESTRICT`) |
| M2 | `ATTENDS` | `(player_id, session_id)` | M:N junction `PLAYER` ↔ `TRAINING_SESSION` (`ON DELETE RESTRICT`) |
| M3 | `AVAILABILITY_RECORD` | `record_id` | `player_id` → `PLAYER` (`ON DELETE RESTRICT`); indexed on `(player_id, start_date)` |
| M3 | `PLAYS_IN` | `(player_id, match_id)` | M:N junction `PLAYER` ↔ `` `MATCH` `` (`ON DELETE RESTRICT`); indexed on `(match_id, side)` |
| M4 | `SHORTLISTS` | `(club_id, player_id)` | Private notes and trial details for a club and player |
| M4 | `TRANSFER_OFFER` | `offer_id` | References the player, buying club and selling club |
| M4 | `PRODUCT` | `product_id` | Each product belongs to a club |
| M4 | `` `ORDER` `` | `order_id` | Each order belongs to a fan |
| M4 | `ORDER_ITEM` | `(order_id, item_no)` | Each line references one order and one product |

## 4. Route & File Map
```text
pitchpulse/
├── app.py                   # Flask app, Jinja filters, error handlers, blueprint registration
├── auth_routes.py           # /, /login, /logout, CSRF & check_access()
├── club_routes.py           # /club/dashboard, /club/matches/*, /club/requests/*, /club/ticket-sales
├── fan_routes.py            # /fan/dashboard, /fan/clubs/*, /fan/following, /fan/matches/*, /fan/bookings/*
├── players_routes.py        # /club/players/*, /club/contracts/* (Feature 1)
├── training_routes.py       # /club/training/* (Feature 2)
├── availability_routes.py   # /club/availability, /club/players/<id>/availability*, /club/availability/<id>/return (Feature 3)
├── squad_routes.py          # /club/matches/<id>/squad, /club/matches/<id>/performance, /club/player-stats (Feature 5)
├── scouting_routes.py       # Player search, trials and transfer offers (6)
├── shop_routes.py           # Products, checkout and orders (9)
├── form_values.py           # Money and whole-number input checks
├── selection.py             # Shared get_selection_roster() and cleanup_ineligible_future_selections()
├── db.py                    # MySQL connection & fetch_one/fetch_all/execute_write helpers
├── config.example.py        # Copy to config.py (gitignored)
├── seed.py                  # Safe seeder (plain, --milestone2, --milestone3, or destructive --reset)
├── database/
│   ├── schema.sql           # Non-destructive 17-table schema (CREATE TABLE IF NOT EXISTS)
│   ├── reset_db.sql         # DESTRUCTIVE: drops all 17 tables in child-before-parent order
│   └── sample_queries.sql   # Read-only representative SQL queries for all 9 features
├── templates/               # Shared base.html + Bootstrap 5 templates per page
├── static/                  # Locally bundled Bootstrap 5 CSS/JS + custom style.css
├── tests/test_final_features.py  # Feature 6 and 9 scenarios called by the main test script
├── tests/test_pitchpulse.py # Automated MySQL tests (strictly on pitchpulse_test)
└── VIVA_GUIDE.md            # Complete DBMS, SQL, backend, and viva Q&A guide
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

## 6. Upgrade an existing installation

From the project folder with your existing `config.py` and local MySQL running, use the following commands.

```bash
git pull --ff-only origin main
source .venv/bin/activate
mysql -h 127.0.0.1 -P 3306 -u root < database/schema.sql
python app.py
```

The additive schema creates missing tables for either a 10-table or 12-table installation. Existing rows are preserved. Use **Club Shop → Products** to list your first jersey. There is no reset or new seed step required. The full fresh seed includes three sample products.

If upgrading from an earlier milestone, the optional `python seed.py --milestone2` and `python seed.py --milestone3` commands only add their respective sample data when the matching tables are empty and the demo prerequisites exist. An older fixture may have passed kickoff. The application works without these samples.

## 7. Normal Startup (Everyday Use — Does Not Re-Seed)
```bash
source .venv/bin/activate
python app.py
```
Open **http://127.0.0.1:5000** in your browser.

## 8. Isolated Automated Testing (`pitchpulse_test`)
The test runner drops and recreates the demo tables in `pitchpulse_test`. Automated tests run **strictly** against `pitchpulse_test` (`TEST_DB_NAME` in `config.py`) and abort if `TEST_DB_NAME` is not `pitchpulse_test` or matches `DB_NAME`. Your main `pitchpulse` database is never modified:
```bash
python tests/test_pitchpulse.py
```

## 9. DESTRUCTIVE: Optional Full Database Reset
> **WARNING — DESTRUCTIVE COMMANDS:** Permanently deletes all data in `pitchpulse`. Run only when you intentionally want a clean slate.

- **Wipe all 17 tables' rows and re-seed:**
  ```bash
  python seed.py --reset
  ```
- **Drop all 17 tables, rebuild schema, and re-seed:**
  ```bash
  mysql -h 127.0.0.1 -P 3306 -u root < database/reset_db.sql
  mysql -h 127.0.0.1 -P 3306 -u root < database/schema.sql
  python seed.py
  ```

## 10. Demonstration Login Credentials
All demo accounts use password **`password123`**:
- **Clubs:** `barcelona@example.com`, `realmadrid@example.com`, `liverpool@example.com`, `mancity@example.com`, `arsenal@example.com`, `bayern@example.com`
- **Fans:** `dhrubo@example.com`, `fan2@example.com`, `fan3@example.com`
