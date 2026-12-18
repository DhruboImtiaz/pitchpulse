# PitchPulse — DBMS Viva Preparation Guide

This guide explains the exact database design, SQL queries, and Flask backend implemented in PitchPulse in plain, straightforward English.

---

## A. Database Design Explanation

PitchPulse uses **5 tables** in the `pitchpulse` MySQL database (`InnoDB` engine, `utf8mb4` character set): `CLUB`, `FAN`, `` `MATCH` ``, `FOLLOWS`, and `TICKET_BOOKING`.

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
   - The M:N relationship (`Follows`) maps to a new table `FOLLOWS` whose primary key is the combination of both entity PKs `(fan_id, club_id)` plus its relationship attribute `followed_on`.

---

## C. Normalization (1NF, 2NF, 3NF)

Assuming standard single-valued attributes and that each surrogate key uniquely determines all attributes of its entity:

### 1. First Normal Form (1NF)
- **Rule:** Every column holds atomic (indivisible) values, and there are no repeating groups or multi-valued attributes.
- **In PitchPulse:** Every table has a primary key and atomic columns (e.g., we do NOT store a comma-separated list of `followed_club_ids` inside `FAN`; instead each follow is one row in `FOLLOWS`). All 5 tables satisfy **1NF**.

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
- Under these assumptions, all 5 tables are in **3NF**.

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

### 2. Personalized Fan Feed Without Duplicate Rows (`fan_dashboard` in `fan_routes.py`)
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
  AND EXISTS (
      SELECT 1
      FROM FOLLOWS AS f
      WHERE f.fan_id = %s
        AND (f.club_id = m.home_club_id OR f.club_id = m.away_club_id)
  )
GROUP BY
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    m.ticket_price, m.capacity, home.name, away.name
ORDER BY m.match_date ASC, m.kickoff_time ASC;
```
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
WHERE (%s = '' OR c.name LIKE %s OR c.city LIKE %s)
GROUP BY c.club_id, c.name, c.city
ORDER BY c.name ASC;
```
- **`(%s = '' OR c.name LIKE %s OR c.city LIKE %s)`:** Runs one clean query whether the user entered a search term or left the box empty, using parameterized `%search_text%` to prevent SQL injection.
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

- **How Flask is organized in PitchPulse:** Instead of putting all routes into one giant file, PitchPulse uses standard Flask **Blueprints** across four small Python files:
  - `app.py`: Creates the Flask app, registers template filters (`format_time`, `format_money`, `format_datetime`), error handlers (`404`, `500`), CSRF template variable, and registers the three blueprints.
  - `auth_routes.py`: Login, logout, CSRF helpers (`get_csrf_token`, `is_valid_csrf`), and `check_access(required_role)`.
  - `club_routes.py`: All club routes (dashboard, create match, match requests, accept/reject, club matches, record result, ticket sales).
  - `fan_routes.py`: All fan routes (dashboard/feed, explore clubs, follow/unfollow, followed clubs, all matches, book ticket transaction, my bookings, cancel booking).
- **GET vs POST:** `GET` requests only read/display data (viewing dashboards, searching clubs). `POST` requests modify database state (login, logout, creating/accepting/rejecting matches, recording scores, following/unfollowing, booking/cancelling tickets) and include a hidden `csrf_token`.
- **HTML Forms → Flask:** When a user clicks submit, the browser sends form fields in `request.form`. Flask reads them with `request.form.get("field_name")`, validates them against business rules and MySQL column limits (`DECIMAL(10,2)` max `99999999.99` with at most 2 decimal places, `INT UNSIGNED` `1..4294967295`, `TINYINT UNSIGNED` `0..255`), and executes parameterized SQL.
- **Flask ↔ MySQL (`db.py`):**
  - `get_db_connection()` creates a MySQL connection using `mysql.connector.connect(...)`.
  - Simple helpers `fetch_one(query, params)`, `fetch_all(query, params)`, and `execute_write(query, params)` remove repetitive `try/finally` cursor/connection closing boilerplate while keeping every raw SQL query visible right inside its route.
  - For multi-step ticket booking, `fan_routes.py` calls `get_db_connection()` directly so the entire `START TRANSACTION` → `SELECT ... FOR UPDATE` → `SUM` check → `INSERT` → `COMMIT`/`ROLLBACK` sequence runs explicitly on one connection.
- **Safe Initialization, Reset, and Testing:**
  - `database/schema.sql` uses `CREATE ... IF NOT EXISTS` so running it never destroys data; destructive drops live separately in `database/reset_db.sql`.
  - `seed.py` refuses to overwrite existing data unless explicitly invoked with `python seed.py --reset`.
  - `tests/test_pitchpulse.py` switches `db.set_database_name(config.TEST_DB_NAME)` to run exclusively on `pitchpulse_test`, never modifying the main `pitchpulse` database.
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

1. **Create Match Request:** Club fills form on `/club/matches/create` → `POST /club/matches/create` → CSRF & server validation (opponent exists, not self, future date/time, price ≥ 0, capacity > 0, no duplicate Pending/Accepted) → `INSERT INTO `MATCH` (... 'Pending')` + `COMMIT` → redirect to `/club/requests` with success flash message.
2. **Follow Club:** Fan clicks Follow on `/fan/clubs` → `POST /fan/clubs/<club_id>/follow` → check Fan role & CSRF, check club exists → `INSERT INTO FOLLOWS (fan_id, club_id)` + `COMMIT` (or catch error 1062 duplicate PK) → redirect to `/fan/clubs` showing updated `Following` badge.
3. **Book Tickets:** Fan submits quantity on `/fan/matches/<match_id>/book` → `POST /fan/matches/<match_id>/book` → check Fan role, CSRF, `quantity >= 1` → `START TRANSACTION` → `SELECT ... FROM `MATCH` FOR UPDATE` → verify `Accepted` & future kickoff → `SUM(quantity)` of `'Booked'` rows → if insufficient, `ROLLBACK` and flash remaining seats; else `INSERT INTO TICKET_BOOKING` using DB `ticket_price` + `COMMIT` → redirect to `/fan/bookings` showing confirmation.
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
    Inside `book_ticket()`, we start a MySQL transaction and run `SELECT ... FROM `MATCH` WHERE match_id = %s FOR UPDATE`. This locks that match row so the second transaction waits until the first commits or rolls back, then reads the updated booked count.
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
