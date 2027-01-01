# PitchPulse — DBMS Viva Preparation Guide

For the final two features, open [Scouting and transfers](#p-scouting-and-transfers) and [Merchandise and jersey orders](#q-merchandise-and-jersey-orders).

For features 3 and 5, start with [the club walkthrough](#m-how-availability-and-squad-selection-connect). For features 4, 7 and 8, start with [One match, three features](MATCH_FLOW.md). It connects the HTML forms, Flask routes and MySQL queries in demo order.

---

## A. Database Design Explanation

PitchPulse uses **17 tables**. Sections A–F cover the five used for matches, following and tickets. Sections G–K cover the five used for players, contracts, salary payments, training and attendance. Sections L–O cover the two tables for player availability and match performance. Sections P and Q cover the five tables for scouting, offers, products and orders.

### Table-by-Table Breakdown

#### 1. `CLUB`
- **What it represents:** Registered football clubs that schedule matches and sell match tickets.
- **Why it is required:** Clubs are one of the two core user roles and the parent entity for all matches and follow relationships. Keeping `CLUB` separate from `FAN` preserves our ER diagram and avoids nullable club-only attributes like `city`.
- **Attributes:**
  - `club_id` (`INT UNSIGNED NOT NULL AUTO_INCREMENT`, **PK**): Uniquely identifies each club without relying on mutable club names.
  - `name` (`VARCHAR(100) NOT NULL`): Club name; variable length up to 100 characters.
  - `city` (`VARCHAR(100) NOT NULL`): Club's home city, used for display and fan search.
  - `email` (`VARCHAR(255) NOT NULL UNIQUE`): Login identifier; `UNIQUE` prevents two clubs from sharing the same login email.
  - `password_hash` (`VARCHAR(255) NOT NULL`): Stores the Werkzeug cryptographic hash, never the plaintext password.

#### 2. `FAN`
- **What it represents:** Registered fans who follow clubs and book match tickets.
- **Why it is required:** Fans have different attributes and relationships (following clubs, booking tickets) from clubs.
- **Attributes:**
  - `fan_id` (`INT UNSIGNED NOT NULL AUTO_INCREMENT`, **PK**): Surrogate key uniquely identifying each fan.
  - `name` (`VARCHAR(100) NOT NULL`): Fan's display name.
  - `email` (`VARCHAR(255) NOT NULL UNIQUE`): Unique fan login identifier.
  - `password_hash` (`VARCHAR(255) NOT NULL`): Hashed password.

#### 3. `` `MATCH` ``
*(Backticks are required in every SQL statement because `MATCH` is a MySQL reserved keyword.)*
- **What it represents:** A match request or confirmed fixture between a home club and an away club, including its ticket price, stadium capacity, and final score.
- **Why it is required:** Stores the full match lifecycle (`Pending` → `Accepted`/`Rejected` → completed score) in one normalized table without separate incoming/outgoing request tables.
- **Attributes:**
  - `match_id` (`INT UNSIGNED NOT NULL AUTO_INCREMENT`, **PK**): Uniquely identifies each match.
  - `match_date` (`DATE NOT NULL`): Scheduled calendar date.
  - `kickoff_time` (`TIME NOT NULL`): Scheduled kickoff time of day.
  - `venue` (`VARCHAR(150) NOT NULL`): Stadium or venue name.
  - `request_status` (`ENUM('Pending','Accepted','Rejected') NOT NULL DEFAULT 'Pending'`): Restricts status to the 3 valid states; new requests default to `'Pending'`.
  - `home_score` (`TINYINT UNSIGNED DEFAULT NULL`) & `away_score` (`TINYINT UNSIGNED DEFAULT NULL`): Final goals scored by each club. Both allow `NULL` because an unplayed match has no score yet (`NULL` ≠ `0`, because `0-0` is a real completed draw).
  - `ticket_price` (`DECIMAL(10,2) NOT NULL`): Exact ticket price in currency; `CHECK (ticket_price >= 0)` prevents negative prices.
  - `capacity` (`INT UNSIGNED NOT NULL`): Maximum stadium seats for the match; `CHECK (capacity > 0)` ensures positive capacity.
  - `home_club_id` & `away_club_id` (`INT UNSIGNED NOT NULL`, **FK → `CLUB(club_id)`**): Links the match to its two participating clubs.
- **Table-level `CHECK` constraints:**
  - `chk_match_different_clubs`: `home_club_id <> away_club_id` prevents a club from playing itself.
  - `chk_match_scores_pair`: ensures both scores are `NULL` together or both are `NOT NULL` together (prevents half-recorded scores).
  - `chk_match_scores_require_accepted`: ensures scores can never be stored on a `Pending` or `Rejected` match.

#### 4. `FOLLOWS`
- **What it represents:** Which fans follow which clubs, and when they started following.
- **Why it is required:** Relational databases cannot directly store a Many-to-Many relationship inside `FAN` or `CLUB`, so a junction table is needed.
- **Attributes:**
  - `fan_id` (`INT UNSIGNED NOT NULL`, **FK → `FAN(fan_id)`**)
  - `club_id` (`INT UNSIGNED NOT NULL`, **FK → `CLUB(club_id)`**)
  - `followed_on` (`DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP`): Records when the fan followed the club.
- **Composite Primary Key:** `PRIMARY KEY (fan_id, club_id)` naturally enforces that a fan cannot follow the same club twice without needing an unnecessary `follow_id`.

#### 5. `TICKET_BOOKING`
- **What it represents:** A ticket booking transaction made by a fan for a specific match.
- **Why it is required:** Stores booking quantities, historical pricing, booking timestamps, and cancellation history.
- **Attributes:**
  - `booking_id` (`INT UNSIGNED NOT NULL AUTO_INCREMENT`, **PK**): Uniquely identifies each booking (allowing a fan to book more than once for a match if seats remain).
  - `booked_at` (`DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP`): Exact timestamp when the booking was made.
  - `quantity` (`INT UNSIGNED NOT NULL`, `CHECK (quantity > 0)`): Number of tickets purchased in this booking.
  - `unit_price` (`DECIMAL(10,2) NOT NULL`, `CHECK (unit_price >= 0)`): Snapshot of `` `MATCH`.ticket_price `` at booking time so later price changes do not corrupt historical receipts or revenue.
  - `status` (`ENUM('Booked','Cancelled') NOT NULL DEFAULT 'Booked'`): Tracks whether the booking is active or cancelled.
  - `cancelled_at` (`DATETIME DEFAULT NULL`): `NULL` while `'Booked'`, set to `CURRENT_TIMESTAMP` when `'Cancelled'`.
  - `fan_id` (`INT UNSIGNED NOT NULL`, **FK → `FAN(fan_id)`**) and `match_id` (`INT UNSIGNED NOT NULL`, **FK → `` `MATCH`(match_id) ``**).
- **`CHECK` constraint `chk_booking_cancelled_timestamp`:** Enforces `(status = 'Booked' AND cancelled_at IS NULL) OR (status = 'Cancelled' AND cancelled_at IS NOT NULL)` so data cannot enter an inconsistent state.

---

### Core DBMS Concepts Explained

- **`INT` vs `INT UNSIGNED`:** Standard `INT` ranges from `-2,147,483,648` to `2,147,483,647`. Since IDs, capacities, and ticket quantities can never be negative, `INT UNSIGNED` (`0` to `4,294,967,295`) expresses the domain accurately and doubles positive range.
- **`INT` vs `TINYINT`:** `INT UNSIGNED` uses 4 bytes (up to ~4.29 billion), suitable for IDs and capacities. `TINYINT UNSIGNED` uses only 1 byte (`0` to `255`), which is more than enough for football match scores (`home_score`, `away_score`).
- **`VARCHAR` vs `CHAR`:** `CHAR(N)` always pads strings to fixed length `N`; `VARCHAR(N)` stores only the actual characters plus 1–2 length bytes. Names, cities, emails, and venues vary greatly in length, so `VARCHAR` saves space without padding issues.
- **`DECIMAL` vs `FLOAT`:** `FLOAT` uses binary floating-point approximation and can introduce rounding errors (like `0.1 + 0.2 = 0.30000000000000004`). `DECIMAL(10,2)` stores exact base-10 digits, which is mandatory for money (`ticket_price`, `unit_price`).
- **`DATE` vs `TIME` vs `DATETIME`:** `DATE` stores only `YYYY-MM-DD` (`match_date`), `TIME` stores only `HH:MM:SS` (`kickoff_time`), and `DATETIME` stores both date and time together (`followed_on`, `booked_at`, `cancelled_at`). Separating `match_date` and `kickoff_time` matches the ER diagram and lets us combine them with `TIMESTAMP(match_date, kickoff_time)` when comparing against `NOW()`.
- **`ENUM` vs `VARCHAR`:** `ENUM` restricts a column to a small, fixed list of valid values at the database level (`'Pending'`, `'Accepted'`, `'Rejected'`), preventing typos like `'Accpeted'` that `VARCHAR` would allow.
- **`NULL` vs Zero (`0`):** `NULL` means "unknown / not recorded yet." Zero (`0`) is an actual measured value. In `` `MATCH` ``, `home_score = NULL, away_score = NULL` means the match result has not been recorded yet, whereas `home_score = 0, away_score = 0` means a completed goalless draw.
- **`PRIMARY KEY` vs `UNIQUE`:** A table can have only **one** `PRIMARY KEY`, and its columns can never be `NULL`. A table can have multiple `UNIQUE` constraints (like `email` in `CLUB` and `FAN`) to enforce uniqueness on non-PK candidate keys.
- **Simple vs Composite Primary Key:** `CLUB(club_id)` uses a simple single-column PK. `FOLLOWS(fan_id, club_id)` uses a composite PK made of two columns together so the pair is unique (a fan can follow many clubs and a club can have many fans, but the same pair cannot repeat).
- **`AUTO_INCREMENT`:** Automatically assigns the next sequential integer (`1, 2, 3, ...`) when inserting a new row into surrogate primary keys (`club_id`, `fan_id`, `match_id`, `booking_id`).
- **Foreign Key Referential Integrity:** Guarantees that every `home_club_id`, `away_club_id`, `fan_id`, and `match_id` points to a real row in its parent table. You cannot insert a booking for a non-existent `match_id = 999`.
- **`ON DELETE RESTRICT` vs `ON DELETE CASCADE`:**
  - `ON DELETE RESTRICT` (used on `` `MATCH` `` and `TICKET_BOOKING`) blocks deleting a club, fan, or match that still has match/booking history, protecting financial and historical records.
  - `ON DELETE CASCADE` (used on `FOLLOWS`) automatically removes following rows if a fan or club is deleted, because a "follows" link has no independent meaning without both sides.
- **Stored vs Derived Attributes:**
  - **Derived (calculated in SQL, not stored):** `total_cost = quantity * unit_price`, `booked_tickets = SUM(quantity)`, `remaining_tickets = capacity - SUM(quantity)`, `total_revenue = SUM(quantity * unit_price)`, `follower_count = COUNT(*)`. Calculating them avoids update anomalies (stored counts getting out of sync).
  - **Stored intentionally (`unit_price` in `TICKET_BOOKING`):** Copied at booking time because a club's future ticket price could change, whereas past bookings must preserve the price actually paid.

---

## B. Database Relationships

1. **`CLUB` → `` `MATCH` `` via `home_club_id` (1:N — "Hosts"):** One club can host many matches; every match has exactly one home club.
2. **`CLUB` → `` `MATCH` `` via `away_club_id` (1:N — "Visits"):** One club can visit in many matches; every match has exactly one away club.
   - *Why `` `MATCH` `` references `CLUB` twice:* Every match involves two distinct clubs playing different roles (home vs away). Two separate foreign keys pointing to `CLUB(club_id)` model both roles cleanly in one table.
3. **`FAN` ↔ `CLUB` via `FOLLOWS` (M:N — "Follows"):** One fan can follow many clubs, and one club can be followed by many fans. `FOLLOWS` resolves this Many-to-Many relationship into two 1:N relationships (`FAN 1:N FOLLOWS` and `CLUB 1:N FOLLOWS`) and stores the relationship attribute `followed_on`.
4. **`FAN` → `TICKET_BOOKING` (1:N — "Makes"):** One fan can make many bookings; each booking belongs to one fan.
5. **`` `MATCH` `` → `TICKET_BOOKING` (1:N — "Booked For"):** One match can have many bookings; each booking is for one match.
   - *Why `TICKET_BOOKING` is a separate entity:* A booking has its own lifecycle (`booking_id`, `booked_at`, `quantity`, `unit_price`, `status`, `cancelled_at`), and the same fan can make multiple bookings for the same match over time.
6. **ER-to-Relational Mapping:**
   - Strong entities (`CLUB`, `FAN`, `` `MATCH` ``, `TICKET_BOOKING`) map directly to tables with their own primary keys.
   - 1:N relationships (`Hosts`, `Visits`, `Makes`, `Booked For`) map by placing the `1`-side PK as a foreign key on the `N`-side table (`home_club_id`, `away_club_id`, `fan_id`, `match_id`).
   - The M:N relationship (`Follows`) maps to a new table `FOLLOWS` with the composite key `(fan_id, club_id)`. The timestamp `followed_on` is a non-key attribute.

---

## C. Normalization (1NF, 2NF, 3NF)

Assuming standard single-valued attributes and that each surrogate key uniquely determines all attributes of its entity:

### 1. First Normal Form (1NF)
- **Rule:** Every column holds atomic (indivisible) values, and there are no repeating groups or multi-valued attributes.
- **In PitchPulse:** Every table has a primary key and atomic columns (e.g., we do NOT store a comma-separated list of `followed_club_ids` inside `FAN`; instead each follow is one row in `FOLLOWS`). All five Milestone 1 tables satisfy **1NF**.

### 2. Second Normal Form (2NF)
- **Rule:** Must be in 1NF, and every non-key attribute must depend on the **entire** primary key (no partial dependencies).
- **Single-column PK tables (`CLUB`, `FAN`, `` `MATCH` ``, `TICKET_BOOKING`):** A single-column primary key cannot have partial dependencies, so they automatically satisfy **2NF**.
- **Composite PK table (`FOLLOWS`):** PK is `(fan_id, club_id)`. The only non-key attribute is `followed_on`.
  - Functional dependency: `(fan_id, club_id) → followed_on`.
  - Neither `fan_id` alone nor `club_id` alone determines `followed_on` (the timestamp depends on *which* fan followed *which* club).
  - Therefore, there are no partial dependencies — `FOLLOWS` is in **2NF**.

### 3. Third Normal Form (3NF)
- **Rule:** Must be in 2NF, and no non-key attribute may transitively depend on the primary key through another non-key attribute.
- **Functional dependencies checked:**
  - `CLUB`: `club_id → {name, city, email, password_hash}` and candidate key `email → {club_id, name, city, password_hash}`. No non-key attribute determines another non-key attribute.
  - `FAN`: `fan_id → {name, email, password_hash}` and candidate key `email → {fan_id, name, password_hash}`.
  - `` `MATCH` ``: `match_id → {match_date, kickoff_time, venue, request_status, home_score, away_score, ticket_price, capacity, home_club_id, away_club_id}`. Assuming a club can play at different venues or neutral grounds and ticket price/capacity are chosen per match, `venue` and `capacity` depend on `match_id`, not transitively on `home_club_id`. (Also, we did NOT store club names or derived winner/remaining seats inside `` `MATCH` ``.)
  - `FOLLOWS`: `(fan_id, club_id) → followed_on`. Only one non-key attribute, so transitive dependency is impossible.
  - `TICKET_BOOKING`: `booking_id → {booked_at, quantity, unit_price, status, cancelled_at, fan_id, match_id}`. Because `unit_price` is a historical snapshot at booking time (not dynamically tied to `` `MATCH`.ticket_price `` after booking), `match_id` does NOT functionally determine `TICKET_BOOKING.unit_price`. Also we did NOT store `total_cost` (which would depend on `quantity` and `unit_price`).
- Under these assumptions, the five Milestone 1 tables are in **3NF**.

---

## D. Important SQL Queries Explained

### 1. Joining `CLUB` Twice (`get_club_upcoming_matches` in `club_routes.py`)
```sql
SELECT
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    home.name AS home_club_name,
    away.name AS away_club_name
FROM `MATCH` AS m
JOIN CLUB AS home ON m.home_club_id = home.club_id
JOIN CLUB AS away ON m.away_club_id = away.club_id
WHERE m.request_status = 'Accepted'
  AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
  AND m.home_score IS NULL
  AND m.away_score IS NULL
  AND (m.home_club_id = %s OR m.away_club_id = %s)
ORDER BY m.match_date ASC, m.kickoff_time ASC;
```
- **Why two joins to `CLUB`?** `` `MATCH` `` stores two club IDs (`home_club_id` and `away_club_id`). To display both club names in one row, we join `CLUB` twice using two aliases (`home` and `away`).
- **`TIMESTAMP(m.match_date, m.kickoff_time) > NOW()`:** Combines date and time to check if kickoff is still in the future.
- **`OR` inside parentheses:** Shows matches where the logged-in club is either the home team or the away team.

### 2. Personalized Fan Feed Without Duplicate Rows (`get_fan_matches` in `fan_routes.py`)
```sql
SELECT
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    m.ticket_price, m.capacity,
    home.name AS home_club_name,
    away.name AS away_club_name,
    COALESCE(SUM(tb.quantity), 0) AS booked_tickets,
    m.capacity - COALESCE(SUM(tb.quantity), 0) AS remaining_tickets
FROM `MATCH` AS m
JOIN CLUB AS home ON m.home_club_id = home.club_id
JOIN CLUB AS away ON m.away_club_id = away.club_id
LEFT JOIN TICKET_BOOKING AS tb
    ON m.match_id = tb.match_id AND tb.status = 'Booked'
WHERE m.request_status = 'Accepted'
  AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
  AND m.home_score IS NULL
  AND m.away_score IS NULL
  AND (%s IS NULL OR EXISTS (
      SELECT 1
      FROM FOLLOWS AS f
      WHERE f.fan_id = %s
        AND (f.club_id = m.home_club_id OR f.club_id = m.away_club_id)
  ))
GROUP BY
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    m.ticket_price, m.capacity, home.name, away.name
ORDER BY m.match_date ASC, m.kickoff_time ASC;
```
- The dashboard passes the same fan ID twice. The Matches page passes `(None, None)`, so the first condition allows every qualifying match.
- **Why `EXISTS` instead of `JOIN FOLLOWS`?** If a fan follows **both** Barcelona and Real Madrid, joining `FOLLOWS` directly would produce **2 rows** for Barcelona vs Real Madrid — which would both duplicate the match AND double-count `SUM(tb.quantity)`! `EXISTS` checks whether *at least one* matching row exists in `FOLLOWS`, returning each match **at most once** and keeping `SUM(tb.quantity)` exact.
- **Why `LEFT JOIN TICKET_BOOKING ... ON ... AND tb.status = 'Booked'`?** Putting `tb.status = 'Booked'` in the `ON` clause (not `WHERE`) keeps matches that have zero active bookings, and `COALESCE(SUM(tb.quantity), 0)` converts `NULL` into `0`.

### 3. Club Ticket Sales & Active Revenue (`ticket_sales` in `club_routes.py`)
```sql
SELECT
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    m.ticket_price, m.capacity,
    away.name AS away_club_name,
    COALESCE(SUM(tb.quantity), 0) AS booked_tickets,
    m.capacity - COALESCE(SUM(tb.quantity), 0) AS remaining_tickets,
    COALESCE(SUM(tb.quantity * tb.unit_price), 0.00) AS total_revenue
FROM `MATCH` AS m
JOIN CLUB AS away ON m.away_club_id = away.club_id
LEFT JOIN TICKET_BOOKING AS tb
    ON m.match_id = tb.match_id AND tb.status = 'Booked'
WHERE m.home_club_id = %s
  AND m.request_status = 'Accepted'
GROUP BY
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    m.ticket_price, m.capacity, away.name
ORDER BY m.match_date DESC, m.kickoff_time DESC;
```
- **`LEFT JOIN`:** Ensures accepted home matches with zero bookings still show up with `0` booked and `$0.00` revenue.
- **`tb.status = 'Booked'`:** Automatically excludes cancelled bookings from both ticket counts and revenue.
- **`SUM(tb.quantity * tb.unit_price)`:** Multiplies each booking's quantity by its own historical `unit_price`, then sums per match.
- **`GROUP BY`:** Includes all non-aggregated selected columns so it complies with MySQL's strict `ONLY_FULL_GROUP_BY` mode.

### 4. Search Clubs with Follower Count (`explore_clubs` in `fan_routes.py`)
```sql
SELECT
    c.club_id, c.name, c.city,
    COUNT(f.fan_id) AS follower_count,
    MAX(CASE WHEN f.fan_id = %s THEN 1 ELSE 0 END) AS is_following
FROM CLUB AS c
LEFT JOIN FOLLOWS AS f ON c.club_id = f.club_id
WHERE c.name LIKE %s OR c.city LIKE %s
GROUP BY c.club_id, c.name, c.city
ORDER BY c.name ASC;
```
- The search for Madrid passes `%Madrid%` twice, once for the name and once for the city. An empty search produces `%%` and finds every club.
- `MAX(CASE ...)` returns 1 if any row in that group belongs to the logged-in fan. The template then shows Unfollow.
- **`COUNT(f.fan_id)`:** Counts non-NULL follower rows (returns `0` for clubs with no followers, whereas `COUNT(*)` with `LEFT JOIN` would mistakenly return `1`).

### 5. Safe Booking Transaction (`book_ticket` in `fan_routes.py`)
```sql
-- Step 1: Start transaction (connection.start_transaction())
-- Step 2: Lock the MATCH row so concurrent bookings wait
SELECT match_id, request_status, home_score, ticket_price, capacity,
       (TIMESTAMP(match_date, kickoff_time) > NOW()) AS is_future
FROM `MATCH`
WHERE match_id = %s
FOR UPDATE;

-- Step 3: Count currently active tickets
SELECT COALESCE(SUM(quantity), 0) AS booked_tickets
FROM TICKET_BOOKING
WHERE match_id = %s AND status = 'Booked';

-- Step 4: If booked_tickets + requested_quantity <= capacity, insert and COMMIT;
--         otherwise ROLLBACK.
INSERT INTO TICKET_BOOKING (quantity, unit_price, status, cancelled_at, fan_id, match_id)
VALUES (%s, %s, 'Booked', NULL, %s, %s);
```
- **Why `SELECT ... FOR UPDATE`?** Without a row lock, two fans requesting the last 3 seats at the exact same millisecond could both read `remaining = 3` and both insert a booking, selling 6 seats when only 3 existed. `FOR UPDATE` puts an exclusive InnoDB lock on that `` `MATCH` `` row until `COMMIT` or `ROLLBACK`, forcing the second transaction to wait and then read the updated booked count!

---

## E. Backend Explanation

- **How Flask is organized.** [app.py](app.py) registers five Blueprints, the shared form token, error handlers and formatting filters.
  - [auth_routes.py](auth_routes.py) handles login, logout, session checks and CSRF.
  - [club_routes.py](club_routes.py) handles the club dashboard, match requests, scores and ticket sales.
  - [fan_routes.py](fan_routes.py) handles following, the feed, fixture browsing and bookings.
  - [players_routes.py](players_routes.py) handles registration, contracts and salary payments.
  - [training_routes.py](training_routes.py) handles sessions, attendance and reports.
- **GET and POST.** GET reads and displays information. POST submits a change. Login and logout change the session. Other forms may insert, update or delete database rows. POST forms include a hidden `csrf_token`.
- **HTML Forms → Flask:** When a user clicks submit, the browser sends form fields in `request.form`. Flask reads them with `request.form.get("field_name")`, validates them against business rules and MySQL column limits (`DECIMAL(10,2)` max `99999999.99` with at most 2 decimal places, `INT UNSIGNED` `1..4294967295`, `TINYINT UNSIGNED` `0..255`), and executes parameterized SQL.
- **Flask ↔ MySQL (`db.py`):**
  - `get_db_connection()` creates a MySQL connection using `mysql.connector.connect(...)`.
  - Simple helpers `fetch_one(query, params)`, `fetch_all(query, params)`, and `execute_write(query, params)` remove repetitive `try/finally` cursor/connection closing boilerplate while keeping every raw SQL query visible right inside its route.
  - For multi-step ticket booking, `fan_routes.py` calls `get_db_connection()` directly so the entire `START TRANSACTION` → `SELECT ... FOR UPDATE` → `SUM` check → `INSERT` → `COMMIT`/`ROLLBACK` sequence runs explicitly on one connection.
- **Safe Initialization, Reset, and Testing:**
  - `database/schema.sql` uses `CREATE ... IF NOT EXISTS` so running it never destroys data; destructive drops live separately in `database/reset_db.sql`.
  - `seed.py` refuses to overwrite existing data unless explicitly invoked with `python seed.py --reset`.
  - `tests/test_pitchpulse.py` switches `db.set_database_name(EXPECTED_TEST_DB)` to run exclusively on `pitchpulse_test`, never modifying the main `pitchpulse` database.
- **Dictionary Cursors, `fetchone()`, and `fetchall()`:**
  - `cursor(dictionary=True)` returns rows as Python dicts (e.g., `match["ticket_price"]`) instead of positional tuples (`match[7]`).
  - `fetchone()` returns a single row dict (or `None`), used for login lookups, counts, and single-match details.
  - `fetchall()` returns a list of row dicts, used for tables (matches, clubs, bookings).
- **Sessions, Hashing, and Role Authorization:**
  - Passwords are never stored in plaintext. `seed.py` hashes passwords with `generate_password_hash()`, and `/login` verifies them with `check_password_hash()`.
  - On successful login, Flask stores only `user_id`, `role`, `name`, and `csrf_token` in the signed session cookie.
  - `check_access("club")` / `check_access("fan")` verifies login and role on the server on every protected route, returning a redirect to `/login` if unauthenticated or HTTP `403` if the wrong role.
- **Parameterized SQL & SQL Injection Prevention:** Queries use `%s` placeholders and pass user input as a separate tuple (`cursor.execute(query, (email,))`). MySQL treats the parameters strictly as data values, never as executable SQL syntax.
- **Jinja2 Templates:** All pages inherit from `templates/base.html` (`{% extends "base.html" %}`). Jinja2 displays database values with `{{ ... }}`, loops over lists with `{% for ... %}`, and shows role-specific navigation links with `{% if session.get('role') == 'club' %}`.

### Complete Request-Response Paths

1. **Create Match Request:** Club fills form on `/club/matches/create` → `POST /club/matches/create` → CSRF & server validation (opponent exists, not self, future date/time, price ≥ 0, capacity > 0, no duplicate Pending/Accepted) → `` INSERT INTO `MATCH` (... 'Pending') `` + `COMMIT` → redirect to `/club/requests` with success flash message.
2. **Follow Club:** Fan clicks Follow on `/fan/clubs` → `POST /fan/clubs/<club_id>/follow` → check Fan role & CSRF, check club exists → `INSERT INTO FOLLOWS (fan_id, club_id)` + `COMMIT` (or catch error 1062 duplicate PK) → redirect to `/fan/clubs` showing updated `Following` badge.
3. **Book Tickets:** Fan submits quantity on `/fan/matches/<match_id>/book` → `POST /fan/matches/<match_id>/book` → check Fan role, CSRF, `quantity >= 1` → `START TRANSACTION` → `` SELECT ... FROM `MATCH` FOR UPDATE `` → verify `Accepted` & future kickoff → `SUM(quantity)` of `'Booked'` rows → if insufficient, `ROLLBACK` and flash remaining seats; else `INSERT INTO TICKET_BOOKING` using DB `ticket_price` + `COMMIT` → redirect to `/fan/bookings` showing confirmation.
4. **Cancel Booking:** Fan clicks Cancel on `/fan/bookings` → `POST /fan/bookings/<booking_id>/cancel` → verify Fan role, CSRF, booking exists, `booking.fan_id == session["user_id"]`, status is `'Booked'`, kickoff in future → `UPDATE TICKET_BOOKING SET status = 'Cancelled', cancelled_at = CURRENT_TIMESTAMP` + `COMMIT` → redirect to `/fan/bookings`; seats automatically reappear in availability queries.

---

## F. 32 Potential Viva Questions & Short Answers

1. **Why did you use backticks around `` `MATCH` `` in SQL?**
   Because `MATCH` is a reserved keyword in MySQL (used in full-text search `MATCH() AGAINST()`). Wrapping it in backticks tells MySQL to treat it as a table name.
2. **Why didn't you combine `CLUB` and `FAN` into one `USERS` table?**
   Clubs and fans have different attributes (`city` exists only for clubs) and different foreign-key roles (`MATCH` references `CLUB`, `TICKET_BOOKING` references `FAN`). Keeping them separate matches the ER diagram and avoids `NULL` columns and invalid cross-role foreign keys.
3. **Why does `` `MATCH` `` have two foreign keys pointing to `CLUB`?**
   Every match has two different clubs: a home club (who hosts and creates the request) and an away club (who visits and accepts/rejects). Two FKs (`home_club_id` and `away_club_id`) represent both roles.
4. **How do you prevent a club from playing against itself?**
   Both in Flask validation (`away_club_id == home_club_id`) and at the database level via `CONSTRAINT chk_match_different_clubs CHECK (home_club_id <> away_club_id)`.
5. **Why are `home_score` and `away_score` nullable instead of defaulting to `0`?**
   Because `0-0` is a real completed match score. Using `NULL` clearly distinguishes an unplayed/unrecorded match from a `0-0` draw.
6. **What happens if someone tries to set `home_score = 2` while leaving `away_score = NULL`?**
   MySQL rejects the update with error `3819` due to `chk_match_scores_pair`.
7. **What happens if someone tries to record a score on a `Pending` or `Rejected` match?**
   Both Flask validation and the MySQL constraint `chk_match_scores_require_accepted` reject it.
8. **Why didn't you add an `is_completed` column to `` `MATCH` ``?**
   It would be redundant (derived data). A match is completed if and only if `request_status = 'Accepted'` AND `home_score IS NOT NULL` AND `away_score IS NOT NULL`.
9. **Why didn't you create separate `INCOMING_REQUESTS` and `OUTGOING_REQUESTS` tables?**
   An incoming request for the away club is the exact same row as an outgoing request for the home club. Using `home_club_id`, `away_club_id`, and `request_status` in `` `MATCH` `` eliminates duplication.
10. **Why is `FOLLOWS` needed?**
    `FAN` and `CLUB` have a Many-to-Many relationship. Relational databases resolve M:N relationships using a junction table containing both foreign keys.
11. **Why does `FOLLOWS` use a composite primary key `(fan_id, club_id)` instead of `follow_id`?**
    The pair `(fan_id, club_id)` naturally identifies each follow relationship and automatically prevents a fan from following the same club twice at the database level.
12. **What happens in the database if a fan tries to follow the same club twice?**
    MySQL raises IntegrityError `1062` (Duplicate entry for PRIMARY key), which Flask catches, rolls back, and converts into a friendly info message.
13. **Why do you use `ON DELETE CASCADE` on `FOLLOWS` but `ON DELETE RESTRICT` on `` `MATCH` `` and `TICKET_BOOKING`?**
    A follow relationship has no historical value if a fan or club is deleted (`CASCADE` cleans it up). Match results and ticket bookings are historical/financial records that must not be silently wiped (`RESTRICT` protects them).
14. **Why is `unit_price` stored in `TICKET_BOOKING` when `ticket_price` is already in `` `MATCH` ``?**
    It is a historical price snapshot. If a club changes a match's ticket price later, existing bookings must still show the exact price paid when they were booked.
15. **Why is `total_cost` NOT stored as a column in `TICKET_BOOKING`?**
    Because `total_cost = quantity * unit_price` is purely derived from two columns in the same row. Storing it would violate 3NF (transitive/derived dependency) and risk inconsistency.
16. **Why don't you store a `remaining_tickets` column in `` `MATCH` ``?**
    Storing remaining seats duplicates information already in `TICKET_BOOKING` and can easily get out of sync on bookings or cancellations. Calculating `capacity - COALESCE(SUM(quantity), 0)` is always accurate.
17. **Why do you update `status = 'Cancelled'` instead of deleting cancelled bookings?**
    Keeping cancelled rows preserves the fan's booking history and audit trail, while `WHERE status = 'Booked'` automatically frees those seats and excludes them from revenue.
18. **How does the database enforce consistent `cancelled_at` timestamps?**
    Via `chk_booking_cancelled_timestamp`: `'Booked'` requires `cancelled_at IS NULL`, and `'Cancelled'` requires `cancelled_at IS NOT NULL`.
19. **Why did you use `DECIMAL(10,2)` instead of `FLOAT` for prices?**
    `DECIMAL` performs exact base-10 arithmetic, preventing binary floating-point rounding inaccuracies in monetary calculations.
20. **Why did you use `TINYINT UNSIGNED` for match scores?**
    It takes only 1 byte and allows integers from `0` to `255` — preventing negative scores while saving space compared to a 4-byte `INT`.
21. **Why do you join `CLUB` twice in match queries?**
    Because each match row has two separate foreign keys (`home_club_id` and `away_club_id`) referencing `CLUB`, so we alias `CLUB` as `home` and `away` to retrieve both names in one result row.
22. **How do you prevent duplicate matches in the Fan Feed if a fan follows both clubs in the same match?**
    By filtering matches with `EXISTS (SELECT 1 FROM FOLLOWS WHERE fan_id = %s AND (club_id = m.home_club_id OR club_id = m.away_club_id))`, so each match row is evaluated once regardless of whether one or both clubs are followed.
23. **Why did you use `LEFT JOIN` instead of `INNER JOIN` on `TICKET_BOOKING` in the ticket sales query?**
    With `INNER JOIN`, matches that have zero bookings would disappear from the report. `LEFT JOIN` keeps every accepted home match and lets `COALESCE(SUM(...), 0)` display `0` tickets sold and `$0.00` revenue.
24. **Why is `tb.status = 'Booked'` placed in the `LEFT JOIN ... ON` clause instead of the `WHERE` clause?**
    Putting `tb.status = 'Booked'` in `WHERE` would filter out `NULL` rows produced by `LEFT JOIN`, turning it into an `INNER JOIN` and hiding matches with zero active bookings (or only cancelled bookings).
25. **Why is `COALESCE()` needed around `SUM(tb.quantity)`?**
    When a match has no active bookings, `SUM(tb.quantity)` returns `NULL`, and `capacity - NULL` evaluates to `NULL`. `COALESCE(..., 0)` converts `NULL` to `0` so subtraction works properly.
26. **What is `ONLY_FULL_GROUP_BY` and how do your queries comply with it?**
    MySQL's strict mode requires every non-aggregated column in `SELECT` to appear in `GROUP BY` (or be functionally dependent on it). All our aggregate queries list every non-aggregated selected column in `GROUP BY`.
27. **How do you prevent overbooking when two fans try to book the last tickets at the exact same moment?**
    Inside `book_ticket()`, we start a MySQL transaction and run `` SELECT ... FROM `MATCH` WHERE match_id = %s FOR UPDATE ``. This locks that match row so the second transaction waits until the first commits or rolls back, then reads the updated booked count.
28. **What happens if an error occurs halfway through a booking transaction?**
    The `except` block calls `connection.rollback()`, undoing any partial changes and releasing the row lock, and the `finally` block closes the cursor and connection.
29. **How do parameterized queries prevent SQL injection?**
    User inputs are sent separately from the SQL command string using `%s` placeholders. MySQL binds them strictly as literal values, so input like `' OR '1'='1` cannot alter SQL query logic.
30. **Why shouldn't the login query interpolate the table name from the user's selected role?**
    SQL placeholders (`%s`) only work for values, not table names, so interpolating a user-supplied table name risks SQL injection. Using an explicit `if role == "club": ... else: ...` keeps both queries fixed and safe.
31. **How are passwords protected in PitchPulse?**
    Passwords are salted and hashed using Werkzeug's `generate_password_hash()` before storage in `password_hash`, verified with `check_password_hash()`, and never stored in Flask sessions.
32. **What is CSRF protection and how did you implement it?**
    Cross-Site Request Forgery tricks a logged-in user's browser into sending an unwanted POST request. We store a random token (`secrets.token_hex(16)`) in the user's session, include it as a hidden field in every POST form, and verify it on the server with `secrets.compare_digest()`.


---

# Milestone 2 Addendum — Players, Contracts, Salaries, Training & Attendance

## G. Five New Database Tables, Keys & Functional Dependencies

Milestone 2 adds **5 tables** to `pitchpulse` (10 application tables total), all using `InnoDB`, `utf8mb4`, `utf8mb4_unicode_ci`, and `ON DELETE RESTRICT` to protect financial, contract, and attendance history.

### 1. `PLAYER`
- **Columns:** `player_id INT UNSIGNED AUTO_INCREMENT` (**PK**), `name VARCHAR(100) NOT NULL`, `date_of_birth DATE NOT NULL`, `position VARCHAR(30) NOT NULL`.
- **Constraints:** `chk_player_position CHECK (position IN ('Goalkeeper', 'Defender', 'Midfielder', 'Forward'))`.
- **Why no `club_id`, `monthly_salary`, `jersey_no`, or `age`?** A player's club, salary, and jersey change over time, so they belong in `CONTRACT`. `age` changes every birthday and is derived with `TIMESTAMPDIFF(YEAR, date_of_birth, CURDATE())`.
- **Functional dependency:** `player_id → {name, date_of_birth, position}`.

### 2. `CONTRACT`
- **Columns:** `contract_id INT UNSIGNED AUTO_INCREMENT` (**PK**), `start_date DATE NOT NULL`, `end_date DATE NOT NULL`, `monthly_salary DECIMAL(10,2) NOT NULL`, `jersey_no TINYINT UNSIGNED NOT NULL`, `status ENUM('Active','Ended') NOT NULL DEFAULT 'Active'`, `player_id INT UNSIGNED NOT NULL` (**FK → `PLAYER`**), `club_id INT UNSIGNED NOT NULL` (**FK → `CLUB`**).
- **Constraints:** `chk_contract_dates (end_date >= start_date)`, `chk_contract_monthly_salary (monthly_salary > 0)`, `chk_contract_jersey_no (jersey_no BETWEEN 1 AND 99)`.
- **Derived display states:** `Ended` (`status = 'Ended'`), `Scheduled` (`status = 'Active'` and `start_date > CURDATE()`), `Expired` (`status = 'Active'` and `end_date < CURDATE()`), `Active` (`status = 'Active'` and `start_date <= CURDATE() <= end_date`).
- **Inclusive dates & early closure:** Both `start_date` and `end_date` are inclusive. Ending an in-force contract early sets `status = 'Ended'` and `end_date = CURDATE()`, so today remains its final covered date and a replacement contract or jersey can begin tomorrow.
- **Functional dependency:** `contract_id → {start_date, end_date, monthly_salary, jersey_no, status, player_id, club_id}`.

### 3. `SALARY_PAYMENT` (Weak Entity)
- **Columns:** `contract_id INT UNSIGNED NOT NULL` (**FK → `CONTRACT`**), `salary_month DATE NOT NULL`, `amount DECIMAL(10,2) NOT NULL`, `paid_on DATE NOT NULL`.
- **Composite Primary Key:** `PRIMARY KEY (contract_id, salary_month)` — no separate `payment_id`.
- **Constraints:** `chk_salary_payment_first_day (DAYOFMONTH(salary_month) = 1)`, `chk_salary_payment_amount (amount > 0)`.
- **Functional dependency:** `(contract_id, salary_month) → {amount, paid_on}`.

### 4. `TRAINING_SESSION`
- **Columns:** `session_id INT UNSIGNED AUTO_INCREMENT` (**PK**), `session_date DATE NOT NULL`, `start_time TIME NOT NULL`, `end_time TIME NOT NULL`, `location VARCHAR(150) NOT NULL`, `focus VARCHAR(100) NOT NULL`, `club_id INT UNSIGNED NOT NULL` (**FK → `CLUB`**).
- **Constraints:** `chk_training_session_times (end_time > start_time)`.
- **Functional dependency:** `session_id → {session_date, start_time, end_time, location, focus, club_id}`.

### 5. `ATTENDS` (Many-to-Many Junction Table)
- **Columns:** `player_id INT UNSIGNED NOT NULL` (**FK → `PLAYER`**), `session_id INT UNSIGNED NOT NULL` (**FK → `TRAINING_SESSION`**), `attendance_status ENUM('Present','Absent','Late') NOT NULL`.
- **Composite Primary Key:** `PRIMARY KEY (player_id, session_id)` — guarantees at most one attendance status per player per session; absence of a row means **Unmarked** (never assumed `Absent`).
- **Functional dependency:** `(player_id, session_id) → attendance_status`.

---

## H. ER Mapping, Normalization & MySQL vs. Flask Enforcement

### Relationship Cardinalities & ER Mapping
- `PLAYER (1) — Signs — (N) CONTRACT` and `CLUB (1) — Issues — (N) CONTRACT` → `player_id` and `club_id` placed as FKs in `CONTRACT`.
- `CONTRACT (1) — Pays — (N) SALARY_PAYMENT` (identifying relationship for weak entity) → `contract_id` becomes part of `SALARY_PAYMENT`'s composite PK `(contract_id, salary_month)`.
- `CLUB (1) — Schedules — (N) TRAINING_SESSION` → `club_id` placed as FK in `TRAINING_SESSION`.
- `PLAYER (M) — Attends — (N) TRAINING_SESSION` → junction table `ATTENDS` with composite PK `(player_id, session_id)` and attribute `attendance_status`.

### 1NF, 2NF, 3NF Verification (All 5 New Tables)
- **1NF:** Every column holds atomic values (`PLAYER` has no repeating list of contracts; `TRAINING_SESSION` has no list of attendee IDs).
- **2NF.** Check each non-prime attribute against the whole of every candidate key. The two declared composite primary keys deserve particular attention.
  - `SALARY_PAYMENT(contract_id, salary_month)` identifies one payment. A payment date can vary by month. If every month must always pay the same fixed rate per contract, then `contract_id` alone determines `amount`, a partial dependency. The app copies the agreed amount for history. Treating payments as independent historical amounts requires that they could vary within a contract.
  - `ATTENDS(player_id, session_id)`: `attendance_status` depends on *both* which player and which session.
- **3NF.** For each nontrivial dependency, the determinant must be a superkey or the dependent attribute must belong to a candidate key. If the fixed-rate dependency above holds, the payment table also fails 3NF. Explain this assumption before claiming normalization.

### Enforced by MySQL vs. Enforced in Flask
| Enforced Directly by MySQL | Enforced in Flask (Application Logic & Transactions) |
| :--- | :--- |
| Primary keys & composite PK uniqueness (`SALARY_PAYMENT`, `ATTENDS`) | Non-overlapping contract dates across rows for a player (all clubs) |
| Foreign keys (`ON DELETE RESTRICT`) | Non-overlapping jersey numbers across rows at the same club |
| Valid `position`, `status`, `attendance_status` values (`CHECK` / `ENUM`) | Birth date `< CURDATE()`, future session start time, non-future salary month |
| `end_date >= start_date`, `monthly_salary > 0`, `jersey_no BETWEEN 1 AND 99` | Salary month intersects contract `[start_date, end_date]` & contract started |
| `DAYOFMONTH(salary_month) = 1`, `amount > 0`, `end_time > start_time` | Same-club training session overlap check (`start_time < end AND end_time > start`) |
| Exact `DECIMAL(10,2)` storage | Club ownership scoping (`session["user_id"]`), CSRF, historical roster eligibility, rejecting early attendance |

---

## I. End-to-End Flow Traces (Milestone 2)

### 1. Registering a Player + Initial Contract
`User submits form on /club/players/register` → `POST /club/players/register` (`players_routes.py:register_player`) → checks `check_access("club")`, `is_valid_csrf()`, validates name, `dob < today`, `position`, `end_date >= start_date`, `monthly_salary` (`DECIMAL(10,2)`), `jersey_no` (`1..99`) → opens ONE `get_db_connection()`, runs `connection.start_transaction()`, locks `CLUB` row (`FOR UPDATE`), checks jersey overlap → `INSERT INTO PLAYER`, reads `cursor.lastrowid`, `INSERT INTO CONTRACT` using `session["user_id"]` → `connection.commit()` (or rolls back BOTH on any failure) → flashes success and redirects to `/club/players` showing the new player in the active roster with SQL-calculated age.

### 2. Recording a Monthly Salary Payment
`Club selects month (e.g. 2026-12) on /club/contracts/1/payments` → `POST /club/contracts/1/payments` (`players_routes.py:contract_payments`) → verifies club role, CSRF, ownership (`contract.club_id == session["user_id"]`), uses the salary and dates loaded by `get_owned_contract` on POST, then calls `record_payment`, converts `YYYY-MM` to `YYYY-MM-01`, checks contract started, month not in future, and the month falls between the start and end months inclusive → `INSERT INTO SALARY_PAYMENT (contract_id, salary_month, amount, paid_on)` with `paid_on = date.today()` (catches MySQL error `1062` if already paid) → commits and redirects back to `/club/contracts/1/payments`, displaying the new payment row and updated `COALESCE(SUM(amount), 0.00)` total.

### 3. Recording Training Attendance
`Club picks statuses on /club/training/5/attendance and clicks Save Attendance` → `POST /club/training/5/attendance` (`training_routes.py:session_attendance`) → verifies club role, CSRF, session ownership, and `has_started = 1` → queries historical eligible player IDs (`c.start_date <= ts.session_date AND c.end_date >= ts.session_date`) → validates EVERY `status_<player_id>` field (rejecting the entire batch with zero writes if any player ID is ineligible or status is invalid; skipping blank Unmarked values so saved rows are never erased) → opens ONE transaction and runs `INSERT INTO ATTENDS ... ON DUPLICATE KEY UPDATE attendance_status = %s` for each mark → `connection.commit()` → redirects to `/club/training/5/attendance` showing preselected saved statuses.

---

## J. 18 Milestone 2 Viva Questions & Short Answers

1. **Why does `PLAYER` have no `club_id`, salary, or jersey number?**
   Because a player can sign multiple contracts over their career with different clubs, salaries, and jersey numbers. Keeping those attributes in `CONTRACT` preserves full history without duplicating the player.
2. **Why calculate age from `date_of_birth`?**
   `age` changes every year; storing it would quickly become stale. `TIMESTAMPDIFF(YEAR, date_of_birth, CURDATE())` is always accurate.
3. **Why is `CONTRACT` a separate table?**
   It models the time-bound agreement between a `PLAYER` and a `CLUB` with its own attributes (`start_date`, `end_date`, `monthly_salary`, `jersey_no`, `status`) and supports multiple historical contracts per player.
4. **Why would `UNIQUE(club_id, jersey_no)` block valid historical data?**
   Because once Player A leaves a club, Player B should be able to wear that jersey number in a later non-overlapping contract. A permanent `UNIQUE` constraint would forbid reusing jersey numbers across seasons.
5. **How does an inclusive contract overlap test work?**
   Two inclusive date intervals `[A_start, A_end]` and `[B_start, B_end]` overlap if and only if `A_start <= B_end AND A_end >= B_start`. If Contract A ends today, a replacement starting tomorrow has `A_end < B_start` and does not overlap.
6. **How do we know a contract expired without running a daily update?**
   We derive the display state in SQL from `status` and `CURDATE()`: if `status = 'Active'` and `end_date < CURDATE()`, it is displayed as `Expired` automatically without any scheduled job.
7. **Why is `SALARY_PAYMENT` a weak entity and why is its key composite?**
   A salary payment cannot exist without its parent `CONTRACT` and is uniquely identified by `(contract_id, salary_month)` — guaranteeing at most one payment per contract per calendar month without needing a surrogate `payment_id`.
8. **Why use a `DATE` for `salary_month` and `DECIMAL` for money?**
   Storing `salary_month` as a `DATE` on the 1st of the month (`CHECK (DAYOFMONTH(salary_month) = 1)`) allows proper chronological sorting and date comparisons. `DECIMAL(10,2)` gives exact base-10 arithmetic without floating-point rounding errors.
9. **How does a payment record differ from a contract's monthly salary?**
   `CONTRACT.monthly_salary` is the agreed monthly rate, while `SALARY_PAYMENT.amount` records the actual historical transaction paid on `paid_on`.
10. **Why must player registration and the first contract share a transaction?**
    Because `PLAYER` has no `club_id`. If inserting the initial `CONTRACT` failed (e.g., jersey conflict) without rolling back the `PLAYER` insert, an orphan player unlinked to any club would be left behind.
11. **Why does `ATTENDS` use two foreign keys as its primary key?**
    `(player_id, session_id)` resolves the Many-to-Many relationship between `PLAYER` and `TRAINING_SESSION` and enforces at the database level that each player has at most one attendance mark per session.
12. **How do we identify players eligible on an earlier session date?**
    By joining `TRAINING_SESSION` to `CONTRACT` on `c.club_id = ts.club_id AND c.start_date <= ts.session_date AND c.end_date >= ts.session_date`, so former players who were contracted on that date still appear and later signings are excluded.
13. **Why use `LEFT JOIN` when displaying an attendance sheet?**
    So eligible players who do not yet have a row in `ATTENDS` still appear on the sheet as `Unmarked` instead of disappearing.
14. **What is the difference between `Absent` and `Unmarked`?**
    `Absent` is an explicit row in `ATTENDS` (`attendance_status = 'Absent'`) and reduces attendance percentage. `Unmarked` means no row exists yet (attendance wasn't recorded) and is excluded from the denominator (`marked`).
15. **Why can `COUNT(*)` be misleading after a `LEFT JOIN`?**
    `COUNT(*)` counts every joined row including rows where the right-hand table is `NULL`, turning 0 matching training sessions into `1`. `COUNT(ts.session_id)` ignores `NULL`s and accurately returns `0`.
16. **How does conditional aggregation calculate attendance?**
    `SUM(CASE WHEN a.attendance_status = 'Present' THEN 1 ELSE 0 END)` (and similarly for `'Late'` and `'Absent'`) counts each status in a single `GROUP BY` pass, giving `marked = Present + Late + Absent`, `attended = Present + Late`, `unmarked = eligible - marked`, and `100 * attended / marked`.
17. **How do we prevent one club from modifying another club's data?**
    Every club route calls `check_access("club")`, reads the acting club exclusively from `session["user_id"]` (never from hidden fields), and checks `club_id == session["user_id"]` on every lookup and `WHERE club_id = %s` on writes, returning `403` on cross-club attempts.
18. **Why do two back-to-back sessions pass the overlap check?**
    The session overlap test uses strict inequalities (`existing.start_time < proposed_end AND existing.end_time > proposed_start`). For `09:00–10:30` and `10:30–12:00`, `10:30 > 10:30` is false, so back-to-back sessions are allowed.

---

## K. 3–5 Minute Viva Demo Script (Using Seeded Records)

1. **Login & Dashboard (30s):** Log in as **Barcelona** (`barcelona@example.com` / `password123`). Point out the updated Club Dashboard showing **Contracts Expiring Within 30 Days (`1`)** and **Next Training Session** alongside Milestone 1 match/ticket stats.
2. **Roster, Registration & Contracts (90s):**
   - Open **Players** → show active roster (Ter Stegen `#1`, Pedri `#8`, Yamal `#19`) with SQL-calculated ages, plus **Scheduled & Historical Contracts** (Ronald Araujo `Ended`, Gavi Paez `Scheduled`).
   - Open **Register Player** → briefly try jersey `#1` (shows the conflict check before any insert), then register a new player with a free jersey (e.g. `#21`).
   - Open **Contracts → Expiring Soon (30d)** → show Marc-Andre ter Stegen (`15 days left`), click **Renew** to extend his `end_date`, and note how `contract_id`, salary, and past payments stay intact.
3. **Salary Payments (45s):**
   - Click **Payments** on Ter Stegen's contract → show existing paid month and total (`COALESCE(SUM(amount), 0)`).
   - Record an unpaid eligible month (e.g., last month) → show server-enforced rate & today's `paid_on`. Try submitting the same month again → show duplicate composite-key protection.
4. **Training, Historical Sheet & Attendance Report (90s):**
   - Open **Training** → open the **Attendance Report** first and highlight **Marc-Andre ter Stegen: 5 eligible, 4 marked (2 Present, 1 Late, 1 Absent), 1 Unmarked = `75.00%`** and **Lamine Yamal: `N/A`** (0 marked).
   - Open **Past Session #1 (-14 days)** → point out **Ronald Araujo** (ended 5 days ago) IS on the sheet, while **Lamine Yamal** (joined 3 days ago) is NOT.
   - Open the **Unmarked Past Session (-2 days, Match Preparation)** → point out **Lamine Yamal** IS eligible and Araujo is NOT; mark attendance for the squad, click **Save Attendance**, then edit one mark from `Present` to `Late` to demonstrate upsert without duplicates.
   - Return to **Attendance Report** to show the updated percentages immediately.


---

# Milestone 3 Addendum — Injury & Player Availability (Feature 3) and Squad Selection & Performance (Feature 5)

## L. Two New Database Tables, Constraints & Normalization

Milestone 3 adds **2 tables** (`AVAILABILITY_RECORD` and `PLAYS_IN`), bringing PitchPulse to **12 tables** (`InnoDB`, `utf8mb4`, `utf8mb4_unicode_ci`, `ON DELETE RESTRICT`).

### 1. `AVAILABILITY_RECORD`
- **Columns (exact order):** `record_id` (`INT UNSIGNED AUTO_INCREMENT`, **PK**), `` `type` `` (`ENUM('Injury','Suspension') NOT NULL`), `description` (`VARCHAR(255) NOT NULL`), `start_date` (`DATE NOT NULL`), `expected_return` (`DATE NOT NULL`), `actual_return` (`DATE NULL DEFAULT NULL`), `player_id` (`INT UNSIGNED NOT NULL`, **FK → `PLAYER(player_id) ON DELETE RESTRICT`**).
- **Index:** `idx_availability_player_start (player_id, start_date)` speeds up per-player history and date-based eligibility checks.
- **Database `CHECK` constraints:**
  - `chk_availability_description`: `CHAR_LENGTH(TRIM(description)) > 0` (no blank descriptions).
  - `chk_availability_expected_return`: `expected_return > start_date`.
  - `chk_availability_actual_return`: `actual_return IS NULL OR actual_return > start_date` (allows returning earlier or later than `expected_return`).
- **Functional dependency:** `record_id → {type, description, start_date, expected_return, actual_return, player_id}` (in **3NF**; no `club_id` or stored status flag).

### 2. `PLAYS_IN`
- **Columns (exact order):** `player_id`, `match_id` (composite **PK `(player_id, match_id)`**, FKs → `PLAYER` and `` `MATCH` `` with `ON DELETE RESTRICT`), `side` (`ENUM('Home','Away')`), `lineup_role` (`ENUM('Starter','Substitute')`), `position_played` (`VARCHAR(30)`), and five nullable `TINYINT UNSIGNED` performance fields: `minutes_played`, `goals`, `assists`, `yellow_cards`, `red_cards`.
- **Index:** `idx_plays_in_match_side (match_id, side)` speeds up reading a single club's lineup for a match.
- **Database `CHECK` constraints:**
  - `chk_plays_in_position`: `position_played IN ('Goalkeeper','Defender','Midfielder','Forward')`.
  - `chk_plays_in_stats_all_or_none`: either all five performance columns are `NULL` together (pre-performance) or all five are `NOT NULL` together (recorded).
  - `chk_plays_in_minutes`: `minutes_played <= 90`; `chk_plays_in_yellow_cards`: `yellow_cards <= 2`; `chk_plays_in_red_cards`: `red_cards <= 1`.
  - `chk_plays_in_zero_minutes`: when `minutes_played = 0`, `goals`, `assists`, `yellow_cards`, and `red_cards` must all be `0`.
- **Functional dependency:** `(player_id, match_id) → {side, lineup_role, position_played, minutes_played, goals, assists, yellow_cards, red_cards}` (in **3NF**; no partial or transitive dependencies, no stored club totals).

---

## M. How availability and squad selection connect

Start with [app.py](app.py). It registers the two Blueprints that tell Flask which Python function handles each URL. A GET shows the form. A POST sends the inputs back. Each route checks the user's role, and every form submission needs a valid CSRF token. The club ID comes from `session["user_id"]`.

### 1. Why does an injured player disappear from a squad?

1. In [availability_form.html](templates/availability_form.html), the club enters the type, description, start date and expected return. The player ID is in the URL.
2. Flask sends `POST /club/players/<player_id>/availability/new` to `create_availability()` in [availability_routes.py](availability_routes.py). The route checks the club's current contract. `validate_incident()` checks the form and converts the dates.
3. `save_incident()` locks the player, rechecks the contract and checks for an identical open record. It inserts one row in `AVAILABILITY_RECORD`. The actual return stays `NULL` until the club confirms it.
4. In [selection.py](selection.py), `cleanup_ineligible_future_selections()` finds the player's upcoming accepted matches. It removes that player's saved selections and checks whether any of our lineups lost their last starter.
5. Both changes use one connection. A commit saves them together. A rollback keeps the original squad if the insert or cleanup fails. The browser then opens the player's history after a successful save.

**Try explaining this case.** A player has an injury and a suspension. The availability page uses a `LEFT JOIN` so players without incidents still appear. Python groups two incident rows under one player. Pressing **Mark Returned** sends `POST /club/availability/<record_id>/return` to `mark_returned()`. It sets `actual_return` only on that open record. Closing the injury leaves the suspension in force.

### 2. What happens when I click Save Squad?

Suppose the club selects player 42 as a forward. [match_squad.html](templates/match_squad.html) submits `role_42=Starter` and `position_42=Forward` to `POST /club/matches/<match_id>/squad`.

1. In [squad_routes.py](squad_routes.py), `match_squad()` calls `get_club_match()`. It reads the accepted fixture, identifies our side from the home and away club IDs and locks the match during a save. Kickoff closes editing.
2. `get_selection_roster()` checks contract dates on the match date. Its `NOT EXISTS` condition asks whether any injury or suspension still blocks that player. An estimated return alone cannot clear the player.
3. `validate_squad()` matches the submitted IDs to the roster, checks roles and positions, and counts starters. It rejects an invalid selection before changing the database.
4. `replace_lineup()` deletes only our side's old rows for that match. It inserts one `PLAYS_IN` row per selected player. The five statistics default to `NULL`. If any insert fails, rollback restores the previous lineup.
5. After commit, Flask redirects to the squad page. `get_saved_lineup()` reads the saved choices. After kickoff this is the historical lineup, even if the player later moves clubs.

**Why keep the match and player IDs together?** The same player can play many fixtures. The same fixture has many players. The pair identifies a single selection and prevents a player appearing twice in one fixture.

### 3. Where does a player's goal total come from?

1. After the home club records the score, [match_performance.html](templates/match_performance.html) sends minutes, goals, assists and cards to `POST /club/matches/<match_id>/performance`. For player 42 the goals field is `goals_42`.
2. `match_performance()` loads our saved lineup. `validate_performance()` checks every player and compares the team totals with our side's score. A 0–0 score is a real result. Missing scores are `NULL`.
3. `update_performance()` updates five columns on existing rows using the match ID, player ID and side. It leaves the final score and squad unchanged. One commit saves the whole sheet and the browser reloads the page.
4. Opening [Player Stats](templates/player_stats.html) calls `player_stats()` at `GET /club/player-stats`. `get_player_totals()` joins `PLAYS_IN` to the fixture, filters by side and club, and groups by player ID. `SUM(goals)` adds goals across matches. Only minutes above zero count as an appearance. `compare_players()` picks two entries from the same results.

**Worked example.** Araujo plays 20 minutes for Barcelona and assists once. Later he plays 90 minutes for Madrid and scores once. Barcelona sees 20 minutes, one assist and zero goals. Madrid sees 90 minutes, zero assists and one goal. The match and the player's side tell us which club earned each result.

---

## N. 11 Milestone 3 Viva Questions & Short Answers

1. **Why does one player have many availability records?**
   A player can suffer multiple injuries or suspensions across their career (and even overlapping ones at the same time). Storing one row per incident in `AVAILABILITY_RECORD` preserves complete history without overwriting earlier events.
2. **Why are `expected_return` and `actual_return` separate? Why is `NULL` useful?**
   `expected_return` is the initial medical or disciplinary estimate, while `actual_return` is the real date the player returned (which may be earlier or later). `actual_return IS NULL` cleanly means the incident is still open and continues blocking selection even if `expected_return` has already passed (overdue).
3. **Why does selection check the contract on the match date?**
   Because `PLAYER` has no `club_id`, and a match may be in the future (when a scheduled contract has begun or a current one has expired) or in the past (when a now-ended player still represented the club). Checking `c.start_date <= match_date AND c.end_date >= match_date` handles past, present, and future fixtures accurately.
4. **How does `NOT EXISTS` handle two overlapping incidents?**
   `NOT EXISTS (SELECT 1 FROM AVAILABILITY_RECORD ar WHERE ar.player_id = p.player_id AND ar.start_date <= D AND (ar.actual_return IS NULL OR ar.actual_return > D))` returns `0` (unavailable) if **any** incident blocks date `D`, without multiplying player rows. Closing one incident still leaves the player blocked if a second overlapping incident remains open.
5. **Why is `(player_id, match_id)` the primary key in `PLAYS_IN`?**
   `PLAYS_IN` resolves the Many-to-Many relationship between `PLAYER` and `` `MATCH` ``, and the composite primary key enforces at the database level that a player can appear at most once per match (including preventing the same player from being listed on both sides).
6. **How do we know the player's club for a past match without adding `club_id`?**
   `PLAYS_IN.side` (`'Home'` or `'Away'`) combined with `` `MATCH`.home_club_id `` and `` `MATCH`.away_club_id `` uniquely identifies which club the player represented: `(pi.side = 'Home' AND m.home_club_id = club_id) OR (pi.side = 'Away' AND m.away_club_id = club_id)`.
7. **Why is `position_played` separate from `PLAYER.position`?**
   `PLAYER.position` is the player's usual/primary position, whereas in a specific match a coach may play a Midfielder as a Forward or Defender. Storing `position_played` in `PLAYS_IN` records their actual tactical role in that fixture.
8. **How does the server prevent one club from overwriting the other side?**
   The server ignores any submitted `side` or `club_id`, derives `side` strictly from `session["user_id"]` compared to `home_club_id`/`away_club_id`, and scopes both `DELETE FROM PLAYS_IN WHERE match_id = %s AND side = %s` and `UPDATE PLAYS_IN ... WHERE match_id = %s AND player_id = %s AND side = %s` to that derived side.
9. **Why are `DELETE` and `INSERT` part of one transaction?**
   When replacing a club's upcoming lineup, deleting the old rows and inserting the new rows inside one transaction guarantees atomicity: if any `INSERT` fails (e.g., constraint violation or DB error), `connection.rollback()` restores the previous lineup so the club is never left with an empty or half-saved squad.
10. **What is the difference between an unrecorded row, an unused substitute, and a player who played but scored zero?**
    - **Unrecorded row:** All five performance columns are `NULL` — excluded from player stats (`No recorded stats`).
    - **Unused substitute:** `minutes_played = 0` and `goals = assists = yellow_cards = red_cards = 0` — performance is recorded, but `minutes_played > 0` is false so it does **not** count as an appearance.
    - **Played with zero goals:** `minutes_played > 0` (e.g. `90`) and `goals = 0` — counts as 1 appearance (start or sub appearance) with 90 minutes and 0 goals.
11. **How do `GROUP BY` and `SUM(CASE WHEN ...)` produce the comparison?**
    `GROUP BY pi.player_id` collapses all completed, club-attributed `PLAYS_IN` rows for each player into one summary row. Conditional sums like `SUM(CASE WHEN pi.minutes_played > 0 THEN 1 ELSE 0 END)` count true appearances, starts, and substitute appearances in one pass, while `SUM(pi.goals)` and `SUM(pi.minutes_played)` total the numeric stats.

---

## O. Three-Minute Milestone 3 Demonstration Script (Fresh Seed)

1. **Inspect Injury & Save Upcoming Squad (Barcelona — `barcelona@example.com` / `password123`):**
   - Open **Availability** → show **Lamine Yamal** is `Unavailable` (`Hamstring strain during training`, open injury with `actual_return IS NULL`).
   - Open **My Matches** → click **Squad** on the upcoming **Barcelona vs Real Madrid** fixture → show Yamal in the **Unavailable** section (cannot be selected), and save a small squad with **Marc-Andre ter Stegen** (`Starter`, `Goalkeeper`) and **Pedri Gonzalez** (`Starter`, `Midfielder`).
2. **Mark Returned & Reselect Without Affecting Opponent:**
   - Open **Availability** → click **History** for Lamine Yamal → submit **Mark Returned** with today's date.
   - Reopen **Squad** for the same upcoming Barcelona vs Real Madrid match → select **Lamine Yamal** as a `Substitute` (`Forward`) and save. *(Note that saving Barcelona's `Home` side never alters Real Madrid's `Away` side.)*
3. **Compare Barcelona Players & Enter Real Madrid Performance:**
   - Open **Player Stats** → compare **Pedri Gonzalez** vs **Ronald Araujo** (from the completed Barcelona `2-1` Real Madrid fixture: Pedri has 1 start, 90 min, 2 goals; Araujo has 1 sub appearance, 20 min, 1 assist, 1 yellow).
   - Log out and log in as **Real Madrid** (`realmadrid@example.com` / `password123`) → open **My Matches** → click **Performance** on the completed **Barcelona 2–1 Real Madrid** fixture → enter stats for Courtois (`90, 0, 0, 0, 0`), Bellingham (`90, 1, 0, 1, 0`), and Vinicius (`0, 0, 0, 0, 0` as unused sub) → save, then open **Player Stats** to show updated Madrid totals (Vinicius = 0 appearances) and verify the official `2-1` score was never changed.

---

## P. Scouting and transfers

**Demo.** Log in as Barcelona. Open **Scouting → Search Players**, search for Bellingham and click **Shortlist**. Choose High, enter today's trial date and write “Good passing”. Save and send a $250,000 offer. Log in as Real Madrid and open **Scouting → Transfer Offers**. Reject the first offer. Send a new offer as Barcelona and accept it as Madrid. The first decision stays in the history.

### Follow the requests

Open [scouting_routes.py](scouting_routes.py) alongside [scouting.html](templates/scouting.html), [trial.html](templates/trial.html) and [transfers.html](templates/transfers.html). Each route checks that the user is a club. A POST also checks the form's CSRF token.

| What I click | Route and function | Database work |
|---|---|---|
| Search | `GET /club/scouting` in `scouting()` | Read players and their current clubs. Search by name, position or club using `LIKE`. |
| Save to shortlist | `POST /club/scouting/<player_id>` in `shortlist_player()` | Insert one row or update the existing trial and notes for this club and player. |
| Remove | `POST /club/scouting/<player_id>/remove` in `remove_player()` | Delete only this club's shortlist entry. Existing offers remain. |
| Send offer | `POST /club/scouting/<player_id>/offer` in `send_offer()` | `create_offer()` finds the current seller from the contract and inserts a pending offer. |
| Transfer Offers | `GET /club/transfers` in `transfers()` | Select the offers where the logged-in club is buyer or seller. |
| Accept or Reject | `POST /club/transfers/<offer_id>/respond` in `respond_to_offer()` | Check the seller and current contract. Set the decision and response date for a pending offer. |

**What I would say in the viva**

> My club ID comes from the login session. When I shortlist a player, MySQL uses the club ID and player ID together. If I save a different result later, it updates the same row and keeps the original date. Another club can shortlist the same player independently.

**Why use LEFT JOIN for scouting?** A player without a current contract or a shortlist entry still appears in search. A free agent can be shortlisted. A transfer offer needs a selling club.

**Why join CLUB twice?** A transfer has two different roles. The aliases `buyer` and `seller` give the two names in one result.

**Why lock the contract?** If two requests arrive together for the same player, one waits while the other checks and saves. A club cannot send two pending offers for the same player and seller. After rejection it can send a new offer. Acceptance closes competing pending bids for that contract in the same transaction.

**What changes after acceptance?** Only the offer decisions and response dates. The feature list asks for the clubs' responses. Salary, jersey number and contract dates belong to Feature 1. A pending bid from an ended contract can no longer be accepted.

## Q. Merchandise and jersey orders

**Demo.** In a fresh database, Barcelona already has a medium home jersey at $65 and a scarf at $15.50. On an upgraded database, use **Club Shop → Products** to add them with stock 5 and 10. Log in as a fan, open **Shop**, choose two jerseys with the print NOVA and number 10, and one scarf. Place the order and check **My Orders**.

| Item | Before | Ordered | Remaining | Price at checkout | Line total |
|---|---:|---:|---:|---:|---:|
| Jersey | 5 | 2 | 3 | $65.00 | $130.00 |
| Scarf | 10 | 1 | 9 | $15.50 | $15.50 |

The order total is **$145.50**. Return as Barcelona, change the jersey price to $75 and add two units. The current stock becomes five. The old order still shows $145.50. Open **Club Shop → Club Orders**, mark it shipped and then delivered. The fan sees each change in **My Orders**.

### Follow the requests

Open [shop_routes.py](shop_routes.py) alongside [products.html](templates/products.html), [shop.html](templates/shop.html) and [orders.html](templates/orders.html).

1. `products()` lists the logged-in club's products. On POST it validates the fields and inserts a product. Each size has its own row and stock count. `update_product()` adds new units to the current stock.
2. `shop()` joins each product to its club. The page has one order form per club. A field named `quantity_12` gives the requested quantity for product 12. Jersey printing is optional. One line has one print shared by all units on that line.
3. `place_order()` handles `POST /fan/shop/<club_id>/order`. It gets the fan ID from the session, starts a transaction and reads the club's products with `FOR UPDATE`. `read_items()` validates quantities, stock and jersey details.
4. `save_order()` inserts one row in the order table and reads the new ID using `cursor.lastrowid`. It inserts each item and reduces the matching product's stock. The route commits once. If a database write fails, rollback reverses all the changes.
5. `my_orders()` and `club_orders()` use `get_orders()` to display the same order from the two sides. The fan ID is on the order. The club ID is on the product. The page adds the line subtotals for each order.
6. `advance_order()` checks the club and the current status. The only steps are **Placed → Shipped → Delivered**. An old form cannot advance the status twice. Delivery does not deduct stock again.

**What I would say in the viva**

> One order can contain several products. I store the fan and date once in the order table. Each order item tells me which product, how many units and what price the fan paid. The order ID connects the rows. If there is only one jersey left and two fans try to buy it, the second checkout waits, then sees the updated stock.

**Why use a composite key for ORDER_ITEM?** Item 1 can exist in many orders. The pair `(order_id, item_no)` identifies one particular line. This implements the weak entity in the ER diagram.

**Why use DECIMAL?** Prices and transfer fees need exact decimal values. Product prices use `DECIMAL(10,2)` and larger transfer fees use `DECIMAL(12,2)`. Both permit two fractional digits.

**Why store unit_price but calculate total_amount?** The price paid is a historical fact. The total can always be calculated as `SUM(quantity * unit_price)`. The ER diagram draws it with a dashed oval.

**Why the backticks in SQL?** MySQL uses ORDER and MATCH as keywords. Quoting them preserves the original table names.

**What is deliberately outside the demo?** The app records orders and their progress locally. It does not process payments, contact shipping providers or change player contracts automatically.
