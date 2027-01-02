-- ============================================================
-- PitchPulse Representative SQL Queries
-- Can be inspected and executed in MySQL Workbench after running
-- database/schema.sql and seed.py.
-- ============================================================

USE pitchpulse;

-- ============================================================
-- SECTION A: READ-ONLY QUERIES (SELECT)
-- Safe to run repeatedly without changing database data.
-- ============================================================

-- 1. Club Login Lookup (explicit table, parameterized in Flask)
SELECT club_id AS id, name, email
FROM CLUB
WHERE email = 'barcelona@example.com';

-- 2. Fan Login Lookup
SELECT fan_id AS id, name, email
FROM FAN
WHERE email = 'dhrubo@example.com';

-- 3. Upcoming Confirmed Matches for a Club (joining CLUB twice with aliases)
-- Sample club_id = 1 (Barcelona)
SELECT
    m.match_id,
    m.match_date,
    m.kickoff_time,
    m.venue,
    m.ticket_price,
    m.capacity,
    home.name AS home_club_name,
    away.name AS away_club_name
FROM `MATCH` AS m
JOIN CLUB AS home ON m.home_club_id = home.club_id
JOIN CLUB AS away ON m.away_club_id = away.club_id
WHERE m.request_status = 'Accepted'
  AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
  AND m.home_score IS NULL
  AND m.away_score IS NULL
  AND (m.home_club_id = 1 OR m.away_club_id = 1)
ORDER BY m.match_date ASC, m.kickoff_time ASC;

-- 4. Past Accepted Matches Awaiting Results for a Club
SELECT
    m.match_id,
    m.match_date,
    m.kickoff_time,
    m.venue,
    home.name AS home_club_name,
    away.name AS away_club_name
FROM `MATCH` AS m
JOIN CLUB AS home ON m.home_club_id = home.club_id
JOIN CLUB AS away ON m.away_club_id = away.club_id
WHERE m.request_status = 'Accepted'
  AND TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()
  AND m.home_score IS NULL
  AND m.away_score IS NULL
  AND (m.home_club_id = 1 OR m.away_club_id = 1)
ORDER BY m.match_date DESC, m.kickoff_time DESC;

-- 5. Completed Matches (including valid 0-0 draws where scores are NOT NULL)
SELECT
    m.match_id,
    m.match_date,
    m.kickoff_time,
    m.venue,
    m.home_score,
    m.away_score,
    home.name AS home_club_name,
    away.name AS away_club_name
FROM `MATCH` AS m
JOIN CLUB AS home ON m.home_club_id = home.club_id
JOIN CLUB AS away ON m.away_club_id = away.club_id
WHERE m.request_status = 'Accepted'
  AND m.home_score IS NOT NULL
  AND m.away_score IS NOT NULL
ORDER BY m.match_date DESC, m.kickoff_time DESC;

-- 6. Incoming Pending Match Requests for a Club (away_club_id = 1 -> Barcelona)
SELECT
    m.match_id,
    m.match_date,
    m.kickoff_time,
    m.venue,
    m.ticket_price,
    m.capacity,
    home.name AS home_club_name
FROM `MATCH` AS m
JOIN CLUB AS home ON m.home_club_id = home.club_id
WHERE m.away_club_id = 1
  AND m.request_status = 'Pending'
ORDER BY m.match_date ASC, m.kickoff_time ASC;

-- 7. Explore Clubs with Search (LIKE), Follower Count (COUNT), and Fan Follow Status
-- Sample fan_id = 1 (Dhrubo), searching for 'Madrid'
SELECT
    c.club_id,
    c.name,
    c.city,
    COUNT(f.fan_id) AS follower_count,
    MAX(CASE WHEN f.fan_id = 1 THEN 1 ELSE 0 END) AS is_following
FROM CLUB AS c
LEFT JOIN FOLLOWS AS f ON c.club_id = f.club_id
WHERE c.name LIKE '%Madrid%' OR c.city LIKE '%Madrid%'
GROUP BY c.club_id, c.name, c.city
ORDER BY c.name ASC;

-- 8. Personalized Fan Feed: Upcoming Fixtures for Followed Clubs
-- Uses EXISTS so a match is never duplicated when the fan follows BOTH clubs
-- (Dhrubo follows both Barcelona and Real Madrid, and Match #4 appears only once).
SELECT
    m.match_id,
    m.match_date,
    m.kickoff_time,
    m.venue,
    m.ticket_price,
    m.capacity,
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
      WHERE f.fan_id = 1
        AND (f.club_id = m.home_club_id OR f.club_id = m.away_club_id)
  )
