"""Feature 5: Squad selection, match performance and player comparisons."""

from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import fetch_all, get_db_connection
from selection import VALID_POSITIONS, get_selection_roster

squad_bp = Blueprint("squad", __name__)


def get_club_match(cursor, match_id, club_id, lock=False):
    """Only the two participating clubs can manage an accepted match."""
    query = """
        SELECT m.match_id, m.match_date, m.kickoff_time, m.venue, m.request_status,
               m.home_club_id, m.away_club_id, m.home_score, m.away_score,
               home.name AS home_club_name, away.name AS away_club_name,
               (TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()) AS has_kicked_off
        FROM `MATCH` AS m
        JOIN CLUB AS home ON home.club_id = m.home_club_id
        JOIN CLUB AS away ON away.club_id = m.away_club_id
        WHERE m.match_id = %s
    """
    if lock:
        query += " FOR UPDATE OF m"
    cursor.execute(query, (match_id,))
    match = cursor.fetchone()
    if match is None:
        error = render_template("error.html", code=404, message="Match not found.")
        return None, None, (error, 404)

    # Determine the side from the logged-in club, never from the form.
    if club_id == match["home_club_id"]:
        side = "Home"
    elif club_id == match["away_club_id"]:
        side = "Away"
    else:
        error = render_template("error.html", code=403, message="This match belongs to other clubs.")
        return None, None, (error, 403)

    if match["request_status"] != "Accepted":
        flash("Squads and performance are only available for Accepted matches.", "danger")
        return None, None, redirect(url_for("club.club_matches"))

    return match, side, None


def get_saved_lineup(cursor, match_id, side):
    """Read the saved players, even if their contracts have since ended."""
    query = """
        SELECT pi.player_id, p.name, p.position AS usual_position,
               pi.lineup_role, pi.position_played, pi.minutes_played,
               pi.goals, pi.assists, pi.yellow_cards, pi.red_cards
        FROM PLAYS_IN AS pi
        JOIN PLAYER AS p ON p.player_id = pi.player_id
        WHERE pi.match_id = %s AND pi.side = %s
        ORDER BY FIELD(pi.lineup_role, 'Starter', 'Substitute'), p.name
    """
    cursor.execute(query, (match_id, side))
    return cursor.fetchall()


# 1. Select the squad before kickoff

def validate_squad(form, roster):
    """Read the role and position for each selected player on the match date."""
    # A field such as role_42 must refer to player 42 in this club's roster.
    players = {str(player["player_id"]): player for player in roster}
    for field in form:
        if field.startswith(("role_", "position_")):
            player_id = field.split("_", 1)[1]
            if player_id not in players:
                return None, "A submitted player is not contracted to your club on this match date."
            if len(form.getlist(field)) != 1:
                return None, "Duplicate player submission. Please reload the squad."

    selected = []
    starters = 0
    for player_id, player in players.items():
        role = form.get(f"role_{player_id}")
        position = form.get(f"position_{player_id}")
        if role is None and position is None:
            continue
        if role == "Not selected":
            continue
        if role not in ("Starter", "Substitute"):
            return None, "Invalid lineup role."
        if not player["is_available"]:
            return None, f"{player['name']} is unavailable on this match date."
        if position not in VALID_POSITIONS:
            return None, f"Invalid position selected for {player['name']}."

        if role == "Starter":
            starters += 1
        selected.append((player["player_id"], role, position))

    if starters < 1:
        return None, "You must select at least 1 starter."
    if starters > 11:
        return None, "You can select at most 11 starters."
    return selected, None


def replace_lineup(cursor, match_id, side, selected):
    """Replace only our side. The route commits once all players are saved."""
    cursor.execute(
        "DELETE FROM PLAYS_IN WHERE match_id = %s AND side = %s",
        (match_id, side),
    )
    # The five performance fields default to NULL until the result is recorded.
    insert_query = """
        INSERT INTO PLAYS_IN (player_id, match_id, side, lineup_role, position_played)
        VALUES (%s, %s, %s, %s, %s)
    """
    for player_id, role, position in selected:
        cursor.execute(insert_query, (player_id, match_id, side, role, position))


