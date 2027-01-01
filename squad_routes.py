"""Feature 5: Club-only Squad Selection, Match Performance, and Player Stats."""

from datetime import date

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import fetch_all, fetch_one, get_db_connection
from selection import VALID_POSITIONS, get_selection_roster

squad_bp = Blueprint("squad", __name__)

VALID_ROLES = ("Starter", "Substitute")
PERF_PREFIXES = ("minutes_", "goals_", "assists_", "yellow_", "red_")


def get_club_match(match_id, club_id):
    """Fetch a match and verify the logged-in club participates in it and it is Accepted.

    Returns (match_dict, side, error_response). On success, error_response is None.
    """
    query = """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.request_status,
            m.home_club_id,
            m.away_club_id,
            m.home_score,
            m.away_score,
            home.name AS home_club_name,
            away.name AS away_club_name,
            (TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()) AS has_kicked_off
        FROM `MATCH` AS m
        JOIN CLUB AS home ON home.club_id = m.home_club_id
        JOIN CLUB AS away ON away.club_id = m.away_club_id
        WHERE m.match_id = %s
    """
    match = fetch_one(query, (match_id,))
    if match is None:
        return None, None, (render_template("error.html", code=404, message="Match not found."), 404)

    if club_id == match["home_club_id"]:
        side = "Home"
    elif club_id == match["away_club_id"]:
        side = "Away"
    else:
        message = "You do not have permission to view or manage another club's match."
        return None, None, (render_template("error.html", code=403, message=message), 403)

    if match["request_status"] != "Accepted":
        flash("Squads and performance are only available for Accepted matches.", "danger")
        return None, None, redirect(url_for("club.club_matches"))

    return match, side, None


def get_saved_lineup(match_id, side, cursor=None):
    """Return saved PLAYS_IN rows joined to PLAYER for one side of a match."""
    query = """
        SELECT
            pi.player_id,
            p.name,
            p.position AS usual_position,
            pi.side,
            pi.lineup_role,
            pi.position_played,
            pi.minutes_played,
            pi.goals,
            pi.assists,
            pi.yellow_cards,
            pi.red_cards
        FROM PLAYS_IN AS pi
        JOIN PLAYER AS p ON p.player_id = pi.player_id
        WHERE pi.match_id = %s
          AND pi.side = %s
        ORDER BY FIELD(pi.lineup_role, 'Starter', 'Substitute'), p.name ASC
    """
    if cursor is not None:
        cursor.execute(query, (match_id, side))
        return cursor.fetchall()
    return fetch_all(query, (match_id, side))


def _parse_whole_int(raw_value):
    """Parse a strictly non-negative whole integer string (rejects fractions, spaces, signs)."""
    text = raw_value.strip()
    if not text or not text.isdigit():
        return None
    return int(text)


# ------------------------------------------------------------
# A. Squad Selection (Editable Before Kickoff, Read-Only After)
# ------------------------------------------------------------

