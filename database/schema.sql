-- ============================================================
-- PitchPulse Database Schema (Safe First-Time Initialization)
-- DBMS: MySQL 8.0.16+ (InnoDB, utf8mb4)
-- Tables: CLUB, FAN, `MATCH`, FOLLOWS, TICKET_BOOKING
--
-- This script is non-destructive (uses CREATE ... IF NOT EXISTS).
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
