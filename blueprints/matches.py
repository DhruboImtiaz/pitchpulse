"""Feature 4: Match Fixtures and Results (Club + Fan roles)."""

from datetime import date, time, timedelta
from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
import pymysql

from blueprints.auth import login_required
from db import execute, friendly_db_error, query_all, query_one

matches_bp = Blueprint("matches", __name__)


def _parse_date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw.strip())
    except (ValueError, AttributeError):
        return None


def _parse_time(raw: str) -> time | None:
    try:
        return time.fromisoformat(raw.strip())
    except (ValueError, AttributeError):
        return None


def _parse_int(raw: str) -> int | None:
    try:
        return int(raw.strip())
    except (ValueError, AttributeError):
        return None


# ---------------------------------------------------------------------------
# 1. Create friendly (Club only; logged-in club is HOME club)
# ---------------------------------------------------------------------------
@matches_bp.route("/matches/new", methods=["GET", "POST"])
@login_required("club")
def create_match():
    club_id = session["user_id"]
    home_club = query_one("SELECT club_id, name, city FROM clubs WHERE club_id = %s", (club_id,))
    if not home_club:
        abort(403)

    opponents = query_all(
        "SELECT club_id, name, city FROM clubs WHERE club_id <> %s ORDER BY name ASC",
        (club_id,),
    )
    default_date = (date.today() + timedelta(days=7)).isoformat()
    form_data = {
        "away_club_id": "",
        "match_date": default_date,
        "kickoff_time": "17:00",
        "venue": home_club["city"],
    }

    if request.method == "POST":
        away_club_id = _parse_int(request.form.get("away_club_id", ""))
        match_date = _parse_date(request.form.get("match_date", ""))
        kickoff_time = _parse_time(request.form.get("kickoff_time", ""))
        venue = request.form.get("venue", "").strip() or home_club["city"]
        form_data = {
            "away_club_id": request.form.get("away_club_id", ""),
            "match_date": request.form.get("match_date", ""),
            "kickoff_time": request.form.get("kickoff_time", ""),
            "venue": venue,
        }

        if away_club_id is None:
            flash("Please choose an opponent club.", "error")
        elif away_club_id == club_id:
            flash("A club cannot schedule a match against itself.", "error")
        elif match_date is None:
            flash("Please enter a valid match date (YYYY-MM-DD).", "error")
        elif match_date <= date.today():
            flash("Match date must be strictly in the future.", "error")
        elif kickoff_time is None:
            flash("Please enter a valid kickoff time (HH:MM).", "error")
        elif len(venue) > 120:
            flash("Venue name must be 120 characters or fewer.", "error")
        else:
            try:
                execute(
                    """
                    INSERT INTO matches
                        (home_club_id, away_club_id, match_date, kickoff_time, venue, request_status)
                    VALUES (%s, %s, %s, %s, %s, 'PENDING')
                    """,
                    (club_id, away_club_id, match_date, kickoff_time, venue),
                )
                flash("Friendly match request sent (status: PENDING).", "success")
                return redirect(url_for("matches.my_matches"))
            except pymysql.err.IntegrityError as exc:
                flash(friendly_db_error(exc), "error")

    return render_template(
        "match_new.html",
        home_club=home_club,
        opponents=opponents,
        form_data=form_data,
    )


# ---------------------------------------------------------------------------
# 2. Incoming requests (Club only; away_club_id = current club & PENDING)
# ---------------------------------------------------------------------------
@matches_bp.route("/matches/requests")
@login_required("club")
def incoming_requests():
    club_id = session["user_id"]
    requests_list = query_all(
        """
        SELECT
            m.match_id,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.created_at,
            hc.name AS home_club_name,
            hc.city AS home_club_city
        FROM matches m
        JOIN clubs hc ON hc.club_id = m.home_club_id
        WHERE m.away_club_id = %s
          AND m.request_status = 'PENDING'
        ORDER BY m.match_date ASC, m.kickoff_time ASC
        """,
        (club_id,),
    )
    return render_template("match_requests.html", requests_list=requests_list)


