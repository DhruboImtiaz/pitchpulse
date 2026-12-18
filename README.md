# PitchPulse (CSE370 DBMS Project)

PitchPulse is a localhost football-club management and match ticketing web application built with **Flask**, **MySQL 8.0.16+**, and **PyMySQL** using raw, parameterized SQL (no ORM).

## Features Implemented
- **Authentication (Club & Fan roles):** Role-based login, club/fan registration, hashed passwords (`werkzeug.security`), and role + ownership enforcement on every route.
- **Feature 1 — Player Contracts & Salary Payments (Club only):** Global player registry (age 15–45 validation), club contracts with `EXPIRED` display status and filters, overlap-checked contract creation, atomic renewal transaction, contract ending, expiring contracts report, weak-entity salary payment tracking, and a recursive-CTE outstanding payments report.
- **Feature 4 — Match Fixtures & Results (Club + Fan):** Friendly match requests (`PENDING` / `ACCEPTED` / `REJECTED`), incoming request Accept/Reject with affected-row check, home-club score recording/editing, and fan-visible upcoming fixtures (searchable by club name) and match results.
- **Feature 8 — Match Ticket Booking (Club + Fan):** Home-club ticket price/capacity configuration with row-locked capacity floor validation, ticket revenue summary, fan booking transaction (`READ COMMITTED` + `SELECT ... FOR UPDATE`), duplicate-booking protection, and pre-kickoff ticket cancellation.

## Prerequisites
- Python 3.11+
- Running MySQL 8.0.16+ server (required for enforced `CHECK` constraints and stored generated columns)

## Setup Steps

1. **Create and activate a virtual environment, then install dependencies:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   Copy `.env.example` to `.env` and fill in your local MySQL credentials:
   ```bash
   cp .env.example .env
   ```
   Variables:
   - `DB_HOST` (default `127.0.0.1`)
   - `DB_PORT` (default `3306`)
   - `DB_USER` (default `root`)
   - `DB_PASSWORD`
   - `DB_NAME=pitchpulse`
   - `SECRET_KEY`

3. **Create the database schema:**
   ```bash
   mysql -h 127.0.0.1 -P 3306 -u root -p < schema.sql
   ```
   *(Omit `-p` if your local MySQL `root` user has no password.)*

4. **Seed demo data (idempotent):**
   ```bash
   python seed.py
   ```

## Running the App

Start the Flask server on localhost:
```bash
python app.py
```
Then open **http://127.0.0.1:5000** in your browser.

### Demo Accounts (Password for all: `password123`)
- **Clubs:** `dhaka@club.test`, `chattogram@club.test`, `sylhet@club.test`, `khulna@club.test`
- **Fans:** `fan1@pitch.test`, `fan2@pitch.test`, `fan3@pitch.test`

## Running the Concurrency Test

Verify that 10 concurrent threads attempting to book the final seats of a capacity-5 match never overbook:
```bash
python tests/concurrency_test.py
```