@squad_bp.route("/club/matches/<int:match_id>/squad", methods=["GET", "POST"])
def match_squad(match_id):
    """Manage a club's matchday squad before kickoff, or show the saved lineup after kickoff."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    match, side, error_response = get_club_match(match_id, club_id)
    if error_response is not None:
        return error_response

    if request.method == "POST":
        if not is_valid_csrf():
            flash("Invalid form submission.", "danger")
            return redirect(url_for("squad.match_squad", match_id=match_id))

        if match["has_kicked_off"]:
            flash("Squad selection is locked because kickoff has already passed.", "danger")
            return redirect(url_for("squad.match_squad", match_id=match_id))

        # Parse and check for malformed or duplicate player keys in the submitted form
        submitted_pids = set()
        for key in request.form.keys():
            if key.startswith("role_") or key.startswith("position_"):
                if len(request.form.getlist(key)) != 1:
                    flash("Duplicate player submission detected. Squad was not changed.", "danger")
                    return redirect(url_for("squad.match_squad", match_id=match_id))
                pid_str = key.split("_", 1)[1]
                if not pid_str.isdigit():
                    flash("Malformed player ID submitted. Squad was not changed.", "danger")
                    return redirect(url_for("squad.match_squad", match_id=match_id))
                submitted_pids.add(int(pid_str))

        connection = get_db_connection()
        cursor = connection.cursor(dictionary=True)
        try:
            connection.start_transaction()

            # Lock the MATCH row to serialize concurrent lineup saves and availability cleanups
            cursor.execute(
                """
                SELECT
                    match_id,
                    match_date,
                    request_status,
                    home_club_id,
                    away_club_id,
                    (TIMESTAMP(match_date, kickoff_time) <= NOW()) AS has_kicked_off
                FROM `MATCH`
                WHERE match_id = %s
                FOR UPDATE
                """,
                (match_id,),
            )
            locked = cursor.fetchone()
            if locked is None or locked["request_status"] != "Accepted":
                connection.rollback()
                flash("This match is no longer available for squad selection.", "danger")
                return redirect(url_for("club.club_matches"))

            if club_id == locked["home_club_id"]:
                locked_side = "Home"
            elif club_id == locked["away_club_id"]:
                locked_side = "Away"
            else:
                connection.rollback()
                return render_template("error.html", code=403, message="Access denied."), 403

            if locked["has_kicked_off"]:
                connection.rollback()
                flash("Squad selection is locked because kickoff has already passed.", "danger")
                return redirect(url_for("squad.match_squad", match_id=match_id))

            # Re-read contract coverage and availability inside the transaction
            roster = get_selection_roster(cursor, club_id, locked["match_date"])
            roster_by_id = {row["player_id"]: row for row in roster}

            selected_rows = []
            starter_count = 0

            for pid in sorted(submitted_pids):
                if pid not in roster_by_id:
                    connection.rollback()
                    flash(
                        "One or more submitted players are not contracted to your club on this match date. "
                        "Previous lineup kept unchanged.",
                        "danger",
                    )
                    return redirect(url_for("squad.match_squad", match_id=match_id))

                player_row = roster_by_id[pid]
                role_val = request.form.get(f"role_{pid}", "").strip()
                pos_val = request.form.get(f"position_{pid}", "").strip()

                if role_val in ("", "Not selected"):
                    continue

                if role_val not in VALID_ROLES:
                    connection.rollback()
                    flash("Invalid lineup role submitted. Previous lineup kept unchanged.", "danger")
                    return redirect(url_for("squad.match_squad", match_id=match_id))

                if not bool(player_row["is_available"]):
                    connection.rollback()
                    flash(
                        f"{player_row['name']} is unavailable on {locked['match_date']} and cannot be selected. "
                        "Previous lineup kept unchanged.",
                        "danger",
                    )
                    return redirect(url_for("squad.match_squad", match_id=match_id))

                if pos_val not in VALID_POSITIONS:
                    connection.rollback()
                    flash(
                        f"Invalid position selected for {player_row['name']}. Previous lineup kept unchanged.",
                        "danger",
                    )
                    return redirect(url_for("squad.match_squad", match_id=match_id))

                if role_val == "Starter":
                    starter_count += 1
                selected_rows.append((pid, role_val, pos_val))

            if starter_count < 1:
                connection.rollback()
                flash("You must select at least 1 starter. Previous lineup kept unchanged.", "danger")
                return redirect(url_for("squad.match_squad", match_id=match_id))

            if starter_count > 11:
                connection.rollback()
                flash("You can select at most 11 starters. Previous lineup kept unchanged.", "danger")
                return redirect(url_for("squad.match_squad", match_id=match_id))

            # Replace ONLY this club's side atomically inside the transaction
            cursor.execute(
                "DELETE FROM PLAYS_IN WHERE match_id = %s AND side = %s",
                (match_id, locked_side),
            )
            insert_sql = """
                INSERT INTO PLAYS_IN (
                    player_id, match_id, side, lineup_role, position_played,
                    minutes_played, goals, assists, yellow_cards, red_cards
                )
                VALUES (%s, %s, %s, %s, %s, NULL, NULL, NULL, NULL, NULL)
            """
            for pid, role_val, pos_val in selected_rows:
                cursor.execute(insert_sql, (pid, match_id, locked_side, role_val, pos_val))

            connection.commit()
        except mysql.connector.Error:
            connection.rollback()
            flash("Database error while saving squad. Previous lineup kept unchanged.", "danger")
            return redirect(url_for("squad.match_squad", match_id=match_id))
        finally:
            cursor.close()
            connection.close()

        sub_count = len(selected_rows) - starter_count
        flash(f"Squad saved: {starter_count} starter(s) and {sub_count} substitute(s).", "success")
        return redirect(url_for("squad.match_squad", match_id=match_id))

    # GET: Read-only historical lineup after kickoff, or editable roster before kickoff
    saved_lineup = get_saved_lineup(match_id, side)
    starter_count = sum(1 for row in saved_lineup if row["lineup_role"] == "Starter")
    sub_count = sum(1 for row in saved_lineup if row["lineup_role"] == "Substitute")

    if match["has_kicked_off"]:
        return render_template(
            "match_squad.html",
            match=match,
            side=side,
            is_locked=True,
            saved_lineup=saved_lineup,
            available_players=[],
            unavailable_players=[],
            saved_by_id={},
            starter_count=starter_count,
            sub_count=sub_count,
            positions=VALID_POSITIONS,
        )

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        roster = get_selection_roster(cursor, club_id, match["match_date"])
    finally:
        cursor.close()
        connection.close()

    available_players = []
    unavailable_players = []
    for row in roster:
        if bool(row["is_available"]):
            available_players.append(row)
        else:
            unavailable_players.append(row)

    saved_by_id = {row["player_id"]: row for row in saved_lineup}

    return render_template(
        "match_squad.html",
        match=match,
        side=side,
        is_locked=False,
        saved_lineup=saved_lineup,
        available_players=available_players,
        unavailable_players=unavailable_players,
        saved_by_id=saved_by_id,
        starter_count=starter_count,
        sub_count=sub_count,
        positions=VALID_POSITIONS,
    )


# ------------------------------------------------------------
# B. Match Performance Entry (After Kickoff & Official Score)
# ------------------------------------------------------------

@squad_bp.route("/club/matches/<int:match_id>/performance", methods=["GET", "POST"])
def match_performance(match_id):
    """Record or update player statistics for the logged-in club's saved lineup on a completed match."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    match, side, error_response = get_club_match(match_id, club_id)
    if error_response is not None:
        return error_response

    if not match["has_kicked_off"]:
        flash("Performance statistics can only be recorded after kickoff and once the final score is saved.", "danger")
        return redirect(url_for("squad.match_squad", match_id=match_id))

    score_recorded = match["home_score"] is not None and match["away_score"] is not None
    team_score = (match["home_score"] if side == "Home" else match["away_score"]) if score_recorded else None
    saved_lineup = get_saved_lineup(match_id, side)

    if request.method == "GET":
        return render_template(
            "match_performance.html",
            match=match,
            side=side,
            score_recorded=score_recorded,
            team_score=team_score,
            lineup=saved_lineup,
            submitted_values={},
        )

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("squad.match_performance", match_id=match_id))

    if not score_recorded:
        flash("Performance entry opens only after the home club records the final score.", "danger")
        return redirect(url_for("squad.match_performance", match_id=match_id))

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()

        # Lock MATCH row and recheck match state and official score inside the transaction
        cursor.execute(
            """
            SELECT
                match_id,
                request_status,
                home_club_id,
                away_club_id,
                home_score,
                away_score,
                (TIMESTAMP(match_date, kickoff_time) <= NOW()) AS has_kicked_off
            FROM `MATCH`
            WHERE match_id = %s
            FOR UPDATE
            """,
            (match_id,),
        )
        locked = cursor.fetchone()
        if (
            locked is None
            or locked["request_status"] != "Accepted"
            or not locked["has_kicked_off"]
            or locked["home_score"] is None
            or locked["away_score"] is None
        ):
            connection.rollback()
            flash("Match is not ready for performance entry.", "danger")
            return redirect(url_for("squad.match_performance", match_id=match_id))

        if club_id == locked["home_club_id"]:
            locked_side = "Home"
            locked_team_score = int(locked["home_score"])
        elif club_id == locked["away_club_id"]:
            locked_side = "Away"
            locked_team_score = int(locked["away_score"])
        else:
            connection.rollback()
            return render_template("error.html", code=403, message="Access denied."), 403

        lineup_rows = get_saved_lineup(match_id, locked_side, cursor=cursor)
        if not lineup_rows:
            connection.rollback()
            flash("No saved squad exists for your side on this match.", "danger")
            return redirect(url_for("squad.match_performance", match_id=match_id))

        expected_by_id = {row["player_id"]: row for row in lineup_rows}

        # Reject any forged, malformed, or duplicate player IDs anywhere in the POST payload
        submitted_values = {}
        for key in request.form.keys():
            for prefix in PERF_PREFIXES:
                if key.startswith(prefix):
                    if len(request.form.getlist(key)) != 1:
                        connection.rollback()
                        flash("Duplicate statistic field detected. No statistics were saved.", "danger")
                        return redirect(url_for("squad.match_performance", match_id=match_id))
                    pid_str = key[len(prefix):]
                    if not pid_str.isdigit() or int(pid_str) not in expected_by_id:
                        connection.rollback()
                        flash("Unexpected or unselected player ID submitted. No statistics were saved.", "danger")
                        return redirect(url_for("squad.match_performance", match_id=match_id))
                    submitted_values[key] = request.form.get(key, "").strip()
                    break

        validated_updates = []
        total_goals = 0
        total_assists = 0
        validation_error = None

        for row in lineup_rows:
            pid = row["player_id"]
            player_name = row["name"]
            role = row["lineup_role"]

            raw_min = request.form.get(f"minutes_{pid}", "").strip()
            raw_g = request.form.get(f"goals_{pid}", "").strip()
            raw_a = request.form.get(f"assists_{pid}", "").strip()
            raw_yc = request.form.get(f"yellow_{pid}", "").strip()
            raw_rc = request.form.get(f"red_{pid}", "").strip()

            minutes = _parse_whole_int(raw_min)
            goals = _parse_whole_int(raw_g)
            assists = _parse_whole_int(raw_a)
            yellows = _parse_whole_int(raw_yc)
            reds = _parse_whole_int(raw_rc)

            if None in (minutes, goals, assists, yellows, reds):
                validation_error = f"All five statistics for {player_name} must be non-negative whole numbers."
                break
            if minutes > 90:
                validation_error = f"Minutes played for {player_name} must be between 0 and 90."
                break
            if role == "Starter" and minutes < 1:
                validation_error = f"Starter {player_name} must have at least 1 minute played."
                break
            if goals > 255 or assists > 255:
                validation_error = f"Goals and assists for {player_name} must be between 0 and 255."
                break
            if yellows > 2:
                validation_error = f"Yellow cards for {player_name} must be between 0 and 2."
                break
            if reds > 1:
                validation_error = f"Red cards for {player_name} must be between 0 and 1."
                break
            if minutes == 0 and (goals > 0 or assists > 0 or yellows > 0 or reds > 0):
                validation_error = f"Unused substitute {player_name} (0 minutes) must have 0 goals, assists, and cards."
                break

            total_goals += goals
            total_assists += assists
            validated_updates.append((minutes, goals, assists, yellows, reds, match_id, pid, locked_side))

        if validation_error is None and total_goals > locked_team_score:
            validation_error = (
                f"Total goals ({total_goals}) cannot exceed your side's official score ({locked_team_score})."
            )
        if validation_error is None and total_assists > locked_team_score:
            validation_error = (
                f"Total assists ({total_assists}) cannot exceed your side's official score ({locked_team_score})."
            )

        if validation_error is not None:
            connection.rollback()
            flash(validation_error, "danger")
            return render_template(
                "match_performance.html",
                match=match,
                side=side,
                score_recorded=True,
                team_score=locked_team_score,
                lineup=lineup_rows,
                submitted_values=submitted_values,
            )

        # Update ONLY the five statistics columns for verified side rows
        update_sql = """
            UPDATE PLAYS_IN
            SET minutes_played = %s,
                goals = %s,
                assists = %s,
                yellow_cards = %s,
                red_cards = %s
            WHERE match_id = %s
              AND player_id = %s
              AND side = %s
        """
        for params in validated_updates:
            cursor.execute(update_sql, params)

        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Database error while saving performance statistics.", "danger")
        return redirect(url_for("squad.match_performance", match_id=match_id))
    finally:
        cursor.close()
        connection.close()

    flash("Match performance statistics saved successfully.", "success")
    return redirect(url_for("squad.match_performance", match_id=match_id))


