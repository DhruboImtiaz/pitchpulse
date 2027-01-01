"""Shared player eligibility and upcoming lineup cleanup helpers (Features 3 & 5).

Kept separate from route files to avoid circular imports between availability_routes.py,
squad_routes.py, and players_routes.py.
"""

VALID_POSITIONS = ("Goalkeeper", "Defender", "Midfielder", "Forward")


def get_selection_roster(cursor, club_id, match_date):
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
    cursor.execute(query, (match_date, match_date, club_id, match_date, match_date))
    return cursor.fetchall()


def player_is_available_on_date(cursor, player_id, target_date):
    """Return True if no injury or suspension blocks `player_id` on `target_date`."""
    query = """
        SELECT NOT EXISTS (
            SELECT 1
            FROM AVAILABILITY_RECORD AS ar
            WHERE ar.player_id = %s
              AND ar.start_date <= %s
              AND (ar.actual_return IS NULL OR ar.actual_return > %s)
        ) AS is_available
    """
    cursor.execute(query, (player_id, target_date, target_date))
    return bool(cursor.fetchone()["is_available"])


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
    """Remove a player's saved PLAYS_IN rows for upcoming Accepted matches where they became ineligible.

    Must run inside the caller's open transaction using the caller's dictionary cursor.
    Locks affected upcoming MATCH rows in ascending match_id order to match squad_routes.py
    and rechecks eligibility after locking.

    - When check_contract_only is False (new availability incident): checks across all clubs
      and removes selections where the player is no longer available on match_date.
    - When check_contract_only is True (early contract end): restricts to `acting_club_id`'s
      side and removes selections no longer covered by any contract with `acting_club_id`.

    Returns dict:
        removed_own: count of removed rows belonging to acting_club_id
        removed_total: total removed rows across all clubs
        own_matches_without_starters: list of acting_club_id match_ids left with 0 starters
    """
    if check_contract_only:
        find_query = """
            SELECT m.match_id
            FROM PLAYS_IN AS pi
            JOIN `MATCH` AS m ON m.match_id = pi.match_id
            WHERE pi.player_id = %s
              AND m.request_status = 'Accepted'
              AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
              AND (
                  (pi.side = 'Home' AND m.home_club_id = %s)
                  OR (pi.side = 'Away' AND m.away_club_id = %s)
              )
            ORDER BY m.match_id ASC
        """
        cursor.execute(find_query, (player_id, acting_club_id, acting_club_id))
    else:
        find_query = """
            SELECT m.match_id
            FROM PLAYS_IN AS pi
            JOIN `MATCH` AS m ON m.match_id = pi.match_id
            WHERE pi.player_id = %s
              AND m.request_status = 'Accepted'
              AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
            ORDER BY m.match_id ASC
        """
        cursor.execute(find_query, (player_id,))

    candidate_match_ids = [row["match_id"] for row in cursor.fetchall()]

    removed_own = 0
    removed_total = 0
    own_matches_without_starters = []

    for match_id in candidate_match_ids:
        # Lock each candidate match row in consistent ascending order before modifying PLAYS_IN
        cursor.execute(
            """
            SELECT
                match_id,
                match_date,
                home_club_id,
                away_club_id,
                request_status,
                (TIMESTAMP(match_date, kickoff_time) > NOW()) AS is_future
            FROM `MATCH`
            WHERE match_id = %s
            FOR UPDATE
            """,
            (match_id,),
        )
        match = cursor.fetchone()
        if match is None or match["request_status"] != "Accepted" or not match["is_future"]:
            continue

        cursor.execute(
            "SELECT side FROM PLAYS_IN WHERE player_id = %s AND match_id = %s",
            (player_id, match_id),
        )
        selection = cursor.fetchone()
        if selection is None:
            continue

        side = selection["side"]
        row_club_id = match["home_club_id"] if side == "Home" else match["away_club_id"]

        if check_contract_only:
            if row_club_id != acting_club_id:
                continue
            still_eligible = club_contract_covers_date(cursor, player_id, acting_club_id, match["match_date"])
        else:
            still_eligible = player_is_available_on_date(cursor, player_id, match["match_date"])

        if still_eligible:
            continue

        cursor.execute(
            "DELETE FROM PLAYS_IN WHERE player_id = %s AND match_id = %s AND side = %s",
            (player_id, match_id, side),
        )
        if cursor.rowcount == 1:
            removed_total += 1
            if row_club_id == acting_club_id:
                removed_own += 1
                cursor.execute(
                    """
                    SELECT COUNT(*) AS starter_count
                    FROM PLAYS_IN
                    WHERE match_id = %s AND side = %s AND lineup_role = 'Starter'
                    """,
                    (match_id, side),
                )
                if cursor.fetchone()["starter_count"] == 0:
                    own_matches_without_starters.append(match_id)

    return {
        "removed_own": removed_own,
        "removed_total": removed_total,
        "own_matches_without_starters": own_matches_without_starters,
    }
