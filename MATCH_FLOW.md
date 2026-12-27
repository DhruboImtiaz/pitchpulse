# One match, three features

A club proposes a match. The opponent accepts. A fan follows a club, sees the fixture and books two seats. The same `match_id` connects all three features.

## Start with the Follow button

Read this path first. The other forms use the same pattern.

1. Open [explore_clubs.html](templates/explore_clubs.html) and find `fan.follow_club`. Jinja turns `url_for('fan.follow_club', club_id=club.club_id)` into a URL such as `/fan/clubs/1/follow`.
2. The button submits a **POST** to that URL. Flask passes the integer `1` to [follow_club(club_id)](fan_routes.py). The `fan` prefix identifies the Blueprint registered in [app.py](app.py).
3. [check_access("fan")](auth_routes.py) checks the role. The CSRF check verifies the form token. The route reads the acting fan's ID from the logged-in session and looks up the club using the ID in the URL.
4. If fan 3 follows club 1, the two parameters below are `(3, 1)`. **The URL identifies the club. The session identifies the fan.**

```python
execute_write("INSERT INTO FOLLOWS (fan_id, club_id) VALUES (%s, %s)", (fan_id, club_id))
```

5. [execute_write](db.py) sends SQL and the parameter values to MySQL, commits the change and closes the connection. The composite primary key prevents a second copy of the same pair. The route catches a duplicate and shows a friendly message.
6. Flask redirects to `/fan/clubs`. The browser makes a new **GET**. The query reads the updated data and Jinja shows **Unfollow** for that club. The browser never connects to MySQL.

**Read helpers.** `fetch_one` returns a dictionary or `None`. `fetch_all` returns a list of dictionaries. A single write returns the number of affected rows. A transaction like booking needs to keep one connection open across several statements.

## Feature 4 · Match fixtures and results

Open [club_routes.py](club_routes.py). Search for the function names in this table.

| Where to click | Flask function | What happens in MySQL |
|---|---|---|
| [Create Match](templates/create_match.html) | `create_match` calls `validate_match` on POST | Read opponents. Insert one pending match using the logged-in club as the home club. |
| [Match Requests](templates/match_requests.html) | `match_requests` | The same row is outgoing for the home club and incoming for the away club. |
| Accept or Reject | `accept_match_request` or `reject_match_request` calls `handle_match_decision` | Update only a pending request whose away club matches the session. An expired request cannot be accepted. |
| [My Matches](templates/club_matches.html) | `club_matches` | Use kickoff time and the scores to separate upcoming matches, matches awaiting results and completed matches. |
| [Record Result](templates/record_result.html) | `record_result` | Only the home club can update both scores after kickoff for an accepted, unscored match. |

**Why join CLUB twice?** A match stores two IDs. The aliases `home` and `away` let the query retrieve both names from the same table. A club's name is stored once.

**Why check the status again in UPDATE?** Another tab may have responded after the page was loaded. If the row is no longer pending, zero rows change.

**Why NULL?** Two missing scores mean no result has been entered. Two zeros mean the match finished in a draw.

## Feature 7 · Following and the fan feed

Open [fan_routes.py](fan_routes.py). Start with `explore_clubs`, `follow_club`, `unfollow_club` and `followed_clubs`. A search uses GET and `request.args`. Follow and Unfollow use POST and insert or delete a single pair.

Compare these two calls to `get_fan_matches`.

| Page | Call | Which fixtures appear? |
|---|---|---|
| [Matches](templates/matches.html) | `get_fan_matches()` | All accepted upcoming fixtures and recorded results. |
| [Fan dashboard](templates/fan_dashboard.html) | `get_fan_matches(fan_id)` | Only fixtures and results where the fan follows either team. |

**Why EXISTS?** Imagine a fan follows Barcelona and Madrid. There are two follow rows but one match. `EXISTS` answers “Does at least one team match?” once per fixture. Joining both follow rows directly to the bookings could count the seats twice.

**Can a fan book without following?** Yes. Following changes which matches appear in the personal feed. Fans can also book from the full Matches page.

## Feature 8 · Ticket booking

In [fan_routes.py](fan_routes.py), find `book_ticket`. GET calls `show_booking_form` to display [the booking page](templates/book_ticket.html). POST reads `quantity` from `request.form`. The displayed total is an estimate. MySQL supplies the actual price.

1. Start a transaction. `SELECT ... FOR UPDATE` locks the selected match row. A second booking for that fixture waits.
2. Add the quantities of bookings with status `Booked`. Use zero if none exist. Subtract the result from capacity.
3. If too few seats remain, roll back. Otherwise, insert the booking with the session's fan ID, match ID, quantity and current unit price, then commit. Both paths release the lock.
4. `my_bookings` reads [the fan's history](templates/my_bookings.html). `cancel_booking` changes the booking status and records the cancellation time before kickoff. The row remains in the history.
5. The home club opens [Ticket Sales](templates/ticket_sales.html). In [club_routes.py](club_routes.py), `ticket_sales` uses a LEFT JOIN to include fixtures with no bookings. The join counts only active bookings.

**Example.** A 10-seat match has bookings of four and three seats. `COUNT(*)` would count two bookings. `SUM(quantity)` gives seven seats. Booking two at $95 costs $190 and leaves one seat. Cancelling that booking restores three available seats without changing capacity.

## A repeatable three-minute demo

Use the [demo accounts](README.md#10-demonstration-login-credentials). Create a new future fixture for this demo so the original sample dates can safely pass. Use separate browser profiles or log out between roles.

1. As Barcelona, request a match against Real Madrid with capacity 10 and a ticket price of $95. As Real Madrid, accept it.
2. As a fan, follow both teams. Locate the new date and venue once on the dashboard. Book two seats, show the $190 total and check that eight seats remain.
3. Cancel from My Bookings. Show the cancelled row and all ten seats available again. As Barcelona, open Ticket Sales and show the same match with zero active revenue.
4. For results, use a separate accepted home fixture under Awaiting Results. A future fixture cannot be scored. A recorded result cannot be overwritten through this form.

To rehearse without changing data, use the SELECT examples in [sample_queries.sql](database/sample_queries.sql). Queries 3–6 cover fixtures, 7–8 cover following and 9–10 show bookings and sales. Sample IDs refer to a fresh seed.
