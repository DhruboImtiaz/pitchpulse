-- ============================================================
-- PitchPulse Destructive Database Reset Script
-- WARNING: Permanently drops all 17 PitchPulse tables and their data!
-- Run ONLY when you intentionally want a clean slate, then re-run:
--   1. database/schema.sql
--   2. python seed.py
-- ============================================================

USE pitchpulse;

-- Child tables dropped strictly before parent tables (respects ON DELETE RESTRICT)
DROP TABLE IF EXISTS ORDER_ITEM;
DROP TABLE IF EXISTS `ORDER`;
DROP TABLE IF EXISTS PRODUCT;
DROP TABLE IF EXISTS TRANSFER_OFFER;
DROP TABLE IF EXISTS SHORTLISTS;
DROP TABLE IF EXISTS PLAYS_IN;
DROP TABLE IF EXISTS AVAILABILITY_RECORD;
DROP TABLE IF EXISTS ATTENDS;
DROP TABLE IF EXISTS TRAINING_SESSION;
DROP TABLE IF EXISTS SALARY_PAYMENT;
DROP TABLE IF EXISTS CONTRACT;
DROP TABLE IF EXISTS PLAYER;
DROP TABLE IF EXISTS TICKET_BOOKING;
DROP TABLE IF EXISTS FOLLOWS;
DROP TABLE IF EXISTS `MATCH`;
DROP TABLE IF EXISTS FAN;
DROP TABLE IF EXISTS CLUB;
