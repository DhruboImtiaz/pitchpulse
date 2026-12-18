-- PitchPulse Database Schema (MySQL 8.0.16+, InnoDB, utf8mb4)
--
-- Design notes:
-- - The player registry is global. A player belongs to a club only through contracts,
--   so contract history is kept (renewals and endings never delete rows).
-- - A club's "squad" = players with an ACTIVE contract at that club.
-- - The generated-column UNIQUE keys enforce "one active contract per player",
--   "unique jersey per club among active contracts", and "one confirmed booking per fan
--   per match" inside the database itself.
-- - Every foreign key uses ON DELETE RESTRICT ON UPDATE RESTRICT (no ON UPDATE CASCADE,
--   because MySQL rejects CHECK constraints and generated columns on columns used in FK
--   cascade actions).

CREATE DATABASE IF NOT EXISTS pitchpulse CHARACTER SET utf8mb4;
USE pitchpulse;

DROP TABLE IF EXISTS ticket_bookings;
DROP TABLE IF EXISTS matches;
DROP TABLE IF EXISTS salary_payments;
DROP TABLE IF EXISTS contracts;
DROP TABLE IF EXISTS players;
DROP TABLE IF EXISTS fans;
DROP TABLE IF EXISTS clubs;

CREATE TABLE clubs (
  club_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(100) NOT NULL,
  city VARCHAR(80) NOT NULL,
  email VARCHAR(120) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  PRIMARY KEY (club_id),
  UNIQUE KEY uq_clubs_name (name),
  UNIQUE KEY uq_clubs_email (email)
) ENGINE=InnoDB;

CREATE TABLE fans (
  fan_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(100) NOT NULL,
  email VARCHAR(120) NOT NULL,
  password_hash VARCHAR(255) NOT NULL,
  PRIMARY KEY (fan_id),
  UNIQUE KEY uq_fans_email (email)
) ENGINE=InnoDB;

CREATE TABLE players (
  player_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  name VARCHAR(100) NOT NULL,
  date_of_birth DATE NOT NULL,
  position ENUM('GK','DF','MF','FW') NOT NULL,
  PRIMARY KEY (player_id)
) ENGINE=InnoDB;

CREATE TABLE contracts (
  contract_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  player_id INT UNSIGNED NOT NULL,
  club_id INT UNSIGNED NOT NULL,
  start_date DATE NOT NULL,
  end_date DATE NOT NULL,
  monthly_salary DECIMAL(10,2) NOT NULL,
  jersey_no TINYINT UNSIGNED NOT NULL,
  status ENUM('ACTIVE','ENDED') NOT NULL DEFAULT 'ACTIVE',
  active_player_key INT UNSIGNED GENERATED ALWAYS AS (IF(status='ACTIVE', player_id, NULL)) STORED,
  active_jersey_key VARCHAR(20) GENERATED ALWAYS AS (IF(status='ACTIVE', CONCAT(club_id,'-',jersey_no), NULL)) STORED,
  PRIMARY KEY (contract_id),
  UNIQUE KEY uq_contract_one_active_per_player (active_player_key),
  UNIQUE KEY uq_contract_jersey_per_club (active_jersey_key),
  KEY idx_contract_club_status_end (club_id, status, end_date),
  CONSTRAINT fk_contract_player FOREIGN KEY (player_id) REFERENCES players(player_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_contract_club FOREIGN KEY (club_id) REFERENCES clubs(club_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_contract_dates CHECK (end_date > start_date),
  CONSTRAINT chk_contract_salary CHECK (monthly_salary > 0),
  CONSTRAINT chk_contract_jersey CHECK (jersey_no BETWEEN 1 AND 99)
) ENGINE=InnoDB;

CREATE TABLE salary_payments (   -- weak entity: PK = owner key + partial key
  contract_id INT UNSIGNED NOT NULL,
  salary_month DATE NOT NULL,    -- always the FIRST day of the month
  amount DECIMAL(10,2) NOT NULL,
  paid_on DATE NOT NULL,
  PRIMARY KEY (contract_id, salary_month),
  CONSTRAINT fk_payment_contract FOREIGN KEY (contract_id) REFERENCES contracts(contract_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_payment_month CHECK (DAY(salary_month) = 1),
  CONSTRAINT chk_payment_amount CHECK (amount > 0)
) ENGINE=InnoDB;

CREATE TABLE matches (           -- "match"/"order" are reserved words, so plural table names
  match_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  home_club_id INT UNSIGNED NOT NULL,
  away_club_id INT UNSIGNED NOT NULL,
  match_date DATE NOT NULL,
  kickoff_time TIME NOT NULL,
  venue VARCHAR(120) NOT NULL,
  request_status ENUM('PENDING','ACCEPTED','REJECTED') NOT NULL DEFAULT 'PENDING',
  home_score TINYINT UNSIGNED NULL,
  away_score TINYINT UNSIGNED NULL,
  ticket_price DECIMAL(8,2) NOT NULL DEFAULT 0.00,
  capacity INT UNSIGNED NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (match_id),
  UNIQUE KEY uq_match_fixture (home_club_id, away_club_id, match_date),
  KEY idx_match_date (match_date),
  CONSTRAINT fk_match_home FOREIGN KEY (home_club_id) REFERENCES clubs(club_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_match_away FOREIGN KEY (away_club_id) REFERENCES clubs(club_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_match_two_clubs CHECK (home_club_id <> away_club_id),
  CONSTRAINT chk_match_scores_together CHECK ((home_score IS NULL AND away_score IS NULL) OR (home_score IS NOT NULL AND away_score IS NOT NULL)),
  CONSTRAINT chk_match_score_needs_accept CHECK (home_score IS NULL OR request_status = 'ACCEPTED'),
  CONSTRAINT chk_match_price CHECK (ticket_price >= 0)
) ENGINE=InnoDB;

CREATE TABLE ticket_bookings (
  booking_id INT UNSIGNED NOT NULL AUTO_INCREMENT,
  fan_id INT UNSIGNED NOT NULL,
  match_id INT UNSIGNED NOT NULL,
  quantity TINYINT UNSIGNED NOT NULL,
  unit_price DECIMAL(8,2) NOT NULL,          -- snapshot of matches.ticket_price at booking time
  status ENUM('CONFIRMED','CANCELLED') NOT NULL DEFAULT 'CONFIRMED',
  booked_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  cancelled_at DATETIME NULL,
  active_booking_key VARCHAR(25) GENERATED ALWAYS AS (IF(status='CONFIRMED', CONCAT(fan_id,'-',match_id), NULL)) STORED,
  PRIMARY KEY (booking_id),
  UNIQUE KEY uq_one_active_booking_per_fan_match (active_booking_key),
  KEY idx_booking_match_status (match_id, status),
  CONSTRAINT fk_booking_fan FOREIGN KEY (fan_id) REFERENCES fans(fan_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_booking_match FOREIGN KEY (match_id) REFERENCES matches(match_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_booking_qty CHECK (quantity BETWEEN 1 AND 6),
  CONSTRAINT chk_booking_cancel CHECK ((status = 'CANCELLED') = (cancelled_at IS NOT NULL))
) ENGINE=InnoDB;
