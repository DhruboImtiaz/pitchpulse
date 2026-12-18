# PitchPulse — Football Club & Fan Management System

## 1. Project Overview
PitchPulse is an undergraduate Database Management Systems (DBMS) course project built with **Python**, **Flask**, and **MySQL 8.0.16+** using raw, parameterized SQL queries (no ORM). This milestone implements role-based authentication and three core features from the full PitchPulse specification while keeping the database schema aligned with the complete ER diagram and relational schema for future milestones.

## 2. Implemented Features
- **Login & Logout (Club and Fan roles):** Role-based authentication against separate `CLUB` and `FAN` tables using `werkzeug.security` password hashes, Flask sessions, and CSRF protection.
- **Feature 4 — Match Fixtures and Results (Club + Fan):**
  - Home clubs create match requests (`Pending`) with opponent, date, kickoff time, venue, ticket price (`DECIMAL(10,2)` up to `99999999.99`, max 2 decimal places), and stadium capacity (`INT UNSIGNED`, `1` to `4294967295`).
  - Receiving (away) clubs accept or reject incoming pending requests; requesting clubs track outgoing request statuses.
  - Clubs view their accepted matches grouped into **Upcoming**, **Awaiting Results**, and **Completed**.
  - Home clubs record official scores after kickoff (including valid `0-0` draws).
  - Fans view all confirmed upcoming fixtures and completed results (never `Pending` or `Rejected` requests).
- **Feature 7 — Club Following and Fan Feed (Fan):**
  - Explore all registered clubs and search by club name or city (`LIKE`).
  - Follow and unfollow clubs (`FOLLOWS` junction table with composite primary key `(fan_id, club_id)`).
  - Personalized Fan Dashboard displaying upcoming fixtures (ascending) and recent results (descending) for followed clubs without duplicate entries when following both clubs in a match.
- **Feature 8 — Match Ticket Booking (Club + Fan):**
  - Fans browse upcoming accepted matches with live remaining ticket availability (calculated via SQL) and book tickets for any eligible match.
  - Overbooking is prevented using a MySQL transaction with `SELECT ... FOR UPDATE` on the target `` `MATCH` `` row.
  - `unit_price` is snapshotted from `` `MATCH`.ticket_price `` on the server at booking time.
  - Fans view booking history and cancel active bookings before kickoff (`status = 'Cancelled'`, `cancelled_at = CURRENT_TIMESTAMP`), preserving history and automatically freeing seats.
  - Home clubs view per-match ticket sales, remaining seats, and active revenue (`LEFT JOIN`, `SUM`, `COALESCE`, `GROUP BY`).

## 3. Technology Stack
- **Backend:** Python 3, Flask (modularized cleanly into `app.py`, `auth_routes.py`, `club_routes.py`, `fan_routes.py`, `db.py`)
- **Database:** MySQL 8.0.16+, `mysql-connector-python`, raw parameterized SQL
- **Authentication:** Flask sessions, Werkzeug `generate_password_hash()` / `check_password_hash()`
- **Frontend:** HTML5, CSS3, Bootstrap 5 (bundled locally for offline demonstration), Jinja2, minimal vanilla JavaScript

## 4. Project Folder Structure
```text
pitchpulse/
├── app.py                     # Flask setup, template filters, error handlers, blueprint registration
├── auth_routes.py             # Login, logout, CSRF token helpers, and role access control
├── club_routes.py             # Club dashboard, Feature 4 (matches/results), Feature 8 (ticket sales)
├── fan_routes.py              # Fan dashboard/feed (Feature 7), matches (Feature 4), booking (Feature 8)
├── db.py                      # MySQL connection and simple fetch_one/fetch_all/execute_write helpers
├── config.example.py          # Example config template (copy to config.py)
├── seed.py                    # Safe demonstration data seeder (requires --reset to overwrite data)
├── requirements.txt           # Minimal Python dependencies
├── README.md                  # Setup, startup, reset, and testing guide
├── VIVA_GUIDE.md              # Detailed DBMS & viva preparation guide
├── .gitignore                 # Excludes config.py, .venv, and caches
├── database/
│   ├── schema.sql             # Non-destructive schema setup (CREATE ... IF NOT EXISTS)
│   ├── reset_db.sql           # Explicit destructive table drop script (use only for intentional reset)
│   └── sample_queries.sql     # Representative standalone SQL queries
├── static/
│   ├── css/
│   │   ├── bootstrap.min.css  # Local Bootstrap 5 CSS (offline-ready)
│   │   └── style.css          # Minimal custom PitchPulse styles
│   └── js/
│       └── bootstrap.bundle.min.js
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── error.html
│   ├── club_dashboard.html
│   ├── fan_dashboard.html
│   ├── create_match.html
│   ├── match_requests.html
│   ├── club_matches.html
│   ├── record_result.html
│   ├── explore_clubs.html
│   ├── followed_clubs.html
│   ├── matches.html
│   ├── book_ticket.html
│   ├── my_bookings.html
│   └── ticket_sales.html
└── tests/
    └── test_pitchpulse.py     # Automated tests (runs strictly on pitchpulse_test database)
```

## 5. First-Time Setup
Ensure **MySQL 8.0.16 or newer** is installed and running locally (required for enforced `CHECK` constraints).

1. **Create and activate a Python virtual environment:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
   *(On Windows PowerShell: `.venv\Scripts\Activate.ps1`)*

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Create your local configuration file:**
   ```bash
   cp config.example.py config.py
   ```
   Edit `config.py` with your local MySQL credentials (`DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME="pitchpulse"`, `TEST_DB_NAME="pitchpulse_test"`, `SECRET_KEY`). `config.py` is listed in `.gitignore`.

