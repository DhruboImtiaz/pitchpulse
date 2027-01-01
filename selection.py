"""Shared player eligibility and upcoming lineup cleanup helpers (Features 3 & 5).

Kept separate from route files to avoid circular imports between availability_routes.py,
squad_routes.py, and players_routes.py.
"""

from flask import flash

VALID_POSITIONS = ("Goalkeeper", "Defender", "Midfielder", "Forward")


def get_selection_roster(cursor, club_id, match_date, lock=False):
    """Return each player contracted to `club_id` on `match_date` with an availability flag.

    - Contract dates are inclusive: start_date <= match_date <= end_date.
      This covers historic ended contracts on historic dates and scheduled contracts on future dates.
    - An availability record blocks selection from start_date inclusive until actual_return exclusive.
      An open record (actual_return IS NULL) blocks selection even past expected_return.
    """
    query = """
        SELECT
            p.player_id,
            p.name,
            p.position,
            c.jersey_no,
            NOT EXISTS (
                SELECT 1
                FROM AVAILABILITY_RECORD AS ar
                WHERE ar.player_id = p.player_id
                  AND ar.start_date <= %s
                  AND (ar.actual_return IS NULL OR ar.actual_return > %s)
            ) AS is_available
        FROM PLAYER AS p
        JOIN CONTRACT AS c
            ON c.player_id = p.player_id
        WHERE c.club_id = %s
          AND c.start_date <= %s
          AND c.end_date >= %s
        ORDER BY c.jersey_no ASC, p.name ASC
    """
    if lock:
        # A lineup save and a change to a player's contract must take turns.
        query += " FOR UPDATE"
    cursor.execute(query, (match_date, match_date, club_id, match_date, match_date))
    return cursor.fetchall()


def club_contract_covers_date(cursor, player_id, club_id, target_date):
    """Return True if any contract between `player_id` and `club_id` covers `target_date`."""
    query = """
        SELECT EXISTS (
            SELECT 1
            FROM CONTRACT AS c
            WHERE c.player_id = %s
              AND c.club_id = %s
              AND c.start_date <= %s
              AND c.end_date >= %s
        ) AS is_covered
    """
    cursor.execute(query, (player_id, club_id, target_date, target_date))
    return bool(cursor.fetchone()["is_covered"])


def cleanup_ineligible_future_selections(cursor, player_id, acting_club_id, check_contract_only=False):
    """Remove upcoming selections in the same transaction as an injury or contract end."""
    # Lock the saved selections and their fixtures together. Past lineups stay frozen.
    cursor.execute(
        """
        SELECT m.match_id, m.match_date, pi.side, m.home_club_id, m.away_club_id
        FROM PLAYS_IN AS pi
        JOIN `MATCH` AS m ON m.match_id = pi.match_id
        WHERE pi.player_id = %s
          AND m.request_status = 'Accepted'
          AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
        ORDER BY m.match_id
        FOR UPDATE
        """,
        (player_id,),
    )
    selections = cursor.fetchall()
    removed = 0
    without_starters = []

    for row in selections:
        match_id = row["match_id"]
        side = row["side"]
        club_id = row["home_club_id"] if side == "Home" else row["away_club_id"]

        # A new open incident blocks all upcoming matches. Ending a contract
        # affects only this club and another contract may cover the fixture.
        if check_contract_only:
            if club_id != acting_club_id:
                continue
            if club_contract_covers_date(cursor, player_id, club_id, row["match_date"]):
                continue

        cursor.execute(
            "DELETE FROM PLAYS_IN WHERE player_id = %s AND match_id = %s AND side = %s",
            (player_id, match_id, side),
        )
        # Only report changes to the logged-in club's own lineups.
        if club_id != acting_club_id:
            continue

        removed += 1
        cursor.execute(
            """
            SELECT player_id FROM PLAYS_IN
            WHERE match_id = %s AND side = %s AND lineup_role = 'Starter'
            LIMIT 1 FOR UPDATE
            """,
            (match_id, side),
        )
        if cursor.fetchone() is None:
            without_starters.append(match_id)

    return removed, without_starters


def warn_if_no_starters(match_ids):
    """Point the club to lineups that need a replacement starter."""
    if match_ids:
        matches = ", ".join(f"#{match_id}" for match_id in match_ids)
        flash(f"Upcoming matches {matches} now have no starters selected. Please update the lineup.", "warning")