@squad_bp.route("/club/matches/<int:match_id>/squad", methods=["GET", "POST"])
def match_squad(match_id):
    """Show the matchday roster or save a new lineup before kickoff."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    saving = request.method == "POST"
    squad_url = url_for("squad.match_squad", match_id=match_id)
    if saving and not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(squad_url)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()
        match, side, error = get_club_match(cursor, match_id, club_id, lock=saving)
        if error:
            return error

        # After kickoff only the saved lineup matters, even if the roster changes.
        roster = []
        if not match["has_kicked_off"]:
            roster = get_selection_roster(cursor, club_id, match["match_date"], lock=saving)

        if saving:
            if match["has_kicked_off"]:
                flash("Squad selection is locked because kickoff has already passed.", "danger")
                return redirect(squad_url)

            selected, error = validate_squad(request.form, roster)
            if error:
                flash(error, "danger")
                return redirect(squad_url)

            replace_lineup(cursor, match_id, side, selected)
            connection.commit()
            starters = sum(1 for player_id, role, position in selected if role == "Starter")
            substitutes = len(selected) - starters
            flash(f"Squad saved with {starters} starter(s) and {substitutes} substitute(s).", "success")
            return redirect(squad_url)

        lineup = get_saved_lineup(cursor, match_id, side)
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not load or save the squad. Previous lineup kept unchanged.", "danger")
        return redirect(url_for("club.club_matches"))
    finally:
        cursor.close()
        connection.close()

    starters = sum(1 for row in lineup if row["lineup_role"] == "Starter")
    return render_template(
        "match_squad.html",
        match=match,
        side=side,
        is_locked=match["has_kicked_off"],
        saved_lineup=lineup,
        saved_by_id={row["player_id"]: row for row in lineup},
        starter_count=starters,
        sub_count=len(lineup) - starters,
        available_players=[player for player in roster if player["is_available"]],
        unavailable_players=[player for player in roster if not player["is_available"]],
        positions=VALID_POSITIONS,
    )


# 2. Record performance after the final score is saved

def read_stat(form, field):
    """A blank field means missing data. A typed zero is a valid statistic."""
    value = form.get(field, "").strip()
    if not value.isascii() or not value.isdigit():
        return None
    # The largest allowed value is 255. Ignore leading zeros.
    value = value.lstrip("0") or "0"
    if len(value) > 3:
        return None
    return int(value)


def validate_performance(form, lineup, team_score):
    """Check every player's five values and both team totals before any UPDATE."""
    player_ids = {str(player["player_id"]) for player in lineup}
    for field in form:
        if field.startswith(("minutes_", "goals_", "assists_", "yellow_", "red_")):
            player_id = field.split("_", 1)[1]
            if player_id not in player_ids:
                return None, "Unexpected or unselected player ID submitted."
            if len(form.getlist(field)) != 1:
                return None, "Duplicate statistic field submitted."

    updates = []
    total_goals = 0
    total_assists = 0
    for player in lineup:
        player_id = player["player_id"]
        name = player["name"]
        minutes = read_stat(form, f"minutes_{player_id}")
        goals = read_stat(form, f"goals_{player_id}")
        assists = read_stat(form, f"assists_{player_id}")
        yellow = read_stat(form, f"yellow_{player_id}")
        red = read_stat(form, f"red_{player_id}")

        if None in (minutes, goals, assists, yellow, red):
            return None, f"All five statistics for {name} must be non-negative whole numbers."
        if minutes > 90:
            return None, f"Minutes played for {name} must be between 0 and 90."
        if player["lineup_role"] == "Starter" and minutes == 0:
            return None, f"Starter {name} must have at least 1 minute played."
        if goals > 255 or assists > 255:
            return None, f"Goals and assists for {name} must be between 0 and 255."
        if yellow > 2:
            return None, f"Yellow cards for {name} must be between 0 and 2."
        if red > 1:
            return None, f"Red cards for {name} must be between 0 and 1."
        if minutes == 0 and (goals or assists or yellow or red):
            return None, f"Unused substitute {name} must have 0 goals, assists, and cards."

        total_goals += goals
        total_assists += assists
        updates.append((player_id, minutes, goals, assists, yellow, red))

    if total_goals > team_score:
        return None, f"Total goals cannot exceed your side's official score ({team_score})."
    if total_assists > team_score:
        return None, f"Total assists cannot exceed your side's official score ({team_score})."
    return updates, None


def update_performance(cursor, match_id, side, updates):
    """Change the statistics without changing who played or the final score."""
    query = """
        UPDATE PLAYS_IN
        SET minutes_played = %s, goals = %s, assists = %s, yellow_cards = %s, red_cards = %s
        WHERE match_id = %s AND player_id = %s AND side = %s
    """
    for player_id, minutes, goals, assists, yellow, red in updates:
        cursor.execute(query, (minutes, goals, assists, yellow, red, match_id, player_id, side))