4. **Initialize the database tables (non-destructive):**
   ```bash
   mysql -h 127.0.0.1 -P 3306 -u root -p < database/schema.sql
   ```
   *(Omit `-p` if your local MySQL `root` user has no password. `database/schema.sql` uses `CREATE ... IF NOT EXISTS` and will not drop existing tables.)*

5. **Seed initial demonstration data:**
   ```bash
   python seed.py
   ```
   *(If the database already has data, `seed.py` automatically aborts to protect existing records.)*

## 6. Normal Startup (Everyday Use)
Once first-time setup is complete, start the app directly without re-running `schema.sql` or `seed.py`:
```bash
source .venv/bin/activate
python app.py
```
Open **http://127.0.0.1:5000** in your browser. Your existing data in `pitchpulse` is preserved across restarts.

## 7. Intentional Database Reset (Destructive)
Only perform these steps if you **intentionally** want to wipe all existing data in `pitchpulse` and restore fresh demo rows:

- **Option A — Reset rows only (keep existing table structure):**
  ```bash
  python seed.py --reset
  ```
- **Option B — Full table drop and rebuild:**
  ```bash
  mysql -h 127.0.0.1 -P 3306 -u root -p < database/reset_db.sql
  mysql -h 127.0.0.1 -P 3306 -u root -p < database/schema.sql
  python seed.py
  ```

## 8. Running Automated Tests (Isolated `pitchpulse_test` Database)
Automated tests run exclusively against the separate **`pitchpulse_test`** database (`TEST_DB_NAME` in `config.py`). They **never** modify or reset your main `pitchpulse` database:
```bash
python tests/test_pitchpulse.py
```
This verifies all 45 functional scenarios, numeric type boundary validation (`DECIMAL(10,2)` and `INT UNSIGNED`), `seed.py` non-destructive protection, 10-thread simultaneous ticket booking (`SELECT ... FOR UPDATE`), and direct MySQL `CHECK`, `PRIMARY KEY`, and `FOREIGN KEY` constraints.

## 9. Demonstration Login Credentials
All pre-seeded demo accounts share the password: **`password123`**

| Role | Name | Email | Notable Seeded State |
| :--- | :--- | :--- | :--- |
| Club | Barcelona | `barcelona@example.com` | 1 incoming pending request, 1 past match awaiting result, active & cancelled home ticket bookings |
| Club | Real Madrid | `realmadrid@example.com` | Outgoing pending request to Barcelona, limited-seat upcoming home match (3 remaining) |
| Club | Liverpool | `liverpool@example.com` | Sold-out upcoming home match (10/10), completed `0-0` draw |
| Club | Manchester City | `mancity@example.com` | Outgoing pending request to Arsenal |
| Club | Arsenal | `arsenal@example.com` | Incoming pending request from Man City, upcoming home match with `0` bookings |
| Club | Bayern Munich | `bayern@example.com` | Outgoing rejected match request |
| Fan | Dhrubo | `dhrubo@example.com` | Follows Barcelona, Real Madrid, Liverpool (follows **both** clubs in Match #4, proving no duplicate feed entries) |
| Fan | Aisha Rahman | `fan2@example.com` | Follows Arsenal & Man City; has both active and cancelled bookings |
| Fan | Rafiq Islam | `fan3@example.com` | Follows **no** clubs (demonstrates empty fan feed prompt) |

## 10. Suggested Project Demonstration Sequence
1. **Login & Access Control:** Try an invalid password/role, then log in as **Barcelona** (`barcelona@example.com`). Show that visiting `/fan/bookings` returns `403`.
2. **Club Dashboard & Requests:** Show the pending incoming request from Real Madrid on **Match Requests**, accept it, and create a new match request on **Create Match**.
3. **Record Result:** Open **My Matches**, show the 3 sections (Upcoming, Awaiting Results, Completed including a `0-0` draw), and record a score for the awaiting past match.
4. **Club Ticket Sales:** Open **Ticket Sales** and explain how `LEFT JOIN`, `SUM`, `COALESCE`, and `GROUP BY` exclude cancelled bookings (`$600.00` active revenue for Match #4, excluding the 2 cancelled tickets).
5. **Fan Feed & Following:** Log out and log in as **Rafiq Islam** (`fan3@example.com`) to show the empty-feed state, search and follow a club in **Explore Clubs**, then log in as **Dhrubo** (`dhrubo@example.com`) to show Barcelona vs Real Madrid appearing only once in the personalized feed.
6. **Ticket Booking & Cancellation:** Go to **Matches**, notice the **Sold Out** Liverpool vs Man City match, book tickets on Real Madrid vs Bayern Munich, show **My Bookings** (`quantity * unit_price`), cancel a booking, and show remaining seats increasing automatically.

## 11. Manual Testing Checklist
- [ ] Club login, fan login, wrong password, wrong role, logout, unauthorized access (`403` / redirect)
- [ ] Create valid match request; reject same club, past date, negative/overflow/`>2` decimal price, zero/overflow capacity, duplicate pending/accepted match
- [ ] Accept/reject incoming request as away club; block unauthorized club and already-processed requests
- [ ] Record match score as home club after kickoff (including `0-0`); reject negative scores and pre-kickoff results
- [ ] Search clubs (`LIKE`), follow, duplicate follow handled gracefully, unfollow, personalized feed without duplicates, empty feed state
- [ ] Book tickets, reject `0`/negative/overflow/over-capacity/sold-out/past/pending/rejected bookings, cancel own booking, block cancelling another fan's booking, verify availability & active revenue exclude cancelled tickets
