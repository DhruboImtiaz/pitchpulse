-- ============================================================
-- PitchPulse Database Schema (Safe Initialization & Upgrade)
-- DBMS: MySQL 8.0.16+ (InnoDB, utf8mb4)
-- Tables (17 total):
--   Milestone 1: CLUB, FAN, `MATCH`, FOLLOWS, TICKET_BOOKING
--   Milestone 2: PLAYER, CONTRACT, SALARY_PAYMENT, TRAINING_SESSION, ATTENDS
--   Milestone 3: AVAILABILITY_RECORD, PLAYS_IN
--   Milestone 4: SHORTLISTS, TRANSFER_OFFER, PRODUCT, `ORDER`, ORDER_ITEM
--
-- This script is non-destructive (uses CREATE ... IF NOT EXISTS).
-- Running it on an existing database only adds missing tables
-- without modifying or deleting existing tables or rows.
-- To intentionally wipe tables before recreating, run database/reset_db.sql first.
-- ============================================================

CREATE DATABASE IF NOT EXISTS pitchpulse
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE pitchpulse;

-- ------------------------------------------------------------
-- 1. CLUB
-- Stores football clubs that schedule matches and sell tickets.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS CLUB (
    club_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(100) NOT NULL,
    city VARCHAR(100) NOT NULL,
    email VARCHAR(255) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    PRIMARY KEY (club_id),
    UNIQUE KEY uq_club_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 2. FAN
-- Stores fans who follow clubs and book match tickets.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS FAN (
    fan_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(255) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    PRIMARY KEY (fan_id),
    UNIQUE KEY uq_fan_email (email)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 3. `MATCH`
-- Backticks are required because MATCH is a reserved word in MySQL.
-- home_club_id creates the request; away_club_id responds to it.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `MATCH` (
    match_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    match_date DATE NOT NULL,
    kickoff_time TIME NOT NULL,
    venue VARCHAR(150) NOT NULL,
    request_status ENUM('Pending', 'Accepted', 'Rejected') NOT NULL DEFAULT 'Pending',
    home_score TINYINT UNSIGNED DEFAULT NULL,
    away_score TINYINT UNSIGNED DEFAULT NULL,
    ticket_price DECIMAL(10, 2) NOT NULL,
    capacity INT UNSIGNED NOT NULL,
    home_club_id INT UNSIGNED NOT NULL,
    away_club_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (match_id),
    CONSTRAINT fk_match_home_club
        FOREIGN KEY (home_club_id) REFERENCES CLUB(club_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_match_away_club
        FOREIGN KEY (away_club_id) REFERENCES CLUB(club_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_match_different_clubs
        CHECK (home_club_id <> away_club_id),
    CONSTRAINT chk_match_ticket_price
        CHECK (ticket_price >= 0),
    CONSTRAINT chk_match_capacity
        CHECK (capacity > 0),
    CONSTRAINT chk_match_scores_pair
        CHECK (
            (home_score IS NULL AND away_score IS NULL)
            OR (home_score IS NOT NULL AND away_score IS NOT NULL)
        ),
    CONSTRAINT chk_match_scores_require_accepted
        CHECK (home_score IS NULL OR request_status = 'Accepted')
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 4. FOLLOWS
-- Junction table for the Many-to-Many relationship between FAN and CLUB.
-- Composite PK (fan_id, club_id) prevents duplicate follows.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS FOLLOWS (
    fan_id INT UNSIGNED NOT NULL,
    club_id INT UNSIGNED NOT NULL,
    followed_on DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (fan_id, club_id),
    CONSTRAINT fk_follows_fan
        FOREIGN KEY (fan_id) REFERENCES FAN(fan_id)
        ON DELETE CASCADE,
    CONSTRAINT fk_follows_club
        FOREIGN KEY (club_id) REFERENCES CLUB(club_id)
        ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 5. TICKET_BOOKING
-- Stores fan ticket bookings and preserves cancellation history.
-- unit_price snapshots `MATCH`.ticket_price at the time of booking.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS TICKET_BOOKING (
    booking_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    booked_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    quantity INT UNSIGNED NOT NULL,
    unit_price DECIMAL(10, 2) NOT NULL,
    status ENUM('Booked', 'Cancelled') NOT NULL DEFAULT 'Booked',
    cancelled_at DATETIME DEFAULT NULL,
    fan_id INT UNSIGNED NOT NULL,
    match_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (booking_id),
    CONSTRAINT fk_ticket_booking_fan
        FOREIGN KEY (fan_id) REFERENCES FAN(fan_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_ticket_booking_match
        FOREIGN KEY (match_id) REFERENCES `MATCH`(match_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_booking_quantity
        CHECK (quantity > 0),
    CONSTRAINT chk_booking_unit_price
        CHECK (unit_price >= 0),
    CONSTRAINT chk_booking_cancelled_timestamp
        CHECK (
            (status = 'Booked' AND cancelled_at IS NULL)
            OR (status = 'Cancelled' AND cancelled_at IS NOT NULL)
        )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 6. PLAYER
-- Stores individual football players independently of clubs.
-- Age is derived from date_of_birth rather than stored.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS PLAYER (
    player_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(100) NOT NULL,
    date_of_birth DATE NOT NULL,
    position VARCHAR(30) NOT NULL,
    PRIMARY KEY (player_id),
    CONSTRAINT chk_player_position
        CHECK (position IN ('Goalkeeper', 'Defender', 'Midfielder', 'Forward'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 7. CONTRACT
-- Links a PLAYER to a CLUB for an inclusive period [start_date, end_date].
-- Preserves full contract history across clubs, renewals, and endings.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS CONTRACT (
    contract_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    monthly_salary DECIMAL(10, 2) NOT NULL,
    jersey_no TINYINT UNSIGNED NOT NULL,
    status ENUM('Active', 'Ended') NOT NULL DEFAULT 'Active',
    player_id INT UNSIGNED NOT NULL,
    club_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (contract_id),
    CONSTRAINT fk_contract_player
        FOREIGN KEY (player_id) REFERENCES PLAYER(player_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_contract_club
        FOREIGN KEY (club_id) REFERENCES CLUB(club_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_contract_dates
        CHECK (end_date >= start_date),
    CONSTRAINT chk_contract_monthly_salary
        CHECK (monthly_salary > 0),
    CONSTRAINT chk_contract_jersey_no
        CHECK (jersey_no BETWEEN 1 AND 99)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 8. SALARY_PAYMENT
-- Weak entity identified by (contract_id, salary_month).
-- salary_month is always stored as the first day of that calendar month.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS SALARY_PAYMENT (
    contract_id INT UNSIGNED NOT NULL,
    salary_month DATE NOT NULL,
    amount DECIMAL(10, 2) NOT NULL,
    paid_on DATE NOT NULL,
    PRIMARY KEY (contract_id, salary_month),
    CONSTRAINT fk_salary_payment_contract
        FOREIGN KEY (contract_id) REFERENCES CONTRACT(contract_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_salary_payment_first_day
        CHECK (DAYOFMONTH(salary_month) = 1),
    CONSTRAINT chk_salary_payment_amount
        CHECK (amount > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 9. TRAINING_SESSION
-- Stores single-day training sessions scheduled by a club.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS TRAINING_SESSION (
    session_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    session_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    location VARCHAR(150) NOT NULL,
    focus VARCHAR(100) NOT NULL,
    club_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (session_id),
    CONSTRAINT fk_training_session_club
        FOREIGN KEY (club_id) REFERENCES CLUB(club_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_training_session_times
        CHECK (end_time > start_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 10. ATTENDS
-- Junction table resolving Many-to-Many between PLAYER and TRAINING_SESSION.
-- Absence of a row means Unmarked (distinct from Absent).
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ATTENDS (
    player_id INT UNSIGNED NOT NULL,
    session_id INT UNSIGNED NOT NULL,
    attendance_status ENUM('Present', 'Absent', 'Late') NOT NULL,
    PRIMARY KEY (player_id, session_id),
    CONSTRAINT fk_attends_player
        FOREIGN KEY (player_id) REFERENCES PLAYER(player_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_attends_session
        FOREIGN KEY (session_id) REFERENCES TRAINING_SESSION(session_id)
        ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 11. AVAILABILITY_RECORD
-- Stores separate injury and suspension incidents per player.
-- Blocks selection from start_date inclusive until actual_return exclusive.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS AVAILABILITY_RECORD (
    record_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    `type` ENUM('Injury', 'Suspension') NOT NULL,
    description VARCHAR(255) NOT NULL,
    start_date DATE NOT NULL,
    expected_return DATE NOT NULL,
    actual_return DATE NULL DEFAULT NULL,
    player_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (record_id),
    INDEX idx_availability_player_start (player_id, start_date),
    CONSTRAINT fk_availability_player
        FOREIGN KEY (player_id) REFERENCES PLAYER(player_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_availability_description
        CHECK (CHAR_LENGTH(TRIM(description)) > 0),
    CONSTRAINT chk_availability_expected_return
        CHECK (expected_return > start_date),
    CONSTRAINT chk_availability_actual_return
        CHECK (actual_return IS NULL OR actual_return > start_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ------------------------------------------------------------
-- 12. PLAYS_IN
-- Resolves the player-match Many-to-Many relationship (lineup + performance).
-- One player has at most one row per match across both sides.
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS PLAYS_IN (
    player_id INT UNSIGNED NOT NULL,
    match_id INT UNSIGNED NOT NULL,
    side ENUM('Home', 'Away') NOT NULL,
    lineup_role ENUM('Starter', 'Substitute') NOT NULL,
    position_played VARCHAR(30) NOT NULL,
    minutes_played TINYINT UNSIGNED NULL DEFAULT NULL,
    goals TINYINT UNSIGNED NULL DEFAULT NULL,
    assists TINYINT UNSIGNED NULL DEFAULT NULL,
    yellow_cards TINYINT UNSIGNED NULL DEFAULT NULL,
    red_cards TINYINT UNSIGNED NULL DEFAULT NULL,
    PRIMARY KEY (player_id, match_id),
    INDEX idx_plays_in_match_side (match_id, side),
    CONSTRAINT fk_plays_in_player
        FOREIGN KEY (player_id) REFERENCES PLAYER(player_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_plays_in_match
        FOREIGN KEY (match_id) REFERENCES `MATCH`(match_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_plays_in_position
        CHECK (position_played IN ('Goalkeeper', 'Defender', 'Midfielder', 'Forward')),
    CONSTRAINT chk_plays_in_stats_all_or_none
        CHECK (
            (
                minutes_played IS NULL
                AND goals IS NULL
                AND assists IS NULL
                AND yellow_cards IS NULL
                AND red_cards IS NULL
            )
            OR (
                minutes_played IS NOT NULL
                AND goals IS NOT NULL
                AND assists IS NOT NULL
                AND yellow_cards IS NOT NULL
                AND red_cards IS NOT NULL
            )
        ),
    CONSTRAINT chk_plays_in_minutes
        CHECK (minutes_played IS NULL OR minutes_played <= 90),
    CONSTRAINT chk_plays_in_yellow_cards
        CHECK (yellow_cards IS NULL OR yellow_cards <= 2),
    CONSTRAINT chk_plays_in_red_cards
        CHECK (red_cards IS NULL OR red_cards <= 1),
    CONSTRAINT chk_plays_in_zero_minutes
        CHECK (
            minutes_played IS NULL
            OR minutes_played > 0
            OR (goals = 0 AND assists = 0 AND yellow_cards = 0 AND red_cards = 0)
        )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 13. Each club keeps one private scouting note per player.
CREATE TABLE IF NOT EXISTS SHORTLISTS (
    club_id INT UNSIGNED NOT NULL,
    player_id INT UNSIGNED NOT NULL,
    added_on DATE NOT NULL,
    priority ENUM('High', 'Medium', 'Low') NOT NULL DEFAULT 'Medium',
    note VARCHAR(255) NULL,
    trial_date DATE NULL,
    trial_result VARCHAR(255) NULL,
    PRIMARY KEY (club_id, player_id),
    CONSTRAINT fk_shortlists_club
        FOREIGN KEY (club_id) REFERENCES CLUB(club_id) ON DELETE CASCADE,
    CONSTRAINT fk_shortlists_player
        FOREIGN KEY (player_id) REFERENCES PLAYER(player_id) ON DELETE CASCADE,
    CONSTRAINT chk_trial_date CHECK (trial_result IS NULL OR trial_date IS NOT NULL)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 14. Offer decisions do not change a player contract.
CREATE TABLE IF NOT EXISTS TRANSFER_OFFER (
    offer_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    offer_date DATE NOT NULL,
    transfer_fee DECIMAL(12,2) NOT NULL,
    status ENUM('Pending', 'Accepted', 'Rejected') NOT NULL DEFAULT 'Pending',
    responded_on DATE NULL,
    player_id INT UNSIGNED NOT NULL,
    buying_club_id INT UNSIGNED NOT NULL,
    selling_club_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (offer_id),
    CONSTRAINT fk_transfer_player
        FOREIGN KEY (player_id) REFERENCES PLAYER(player_id) ON DELETE RESTRICT,
    CONSTRAINT fk_transfer_buyer
        FOREIGN KEY (buying_club_id) REFERENCES CLUB(club_id) ON DELETE RESTRICT,
    CONSTRAINT fk_transfer_seller
        FOREIGN KEY (selling_club_id) REFERENCES CLUB(club_id) ON DELETE RESTRICT,
    CONSTRAINT chk_transfer_clubs CHECK (buying_club_id <> selling_club_id),
    CONSTRAINT chk_transfer_fee CHECK (transfer_fee >= 0),
    CONSTRAINT chk_offer_response CHECK (
        (status = 'Pending' AND responded_on IS NULL)
        OR (status <> 'Pending' AND responded_on IS NOT NULL AND responded_on >= offer_date)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 15. Each product row holds the stock for a single size.
CREATE TABLE IF NOT EXISTS PRODUCT (
    product_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    name VARCHAR(100) NOT NULL,
    category ENUM('Jersey', 'Scarf', 'Cap', 'Other') NOT NULL,
    size VARCHAR(20) NOT NULL,
    price DECIMAL(10,2) NOT NULL,
    stock_qty INT UNSIGNED NOT NULL,
    club_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (product_id),
    CONSTRAINT fk_product_club
        FOREIGN KEY (club_id) REFERENCES CLUB(club_id) ON DELETE RESTRICT,
    CONSTRAINT chk_product_price CHECK (price > 0),
    CONSTRAINT chk_product_name CHECK (CHAR_LENGTH(TRIM(name)) > 0),
    CONSTRAINT chk_product_size CHECK (CHAR_LENGTH(TRIM(size)) > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 16. The order total is calculated from the item rows.
CREATE TABLE IF NOT EXISTS `ORDER` (
    order_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
    order_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status ENUM('Placed', 'Shipped', 'Delivered') NOT NULL DEFAULT 'Placed',
    fan_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (order_id),
    CONSTRAINT fk_order_fan
        FOREIGN KEY (fan_id) REFERENCES FAN(fan_id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 17. Item numbers restart at 1 within each order.
CREATE TABLE IF NOT EXISTS ORDER_ITEM (
    order_id INT UNSIGNED NOT NULL,
    item_no INT UNSIGNED NOT NULL,
    quantity INT UNSIGNED NOT NULL,
    unit_price DECIMAL(10,2) NOT NULL,
    custom_name VARCHAR(30) NULL,
    custom_number TINYINT UNSIGNED NULL,
    product_id INT UNSIGNED NOT NULL,
    PRIMARY KEY (order_id, item_no),
    CONSTRAINT fk_order_item_order
        FOREIGN KEY (order_id) REFERENCES `ORDER`(order_id) ON DELETE RESTRICT,
    CONSTRAINT fk_order_item_product
        FOREIGN KEY (product_id) REFERENCES PRODUCT(product_id) ON DELETE RESTRICT,
    CONSTRAINT chk_item_no CHECK (item_no > 0),
    CONSTRAINT chk_item_quantity CHECK (quantity > 0),
    CONSTRAINT chk_item_price CHECK (unit_price > 0),
    CONSTRAINT chk_custom_number CHECK (custom_number IS NULL OR custom_number BETWEEN 1 AND 99)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