@matches_bp.route("/matches/<int:match_id>/respond", methods=["POST"])
@login_required("club")
def respond_match_request(match_id: int):
    club_id = session["user_id"]
    action = request.form.get("action", "").strip().lower()
    if action not in ("accept", "reject"):
        flash("Invalid response action.", "error")
        return redirect(url_for("matches.incoming_requests"))

    match = query_one(
        "SELECT match_id, away_club_id, request_status FROM matches WHERE match_id = %s",
        (match_id,),
    )
    if not match:
        abort(404)
    if match["away_club_id"] != club_id:
        abort(403)

    new_status = "ACCEPTED" if action == "accept" else "REJECTED"
    rows, _ = execute(
        """
        UPDATE matches
        SET request_status = %s
        WHERE match_id = %s
          AND away_club_id = %s
          AND request_status = 'PENDING'
        """,
        (new_status, match_id, club_id),
    )
    if rows == 1:
        flash(f"Match request #{match_id} marked as {new_status}.", "success")
    else:
        flash("This match request was already handled or is no longer pending.", "error")

    return redirect(url_for("matches.incoming_requests"))


# ---------------------------------------------------------------------------
# 3. My matches (Club only; all matches where club is home or away)
# ---------------------------------------------------------------------------
@matches_bp.route("/matches/mine")
@login_required("club")
def my_matches():
    club_id = session["user_id"]
    today = date.today()
    matches_list = query_all(
        """
        SELECT
            m.match_id,
            m.home_club_id,
            m.away_club_id,
            hc.name AS home_club_name,
            ac.name AS away_club_name,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.request_status,
            m.home_score,
            m.away_score,
            m.ticket_price,
            m.capacity,
            (TIMESTAMP(m.match_date, m.kickoff_time) > NOW()) AS is_future
        FROM matches m
        JOIN clubs hc ON hc.club_id = m.home_club_id
        JOIN clubs ac ON ac.club_id = m.away_club_id
        WHERE m.home_club_id = %s OR m.away_club_id = %s
        ORDER BY m.match_date DESC, m.kickoff_time DESC
        """,
        (club_id, club_id),
    )
    return render_template(
        "my_matches.html",
        matches_list=matches_list,
        club_id=club_id,
        today=today,
    )


# ---------------------------------------------------------------------------
# 4. Record score (Home club only, ACCEPTED, match_date <= today)
# ---------------------------------------------------------------------------
@matches_bp.route("/matches/<int:match_id>/score", methods=["GET", "POST"])
@login_required("club")
def record_score(match_id: int):
    club_id = session["user_id"]
    match = query_one(
        """
        SELECT
            m.*,
            hc.name AS home_club_name,
            ac.name AS away_club_name
        FROM matches m
        JOIN clubs hc ON hc.club_id = m.home_club_id
        JOIN clubs ac ON ac.club_id = m.away_club_id
        WHERE m.match_id = %s
        """,
        (match_id,),
    )
    if not match:
        abort(404)
    if match["home_club_id"] != club_id:
        abort(403)

    if match["request_status"] != "ACCEPTED":
        flash("Scores can only be recorded for ACCEPTED matches.", "error")
        return redirect(url_for("matches.my_matches"))
    if match["match_date"] > date.today():
        flash("Cannot record a score before the match date.", "error")
        return redirect(url_for("matches.my_matches"))

    form_data = {
        "home_score": "" if match["home_score"] is None else str(match["home_score"]),
        "away_score": "" if match["away_score"] is None else str(match["away_score"]),
    }

    if request.method == "POST":
        home_raw = request.form.get("home_score", "").strip()
        away_raw = request.form.get("away_score", "").strip()
        form_data = {"home_score": home_raw, "away_score": away_raw}

        home_score = _parse_int(home_raw)
        away_score = _parse_int(away_raw)

        if home_score is None or away_score is None:
            flash("Both home and away scores are required.", "error")
        elif not (0 <= home_score <= 99) or not (0 <= away_score <= 99):
            flash("Scores must be integers between 0 and 99.", "error")
        else:
            try:
                rows, _ = execute(
                    """
                    UPDATE matches
                    SET home_score = %s, away_score = %s
                    WHERE match_id = %s
                      AND home_club_id = %s
                      AND request_status = 'ACCEPTED'
                      AND match_date <= CURDATE()
                    """,
                    (home_score, away_score, match_id, club_id),
                )
                if rows == 1:
                    flash("Match score saved.", "success")
                    return redirect(url_for("matches.my_matches"))
                flash("Could not update score for this match.", "error")
            except pymysql.err.IntegrityError as exc:
                flash(friendly_db_error(exc), "error")

    return render_template("match_score.html", match=match, form_data=form_data)