GROUP BY
    m.match_id, m.match_date, m.kickoff_time, m.venue,
    m.ticket_price, m.capacity, home.name, away.name
ORDER BY m.match_date ASC, m.kickoff_time ASC;

-- 9. Fan Booking History with Calculated Total Cost (quantity * unit_price)
-- Sample fan_id = 1 (Dhrubo)
SELECT
    tb.booking_id,
    tb.booked_at,
    tb.quantity,
    tb.unit_price,
    (tb.quantity * tb.unit_price) AS total_cost,
    tb.status,
    tb.cancelled_at,
    m.match_date,
    m.kickoff_time,
    m.venue,
    home.name AS home_club_name,
    away.name AS away_club_name
FROM TICKET_BOOKING AS tb
JOIN `MATCH` AS m ON tb.match_id = m.match_id
JOIN CLUB AS home ON m.home_club_id = home.club_id
JOIN CLUB AS away ON m.away_club_id = away.club_id
WHERE tb.fan_id = 1
ORDER BY tb.booked_at DESC, tb.booking_id DESC;

-- 10. Club Ticket Sales & Active Revenue Summary (Home Club)
-- LEFT JOIN keeps matches with 0 bookings; tb.status = 'Booked' excludes cancelled bookings.
-- Sample home_club_id = 1 (Barcelona)
SELECT
    m.match_id,
    m.match_date,
    m.venue,
    m.ticket_price,
    m.capacity,
    away.name AS away_club_name,
    COALESCE(SUM(tb.quantity), 0) AS booked_tickets,
    m.capacity - COALESCE(SUM(tb.quantity), 0) AS remaining_tickets,
    COALESCE(SUM(tb.quantity * tb.unit_price), 0.00) AS total_revenue
FROM `MATCH` AS m
JOIN CLUB AS away ON m.away_club_id = away.club_id
LEFT JOIN TICKET_BOOKING AS tb
    ON m.match_id = tb.match_id AND tb.status = 'Booked'
WHERE m.home_club_id = 1
  AND m.request_status = 'Accepted'
GROUP BY
    m.match_id, m.match_date, m.venue,
    m.ticket_price, m.capacity, away.name
ORDER BY m.match_date DESC;


-- ============================================================
-- FEATURE 1: PLAYERS, CONTRACTS, AND SALARY PAYMENTS (READ-ONLY)
-- ============================================================

-- 10a. Current Active Club Roster with Calculated Age (Barcelona: club_id = 1)
SELECT
    p.player_id,
    p.name,
    TIMESTAMPDIFF(YEAR, p.date_of_birth, CURDATE()) AS age,
    p.position,
    c.contract_id,
    c.jersey_no,
    c.start_date,
    c.end_date,
    c.monthly_salary
FROM CONTRACT AS c
JOIN PLAYER AS p ON c.player_id = p.player_id
WHERE c.club_id = 1
  AND c.status = 'Active'
  AND c.start_date <= CURDATE()
  AND c.end_date >= CURDATE()
ORDER BY c.jersey_no ASC, p.name ASC;

-- 10b. Active Contracts Expiring Within 30 Days (today through today + 30 days inclusive)
SELECT
    c.contract_id,
    p.name AS player_name,
    p.position,
    c.jersey_no,
    c.start_date,
    c.end_date,
    DATEDIFF(c.end_date, CURDATE()) AS days_remaining,
    c.monthly_salary
FROM CONTRACT AS c
JOIN PLAYER AS p ON c.player_id = p.player_id
WHERE c.club_id = 1
  AND c.status = 'Active'
  AND c.start_date <= CURDATE()
  AND c.end_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL 30 DAY)
ORDER BY c.end_date ASC, p.name ASC;

-- 10c. Salary Payment History for a Contract (contract_id = 1)
SELECT
    salary_month,
    DATE_FORMAT(salary_month, '%M %Y') AS month_label,
    amount,
    paid_on
FROM SALARY_PAYMENT
WHERE contract_id = 1
ORDER BY salary_month DESC;

-- 10d. Total Paid for a Contract Using COALESCE (returns 0.00 when no payments exist)
SELECT COALESCE(SUM(amount), 0.00) AS total_paid
FROM SALARY_PAYMENT
WHERE contract_id = 1;


-- ============================================================
-- FEATURE 2: TRAINING SESSIONS AND ATTENDANCE (READ-ONLY)
-- ============================================================

