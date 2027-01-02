# PitchPulse

PitchPulse is a local football management app for clubs and fans. Clubs manage their squad, fixtures and shop. Fans follow clubs, book tickets and order merchandise.

Flask handles requests, Jinja renders HTML and MySQL stores the data. The Bootstrap files are bundled in `static/` so the interface works offline.

## Getting started

Use Python 3 and a running MySQL server (8.0.16 or later). Run the following commands from the project directory on macOS or Linux.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp config.example.py config.py
```

Edit `config.py` with your local MySQL credentials and a private Flask secret key. Keep the database names `pitchpulse` and `pitchpulse_test`. Use the same host, port and MySQL account in the command below. The account needs permission to create the databases.

For a **new installation**, create the tables and load the sample data once.

```bash
mysql -h 127.0.0.1 -P 3306 -u root -p < database/schema.sql
python seed.py
python app.py
```

Open [PitchPulse on localhost](http://127.0.0.1:5000). To start it again, activate the environment and run `python app.py`.

For an **existing installation**, keep your local `config.py`. Back up the database and apply [schema.sql](database/schema.sql) with the same MySQL command. This creates missing tables and leaves existing rows and table definitions unchanged. Run `SHOW TABLES FROM pitchpulse;` to verify all 17 tables. The app also checks for missing tables at startup.

The normal seed command refuses to overwrite existing data. Both `python seed.py --reset` and [reset_db.sql](database/reset_db.sql) **delete data**. Use them only for a disposable installation.

## Sample accounts

Select the matching role on the login page. The sample password is `password123` for the accounts below.

| Role | Email | What to try |
| --- | --- | --- |
| Club | barcelona@example.com | View the squad, respond to an offer or ship a fan's order |
| Club | realmadrid@example.com | Open the shortlist and review an outgoing offer |
| Fan | dhrubo@example.com | Browse the personal feed, bookings and a customized jersey order |
| Fan | fan3@example.com | Follow a club to populate the empty feed |

Sample dates are relative to the day the database was seeded. For a new fixture, log in as the home club and send a match request for a future date. Accept it as the away club. A fan can then book tickets, and the home club can see the sale under **Ticket Sales**. Cancelling before kickoff releases the seats.

## Features

| # | Main actions | Flask routes |
| --- | --- | --- |
| 1 | Register players, manage contracts and record monthly salaries | [Players](players_routes.py) |
| 2 | Schedule training, mark attendance and view reports | [Training](training_routes.py) |
| 3 | Track injuries, suspensions and returns when selecting players | [Availability](availability_routes.py) and [Selection](selection.py) |
| 4 | Send and answer match requests, publish results and view fixtures | [Club](club_routes.py) and [Fan](fan_routes.py) |
| 5 | Select starters and substitutes, record performance and compare players | [Squad](squad_routes.py) |
| 6 | Search players, shortlist candidates, record trials and respond to transfer offers | [Scouting](scouting_routes.py) |
| 7 | Follow or unfollow clubs and view a personalized feed | [Fan](fan_routes.py) |
| 8 | Set ticket prices and capacity, book or cancel tickets and track sales | [Club](club_routes.py) and [Fan](fan_routes.py) |
| 9 | Manage stock, customize jerseys, place orders and track delivery | [Shop](shop_routes.py) |

Accepting an offer records the clubs' decision. Contract changes are handled separately. Each merchandise order belongs to one club and can contain multiple items.

## Database and tests

[app.py](app.py) registers the Flask routes. [auth_routes.py](auth_routes.py) manages login, sessions and role checks. The routes use parameterized SQL with [db.py](db.py) and pass results to [templates](templates/).

The schema has **17 InnoDB tables and 24 foreign keys**. For example, `FOLLOWS` uses the fan and club IDs together as its primary key. `TICKET_BOOKING` stores the price at booking time. Available seats are calculated from capacity and active bookings. Each `ORDER_ITEM` belongs to one order and references one product.

[Sample SQL](database/sample_queries.sql) includes read-only examples for all nine features. The write examples are commented out.

Run the integration tests with the virtual environment active.

```bash
python tests/test_pitchpulse.py
```

The suite rebuilds the separate `pitchpulse_test` database. It checks the schema, permissions, forms, business rules and concurrent bookings.