@squad_bp.route("/club/matches/<int:match_id>/performance", methods=["GET", "POST"])
def match_performance(match_id):
    """Load this side's saved lineup and record its performance as one batch."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    saving = request.method == "POST"
    performance_url = url_for("squad.match_performance", match_id=match_id)
    if saving and not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(performance_url)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()
        match, side, error = get_club_match(cursor, match_id, club_id, lock=saving)
        if error:
            return error
        if not match["has_kicked_off"]:
            flash("Performance can only be recorded after kickoff.", "danger")
            return redirect(url_for("squad.match_squad", match_id=match_id))

        # Both scores can be zero, so check for NULL explicitly.
        score_recorded = match["home_score"] is not None and match["away_score"] is not None
        team_score = match["home_score"] if side == "Home" else match["away_score"]
        lineup = get_saved_lineup(cursor, match_id, side)

        if saving:
            if not score_recorded:
                flash("Performance opens after the home club records the final score.", "danger")
                return redirect(performance_url)
            if not lineup:
                flash("No saved squad exists for your side on this match.", "danger")
                return redirect(performance_url)

            updates, error = validate_performance(request.form, lineup, team_score)
            if not error:
                update_performance(cursor, match_id, side, updates)
                connection.commit()
                flash("Match performance statistics saved successfully.", "success")
                return redirect(performance_url)
            flash(error, "danger")
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not load or save match performance.", "danger")
        return redirect(url_for("club.club_matches"))
    finally:
        cursor.close()
        connection.close()

    # Keep typed values on errors. On GET show saved numbers, including zero.
    for player in lineup:
        player_id = player["player_id"]
        player["minutes_played"] = request.form.get(f"minutes_{player_id}", player["minutes_played"])
        player["goals"] = request.form.get(f"goals_{player_id}", player["goals"])
        player["assists"] = request.form.get(f"assists_{player_id}", player["assists"])
        player["yellow_cards"] = request.form.get(f"yellow_{player_id}", player["yellow_cards"])
        player["red_cards"] = request.form.get(f"red_{player_id}", player["red_cards"])

    return render_template(
        "match_performance.html",
        match=match,
        side=side,
        score_recorded=score_recorded,
        team_score=team_score,
        lineup=lineup,
    )


# 3. Compare player totals for this club

def get_player_totals(club_id, from_date, to_date):
    """Use the side recorded at the match, even if a player later changed clubs."""
    totals_query = """
        SELECT
            pi.player_id,
            SUM(CASE WHEN pi.minutes_played > 0 THEN 1 ELSE 0 END) AS appearances,
            SUM(CASE WHEN pi.minutes_played > 0 AND pi.lineup_role = 'Starter' THEN 1 ELSE 0 END) AS starts,
            SUM(CASE WHEN pi.minutes_played > 0 AND pi.lineup_role = 'Substitute' THEN 1 ELSE 0 END) AS sub_appearances,
            SUM(pi.minutes_played) AS total_minutes,
            SUM(pi.goals) AS total_goals,
            SUM(pi.assists) AS total_assists,
            SUM(pi.yellow_cards) AS total_yellow_cards,
            SUM(pi.red_cards) AS total_red_cards
        FROM PLAYS_IN AS pi
        JOIN `MATCH` AS m ON m.match_id = pi.match_id
        WHERE (
              (pi.side = 'Home' AND m.home_club_id = %s)
              OR (pi.side = 'Away' AND m.away_club_id = %s)
          )
          AND m.request_status = 'Accepted'
          AND TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()
          AND m.home_score IS NOT NULL
          AND m.away_score IS NOT NULL
          AND pi.minutes_played IS NOT NULL
          AND (%s IS NULL OR m.match_date >= %s)
          AND (%s IS NULL OR m.match_date <= %s)
        GROUP BY pi.player_id
    """
    params = (club_id, club_id, from_date, from_date, to_date, to_date)
    totals = fetch_all(totals_query, params)
    return {row["player_id"]: row for row in totals}


def compare_players(players, first_id, second_id):
    """Both dropdowns must refer to different players on this club's list."""
    if not first_id and not second_id:
        return None
    if not first_id or not second_id:
        flash("Please choose two players to compare side by side.", "danger")
        return None
    if first_id not in players or second_id not in players:
        flash("You can only compare players linked to your club.", "danger")
        return None
    if first_id == second_id:
        flash("Please choose two different players to compare.", "danger")
        return None
    return players[first_id], players[second_id]


@squad_bp.route("/club/player-stats")
def player_stats():
    """Show all club players, including those without recorded statistics."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    from_raw = request.args.get("from_date", "").strip()
    to_raw = request.args.get("to_date", "").strip()
    first_id = request.args.get("player_a", "").strip()
    second_id = request.args.get("player_b", "").strip()

    # EXISTS lists each player only once, even after a contract renewal.
    players_query = """
        SELECT p.player_id, p.name, p.position
        FROM PLAYER AS p
        WHERE EXISTS (
            SELECT 1 FROM CONTRACT AS c
            WHERE c.player_id = p.player_id AND c.club_id = %s
        )
        ORDER BY p.name, p.player_id
    """
    players = fetch_all(players_query, (club_id,))

    totals = {}
    try:
        start = date.fromisoformat(from_raw) if from_raw else None
        end = date.fromisoformat(to_raw) if to_raw else None
    except ValueError:
        flash("Please enter dates in YYYY-MM-DD format.", "danger")
    else:
        if start and end and start > end:
            flash("From Date cannot be after To Date.", "danger")
        else:
            totals = get_player_totals(club_id, start, end)

    # An unused substitute has a recorded row with zeros. A missing row
    # means the club has not entered statistics for this player.
    no_stats = {
        "appearances": 0, "starts": 0, "sub_appearances": 0, "total_minutes": 0,
        "total_goals": 0, "total_assists": 0, "total_yellow_cards": 0, "total_red_cards": 0,
    }
    players_by_id = {}
    for player in players:
        player_id = player["player_id"]
        player["has_stats"] = player_id in totals
        player.update(totals.get(player_id, no_stats))
        players_by_id[str(player_id)] = player

    return render_template(
        "player_stats.html",
        rows=players,
        comparison=compare_players(players_by_id, first_id, second_id),
        from_date=from_raw,
        to_date=to_raw,
        player_a=first_id,
        player_b=second_id,
    )
