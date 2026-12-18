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
SELECT club_id AS id, name, email, password_hash
FROM CLUB
WHERE email = 'barcelona@example.com';

-- 2. Fan Login Lookup
SELECT fan_id AS id, name, email, password_hash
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