-- 10e. Historical Attendance Sheet for a Past Session (session_id = 1, club_id = 1)
-- Uses contract dates covering session_date (not today's roster) and LEFT JOIN ATTENDS.
SELECT
    p.player_id,
    p.name,
    p.position,
    c.jersey_no,
    COALESCE(a.attendance_status, 'Unmarked') AS attendance_status
FROM TRAINING_SESSION AS ts
JOIN CONTRACT AS c
    ON c.club_id = ts.club_id
   AND c.start_date <= ts.session_date
   AND c.end_date >= ts.session_date
JOIN PLAYER AS p ON p.player_id = c.player_id
LEFT JOIN ATTENDS AS a
    ON a.player_id = p.player_id
   AND a.session_id = ts.session_id
WHERE ts.session_id = 1
  AND ts.club_id = 1
ORDER BY c.jersey_no ASC, p.name ASC;

-- 10f. Player Attendance Report for a Club (club_id = 1; excludes future sessions)
-- Counts ts.session_id (not COUNT(*)), computes Present/Late/Absent/Unmarked & percentage with NULLIF.
SELECT
    p.player_id,
    p.name AS player_name,
    p.position,
    COUNT(ts.session_id) AS eligible_sessions,
    COALESCE(SUM(CASE WHEN a.attendance_status IN ('Present', 'Late', 'Absent') THEN 1 ELSE 0 END), 0) AS marked_sessions,
    COALESCE(SUM(CASE WHEN a.attendance_status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
    COALESCE(SUM(CASE WHEN a.attendance_status = 'Late' THEN 1 ELSE 0 END), 0) AS late_count,
    COALESCE(SUM(CASE WHEN a.attendance_status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count,
    COUNT(ts.session_id)
        - COALESCE(SUM(CASE WHEN a.attendance_status IN ('Present', 'Late', 'Absent') THEN 1 ELSE 0 END), 0)
        AS unmarked_count,
    ROUND(
        100.0 * COALESCE(SUM(CASE WHEN a.attendance_status IN ('Present', 'Late') THEN 1 ELSE 0 END), 0)
        / NULLIF(COALESCE(SUM(CASE WHEN a.attendance_status IN ('Present', 'Late', 'Absent') THEN 1 ELSE 0 END), 0), 0),
        2
    ) AS attendance_percentage
FROM PLAYER AS p
JOIN CONTRACT AS c ON c.player_id = p.player_id
LEFT JOIN TRAINING_SESSION AS ts
    ON ts.club_id = c.club_id
   AND ts.session_date >= c.start_date
   AND ts.session_date <= c.end_date
   AND TIMESTAMP(ts.session_date, ts.start_time) <= NOW()
LEFT JOIN ATTENDS AS a
    ON a.player_id = p.player_id
   AND a.session_id = ts.session_id
WHERE c.club_id = 1
GROUP BY p.player_id, p.name, p.position
ORDER BY p.name ASC;


-- ============================================================
-- FEATURE 3: INJURY AND PLAYER AVAILABILITY (READ-ONLY)
-- ============================================================

-- 10g. Player Availability History Scoped to a Club's Contract Periods
-- Sample: player_id = 2 (Pedri Gonzalez), club_id = 1 (Barcelona).
-- EXISTS on CONTRACT ensures a club sees only incidents starting during its own contracts
-- (plus any currently open incident if the club holds an active contract today).
SELECT
    ar.record_id,
    ar.`type`,
    ar.description,
    ar.start_date,
    ar.expected_return,
    ar.actual_return,
    CASE
        WHEN ar.actual_return IS NOT NULL THEN 'Returned'
        WHEN ar.expected_return < CURDATE() THEN 'Overdue'
        ELSE 'Open'
    END AS display_state
FROM AVAILABILITY_RECORD AS ar
WHERE ar.player_id = 2
  AND (
      ar.actual_return IS NULL
      OR EXISTS (
          SELECT 1
          FROM CONTRACT AS c
          WHERE c.player_id = ar.player_id
            AND c.club_id = 1
            AND c.start_date <= ar.start_date
            AND c.end_date >= ar.start_date
      )
  )
ORDER BY ar.start_date DESC, ar.record_id DESC;

-- 10h. Matchday Selection Roster for an Upcoming Fixture Using NOT EXISTS
-- Sample: club_id = 1 (Barcelona) on its next confirmed fixture.
-- JOIN CONTRACT checks inclusive coverage on m.match_date; NOT EXISTS checks AVAILABILITY_RECORD
-- so an open incident (actual_return IS NULL) or overlapping absence blocks selection.
SELECT
    p.player_id,
    p.name,
    p.position,
    c.jersey_no,
    NOT EXISTS (
        SELECT 1
        FROM AVAILABILITY_RECORD AS ar
        WHERE ar.player_id = p.player_id
          AND ar.start_date <= m.match_date
          AND (ar.actual_return IS NULL OR ar.actual_return > m.match_date)
    ) AS is_available
FROM `MATCH` AS m
JOIN CONTRACT AS c
    ON c.club_id = 1
   AND c.start_date <= m.match_date
   AND c.end_date >= m.match_date
JOIN PLAYER AS p
    ON p.player_id = c.player_id
WHERE m.match_id = (
    SELECT upcoming.match_id
    FROM `MATCH` AS upcoming
    WHERE upcoming.request_status = 'Accepted'
      AND (upcoming.home_club_id = 1 OR upcoming.away_club_id = 1)
      AND TIMESTAMP(upcoming.match_date, upcoming.kickoff_time) > NOW()
    ORDER BY upcoming.match_date, upcoming.kickoff_time, upcoming.match_id
    LIMIT 1
)
ORDER BY c.jersey_no ASC, p.name ASC;


-- ============================================================
-- FEATURE 5: SQUAD SELECTION, PERFORMANCE & PLAYER STATS (READ-ONLY)
-- ============================================================

-- 10i. View One Side's Saved Squad & Performance on a Match
-- Sample: match_id = 1 (completed Barcelona 2-1 Real Madrid), side = 'Home' (Barcelona).
-- JOIN PLAYER resolves names without relying on today's current contract roster.
SELECT
    pi.player_id,
    p.name,
    pi.side,
    pi.lineup_role,
    pi.position_played,
    pi.minutes_played,
    pi.goals,
    pi.assists,
    pi.yellow_cards,
    pi.red_cards
FROM PLAYS_IN AS pi
JOIN PLAYER AS p ON p.player_id = pi.player_id
WHERE pi.match_id = 1
  AND pi.side = 'Home'
ORDER BY FIELD(pi.lineup_role, 'Starter', 'Substitute'), p.name ASC;

-- 10j. Compare Two Club-Linked Players' Completed Match Totals
-- Sample: club_id = 1 (Barcelona), comparing Pedri Gonzalez (player_id = 2) and Ronald Araujo (player_id = 4).
-- Parenthesizing the (Home OR Away) club attribution prevents mixing stats earned at another club.
SELECT
    p.player_id,
    p.name,
    p.position,
    COALESCE(SUM(CASE WHEN pi.minutes_played > 0 THEN 1 ELSE 0 END), 0) AS appearances,
    COALESCE(SUM(CASE WHEN pi.minutes_played > 0 AND pi.lineup_role = 'Starter' THEN 1 ELSE 0 END), 0) AS starts,
    COALESCE(SUM(CASE WHEN pi.minutes_played > 0 AND pi.lineup_role = 'Substitute' THEN 1 ELSE 0 END), 0) AS sub_appearances,
    COALESCE(SUM(pi.minutes_played), 0) AS total_minutes,
    COALESCE(SUM(pi.goals), 0) AS total_goals,
    COALESCE(SUM(pi.assists), 0) AS total_assists,
    COALESCE(SUM(pi.yellow_cards), 0) AS total_yellow_cards,
    COALESCE(SUM(pi.red_cards), 0) AS total_red_cards
FROM PLAYER AS p
LEFT JOIN (
    SELECT pi.*
    FROM PLAYS_IN AS pi
    JOIN `MATCH` AS m ON m.match_id = pi.match_id
    WHERE ((pi.side = 'Home' AND m.home_club_id = 1) OR (pi.side = 'Away' AND m.away_club_id = 1))
      AND m.request_status = 'Accepted'
      AND TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()
      AND m.home_score IS NOT NULL
      AND m.away_score IS NOT NULL
      AND pi.minutes_played IS NOT NULL
) AS pi ON pi.player_id = p.player_id
WHERE p.player_id IN (2, 4)
  AND EXISTS (
      SELECT 1
      FROM CONTRACT AS c
      WHERE c.player_id = p.player_id AND c.club_id = 1
  )
GROUP BY p.player_id, p.name, p.position
ORDER BY p.name ASC;


-- Feature 6. Real Madrid's private trial list (club 2 on a fresh seed).
SELECT p.name, s.priority, s.note, s.trial_date, s.trial_result
FROM SHORTLISTS AS s
JOIN PLAYER AS p ON p.player_id = s.player_id
WHERE s.club_id = 2
ORDER BY s.priority, p.name;

-- Two aliases give the buying and selling clubs their own names.
SELECT p.name, buyer.name AS buyer, seller.name AS seller,
       o.transfer_fee, o.offer_date, o.status, o.responded_on
FROM TRANSFER_OFFER AS o
JOIN PLAYER AS p ON p.player_id = o.player_id
JOIN CLUB AS buyer ON buyer.club_id = o.buying_club_id
JOIN CLUB AS seller ON seller.club_id = o.selling_club_id
WHERE o.buying_club_id = 1 OR o.selling_club_id = 1
ORDER BY o.offer_id DESC;

-- Feature 9. Each size has its own stock count.
SELECT c.name AS club, p.name, p.size, p.price, p.stock_qty
FROM PRODUCT AS p
JOIN CLUB AS c ON c.club_id = p.club_id
ORDER BY c.name, p.name, p.size;

-- A fan's order totals use prices saved at checkout.
SELECT o.order_id, o.order_date, o.status, SUM(i.quantity * i.unit_price) AS total_amount
FROM `ORDER` AS o
JOIN ORDER_ITEM AS i ON i.order_id = o.order_id
WHERE o.fan_id = 1
GROUP BY o.order_id, o.order_date, o.status
ORDER BY o.order_id DESC;

-- Club staff see their own products and the requested jersey printing.
SELECT o.order_id, i.item_no, p.name, p.size, i.quantity, i.custom_name, i.custom_number
FROM `ORDER` AS o
JOIN ORDER_ITEM AS i ON i.order_id = o.order_id
JOIN PRODUCT AS p ON p.product_id = i.product_id
WHERE p.club_id = 1
ORDER BY o.order_id DESC, i.item_no;

-- ============================================================
-- SECTION B: DATA-MODIFYING QUERIES (INSERT / UPDATE / DELETE)
-- WARNING: The queries below modify table rows. They are wrapped
-- in comments or transactions so running this file does not
-- unintentionally alter your seeded data.
-- ============================================================

-- 11. Follow a Club (Composite PK prevents duplicate rows)
/*
INSERT INTO FOLLOWS (fan_id, club_id)
VALUES (3, 1);
*/

-- 12. Unfollow a Club
/*
DELETE FROM FOLLOWS
WHERE fan_id = 3 AND club_id = 1;
*/

-- 13. Accept an Incoming Pending Match Request (away_club_id = 1)
/*
UPDATE `MATCH`
SET request_status = 'Accepted'
WHERE match_id = 8
  AND away_club_id = 1
  AND request_status = 'Pending'
  AND TIMESTAMP(match_date, kickoff_time) > NOW();
*/

-- 14. Record Official Match Score (home_club_id = 1, after kickoff)
/*
UPDATE `MATCH`
SET home_score = 2, away_score = 0
WHERE match_id = 3
  AND home_club_id = 1
  AND request_status = 'Accepted'
  AND home_score IS NULL
  AND away_score IS NULL
  AND TIMESTAMP(match_date, kickoff_time) <= NOW();
*/

-- 15. Ticket Booking Transaction with Row-Level Locking (Prevents Overbooking)
/*
START TRANSACTION;

-- Lock the target MATCH row so concurrent bookings wait until this transaction finishes
SELECT match_id, request_status, ticket_price, capacity
FROM `MATCH`
WHERE match_id = 4
FOR UPDATE;

-- Check active booked tickets while holding the lock
SELECT COALESCE(SUM(quantity), 0) AS booked_tickets
FROM TICKET_BOOKING
WHERE match_id = 4 AND status = 'Booked';

-- If booked_tickets + requested_quantity <= capacity, insert booking:
INSERT INTO TICKET_BOOKING (quantity, unit_price, status, cancelled_at, fan_id, match_id)
VALUES (2, 120.00, 'Booked', NULL, 3, 4);

COMMIT;
-- (Or run ROLLBACK; if requested_quantity exceeds remaining capacity.)
*/

-- 16. Cancel an Active Booking (Preserves history instead of deleting)
/*
UPDATE TICKET_BOOKING
SET status = 'Cancelled',
    cancelled_at = CURRENT_TIMESTAMP
WHERE booking_id = 4
  AND fan_id = 1
  AND status = 'Booked';
*/