# ------------------------------------------------------------
# C. Player Statistics & Side-by-Side Comparison
# ------------------------------------------------------------

@squad_bp.route("/club/player-stats")
def player_stats():
    """Display aggregated club player statistics and optional side-by-side comparison."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    from_raw = request.args.get("from_date", "").strip()
    to_raw = request.args.get("to_date", "").strip()
    player_a_raw = request.args.get("player_a", "").strip()
    player_b_raw = request.args.get("player_b", "").strip()

    from_date = None
    to_date = None
    date_error = False

    if from_raw:
        try:
            from_date = date.fromisoformat(from_raw)
        except ValueError:
            flash("Invalid From Date format. Use YYYY-MM-DD.", "danger")
            date_error = True

    if to_raw:
        try:
            to_date = date.fromisoformat(to_raw)
        except ValueError:
            flash("Invalid To Date format. Use YYYY-MM-DD.", "danger")
            date_error = True

    if not date_error and from_date is not None and to_date is not None and from_date > to_date:
        flash("From Date cannot be after To Date.", "danger")
        date_error = True

    # Query 1: Unique players linked to this club by current or historical contracts
    # Using EXISTS avoids duplicating players who renewed or signed multiple contracts.
    players_query = """
        SELECT p.player_id, p.name, p.position
        FROM PLAYER AS p
        WHERE EXISTS (
            SELECT 1
            FROM CONTRACT AS c
            WHERE c.player_id = p.player_id
              AND c.club_id = %s
        )
        ORDER BY p.name ASC, p.player_id ASC
    """
    club_players = fetch_all(players_query, (club_id,))

    stats_by_player = {}
    if not date_error:
        # Query 2: Grouped totals strictly attributed to THIS club on completed matches with recorded stats
        totals_query = """
            SELECT
                pi.player_id,
                COUNT(*) AS recorded_sheets,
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
            WHERE ((pi.side = 'Home' AND m.home_club_id = %s) OR (pi.side = 'Away' AND m.away_club_id = %s))
              AND m.request_status = 'Accepted'
              AND TIMESTAMP(m.match_date, m.kickoff_time) <= NOW()
              AND m.home_score IS NOT NULL
              AND m.away_score IS NOT NULL
              AND pi.minutes_played IS NOT NULL
              AND (%s IS NULL OR m.match_date >= %s)
              AND (%s IS NULL OR m.match_date <= %s)
            GROUP BY pi.player_id
        """
        for row in fetch_all(totals_query, (club_id, club_id, from_date, from_date, to_date, to_date)):
            stats_by_player[row["player_id"]] = row

    rows = []
    rows_by_id = {}
    for player in club_players:
        pid = player["player_id"]
        totals = stats_by_player.get(pid)
        if totals is not None:
            entry = {
                "player_id": pid,
                "name": player["name"],
                "position": player["position"],
                "has_stats": True,
                "appearances": int(totals["appearances"]),
                "starts": int(totals["starts"]),
                "sub_appearances": int(totals["sub_appearances"]),
                "total_minutes": int(totals["total_minutes"]),
                "total_goals": int(totals["total_goals"]),
                "total_assists": int(totals["total_assists"]),
                "total_yellow_cards": int(totals["total_yellow_cards"]),
                "total_red_cards": int(totals["total_red_cards"]),
            }
        else:
            entry = {
                "player_id": pid,
                "name": player["name"],
                "position": player["position"],
                "has_stats": False,
                "appearances": 0,
                "starts": 0,
                "sub_appearances": 0,
                "total_minutes": 0,
                "total_goals": 0,
                "total_assists": 0,
                "total_yellow_cards": 0,
                "total_red_cards": 0,
            }
        rows.append(entry)
        rows_by_id[pid] = entry

    # Validate optional side-by-side player comparison
    comparison = None
    if player_a_raw or player_b_raw:
        if not player_a_raw or not player_b_raw:
            flash("Please choose two players to compare side by side.", "danger")
        elif not player_a_raw.isdigit() or not player_b_raw.isdigit():
            flash("Invalid player selection for comparison.", "danger")
        else:
            pid_a = int(player_a_raw)
            pid_b = int(player_b_raw)
            if pid_a not in rows_by_id or pid_b not in rows_by_id:
                flash("You can only compare players linked to your club.", "danger")
            elif pid_a == pid_b:
                flash("Please choose two different players to compare.", "danger")
            else:
                comparison = (rows_by_id[pid_a], rows_by_id[pid_b])

    return render_template(
        "player_stats.html",
        rows=rows,
        comparison=comparison,
        from_date=from_raw,
        to_date=to_raw,
        player_a=player_a_raw,
        player_b=player_b_raw,
    )