# ---------------------------------------------------------------------------
# 5. Fixtures (upcoming ACCEPTED matches, searchable by club name)
# ---------------------------------------------------------------------------
@matches_bp.route("/fixtures")
@login_required("fan", "club")
def fixtures():
    q = request.args.get("q", "").strip()
    params = []
    search_clause = ""
    if q:
        like_pat = f"%{q}%"
        search_clause = " AND (hc.name LIKE %s OR ac.name LIKE %s)"
        params.extend([like_pat, like_pat])

    fixtures_list = query_all(
        f"""
        SELECT
            m.match_id,
            hc.name AS home_club_name,
            ac.name AS away_club_name,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.ticket_price,
            m.capacity,
            COALESCE(SUM(CASE WHEN tb.status = 'CONFIRMED' THEN tb.quantity ELSE 0 END), 0) AS seats_sold,
            GREATEST(
                CAST(m.capacity AS SIGNED)
                - COALESCE(SUM(CASE WHEN tb.status = 'CONFIRMED' THEN tb.quantity ELSE 0 END), 0),
                0
            ) AS seats_remaining
        FROM matches m
        JOIN clubs hc ON hc.club_id = m.home_club_id
        JOIN clubs ac ON ac.club_id = m.away_club_id
        LEFT JOIN ticket_bookings tb ON tb.match_id = m.match_id
        WHERE m.request_status = 'ACCEPTED'
          AND TIMESTAMP(m.match_date, m.kickoff_time) > NOW()
          {search_clause}
        GROUP BY
            m.match_id, hc.name, ac.name, m.match_date, m.kickoff_time,
            m.venue, m.ticket_price, m.capacity
        ORDER BY m.match_date ASC, m.kickoff_time ASC
        """,
        tuple(params),
    )

    fan_booked_match_ids = set()
    if session.get("role") == "fan":
        booked_rows = query_all(
            "SELECT match_id FROM ticket_bookings WHERE fan_id = %s AND status = 'CONFIRMED'",
            (session["user_id"],),
        )
        fan_booked_match_ids = {r["match_id"] for r in booked_rows}

    return render_template(
        "fixtures.html",
        fixtures_list=fixtures_list,
        q=q,
        fan_booked_match_ids=fan_booked_match_ids,
    )


# ---------------------------------------------------------------------------
# 6. Results (ACCEPTED matches with recorded scores, newest first)
# ---------------------------------------------------------------------------
@matches_bp.route("/results")
@login_required("fan", "club")
def results():
    results_list = query_all(
        """
        SELECT
            m.match_id,
            hc.name AS home_club_name,
            ac.name AS away_club_name,
            m.match_date,
            m.kickoff_time,
            m.venue,
            m.home_score,
            m.away_score
        FROM matches m
        JOIN clubs hc ON hc.club_id = m.home_club_id
        JOIN clubs ac ON ac.club_id = m.away_club_id
        WHERE m.request_status = 'ACCEPTED'
          AND m.home_score IS NOT NULL
          AND m.away_score IS NOT NULL
        ORDER BY m.match_date DESC, m.kickoff_time DESC
        """
    )
    return render_template("results.html", results_list=results_list)
