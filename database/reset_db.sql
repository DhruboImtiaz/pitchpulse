-- ============================================================
-- PitchPulse Destructive Database Reset Script
-- WARNING: Permanently drops all PitchPulse tables and their data!
-- Run ONLY when you intentionally want a clean slate, then re-run:
--   1. database/schema.sql
--   2. python seed.py
-- ============================================================

USE pitchpulse;

DROP TABLE IF EXISTS TICKET_BOOKING;
DROP TABLE IF EXISTS FOLLOWS;
DROP TABLE IF EXISTS `MATCH`;
DROP TABLE IF EXISTS FAN;
DROP TABLE IF EXISTS CLUB;
