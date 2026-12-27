-- ============================================================
-- PitchPulse Database Schema (Safe Initialization & Upgrade)
-- DBMS: MySQL 8.0.16+ (InnoDB, utf8mb4)
-- Tables (10 total):
--   Milestone 1: CLUB, FAN, `MATCH`, FOLLOWS, TICKET_BOOKING
--   Milestone 2: PLAYER, CONTRACT, SALARY_PAYMENT, TRAINING_SESSION, ATTENDS
--
-- This script is non-destructive (uses CREATE ... IF NOT EXISTS).
-- Running it on an existing Milestone 1 database only adds the 5 missing tables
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
