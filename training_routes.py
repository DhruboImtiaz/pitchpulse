"""Feature 2: Club-only Training Sessions, Attendance Sheet, and Attendance Report."""

from datetime import date, datetime, time

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import fetch_all, fetch_one, get_db_connection

training_bp = Blueprint("training", __name__)

VALID_ATTENDANCE_STATUSES = ("Present", "Absent", "Late")


# ------------------------------------------------------------
# 1. List Training Sessions (Upcoming Ascending, Past Descending)
# ------------------------------------------------------------

@training_bp.route("/club/training")
def list_sessions():
    """List upcoming and past training sessions owned by the logged-in club."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]

    upcoming_query = """
        SELECT session_id, session_date, start_time, end_time, location, focus
        FROM TRAINING_SESSION
        WHERE club_id = %s
          AND TIMESTAMP(session_date, start_time) > NOW()
        ORDER BY session_date ASC, start_time ASC
    """
    upcoming_sessions = fetch_all(upcoming_query, (club_id,))

    past_query = """
        SELECT
            ts.session_id,
            ts.session_date,
            ts.start_time,
            ts.end_time,
            ts.location,
            ts.focus,
            COUNT(a.player_id) AS marked_count
        FROM TRAINING_SESSION AS ts
        LEFT JOIN ATTENDS AS a ON a.session_id = ts.session_id
        WHERE ts.club_id = %s
          AND TIMESTAMP(ts.session_date, ts.start_time) <= NOW()
        GROUP BY ts.session_id, ts.session_date, ts.start_time, ts.end_time, ts.location, ts.focus
        ORDER BY ts.session_date DESC, ts.start_time DESC
    """
    past_sessions = fetch_all(past_query, (club_id,))

    return render_template(
        "training_sessions.html",
        upcoming_sessions=upcoming_sessions,
        past_sessions=past_sessions,
    )


# ------------------------------------------------------------
# 2. Schedule a New Training Session
# ------------------------------------------------------------

@training_bp.route("/club/training/new", methods=["GET", "POST"])
def create_session():
    """Schedule a single-day training session for the logged-in club."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    form_data = {
        "session_date": date.today().isoformat(),
        "start_time": "10:00",
        "end_time": "11:30",
        "location": "",
        "focus": "",
    }

    if request.method == "GET":
        return render_template("training_form.html", form_data=form_data)

    if not is_valid_csrf():
        flash("Invalid form submission. Please try again.", "danger")
        return redirect(url_for("training.create_session"))

    form_data = {
        "session_date": request.form.get("session_date", "").strip(),
        "start_time": request.form.get("start_time", "").strip(),
        "end_time": request.form.get("end_time", "").strip(),
        "location": request.form.get("location", "").strip(),
        "focus": request.form.get("focus", "").strip(),
    }

    try:
        session_date = date.fromisoformat(form_data["session_date"])
        start_time = time.fromisoformat(form_data["start_time"])
        end_time = time.fromisoformat(form_data["end_time"])
    except ValueError:
        flash("Please provide a valid date, start time, and end time.", "danger")
        return render_template("training_form.html", form_data=form_data)

    if end_time <= start_time:
        flash("End time must be strictly after start time on the same day.", "danger")
        return render_template("training_form.html", form_data=form_data)

    if datetime.combine(session_date, start_time) <= datetime.now():
        flash("Training session start time must be in the future (later today or a future date).", "danger")
        return render_template("training_form.html", form_data=form_data)

    if not form_data["location"] or len(form_data["location"]) > 150:
        flash("Location is required and must be 150 characters or fewer.", "danger")
        return render_template("training_form.html", form_data=form_data)

    if not form_data["focus"] or len(form_data["focus"]) > 100:
        flash("Training focus is required and must be 100 characters or fewer.", "danger")
        return render_template("training_form.html", form_data=form_data)

    # Lock CLUB row briefly so two concurrent submissions cannot schedule overlapping sessions
    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()
        cursor.execute("SELECT club_id FROM CLUB WHERE club_id = %s FOR UPDATE", (club_id,))
        cursor.fetchone()

        # Strict < and > allow back-to-back sessions (e.g. 09:00-10:30 and 10:30-12:00)
        overlap_query = """
            SELECT session_id, start_time, end_time
            FROM TRAINING_SESSION
            WHERE club_id = %s
              AND session_date = %s
              AND start_time < %s
              AND end_time > %s
            LIMIT 1
        """
        cursor.execute(overlap_query, (club_id, session_date, end_time, start_time))
        if cursor.fetchone() is not None:
            connection.rollback()
            flash(
                "This session overlaps another training session already scheduled for your club on that date.",
                "danger",
            )
            return render_template("training_form.html", form_data=form_data)

        cursor.execute(
            """
            INSERT INTO TRAINING_SESSION (session_date, start_time, end_time, location, focus, club_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (session_date, start_time, end_time, form_data["location"], form_data["focus"], club_id),
        )
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not schedule training session due to a database error.", "danger")
        return render_template("training_form.html", form_data=form_data)
    finally:
        cursor.close()
        connection.close()

    flash("Training session scheduled successfully.", "success")
    return redirect(url_for("training.list_sessions"))


# ------------------------------------------------------------
# 3. Historical Attendance Sheet & Batch Save
# ------------------------------------------------------------

@training_bp.route("/club/training/<int:session_id>/attendance", methods=["GET", "POST"])
def session_attendance(session_id):
    """Display eligible players for a session date and save attendance in one transaction."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]

    session_query = """
        SELECT
            session_id,
            session_date,
            start_time,
            end_time,
            location,
            focus,
            club_id,
            (TIMESTAMP(session_date, start_time) <= NOW()) AS has_started
        FROM TRAINING_SESSION
        WHERE session_id = %s
    """
    training_session = fetch_one(session_query, (session_id,))

    if training_session is None:
        return render_template("error.html", code=404, message="Training session not found."), 404

    if training_session["club_id"] != club_id:
        message = "You do not have permission to access another club's training session."
        return render_template("error.html", code=403, message=message), 403

    # Historical eligibility: any player whose contract at this club covered session_date
    # (independent of whether the contract is currently active or later ended).
    eligible_query = """
        SELECT
            p.player_id,
            p.name,
            p.position,
            c.jersey_no,
            a.attendance_status
        FROM TRAINING_SESSION AS ts
        JOIN CONTRACT AS c
            ON c.club_id = ts.club_id
           AND c.start_date <= ts.session_date
           AND c.end_date >= ts.session_date
        JOIN PLAYER AS p
            ON p.player_id = c.player_id
        LEFT JOIN ATTENDS AS a
            ON a.player_id = p.player_id
           AND a.session_id = ts.session_id
        WHERE ts.session_id = %s
          AND ts.club_id = %s
        ORDER BY c.jersey_no ASC, p.name ASC
    """
    eligible_players = fetch_all(eligible_query, (session_id, club_id))

    if request.method == "GET":
        return render_template(
            "training_attendance.html",
            training_session=training_session,
            eligible_players=eligible_players,
            statuses=VALID_ATTENDANCE_STATUSES,
        )

    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(url_for("training.session_attendance", session_id=session_id))

    if not training_session["has_started"]:
        flash("Attendance cannot be recorded before the training session has started.", "danger")
        return redirect(url_for("training.session_attendance", session_id=session_id))

    eligible_ids = set()
    for row in eligible_players:
        eligible_ids.add(row["player_id"])

    # Validate the entire submitted batch before writing anything
    updates_to_save = []
    for key, raw_value in request.form.items():
        if not key.startswith("status_"):
            continue

        player_id_str = key[len("status_"):]
        try:
            pid = int(player_id_str)
        except ValueError:
            flash("Invalid player identifier submitted. No attendance records were saved.", "danger")
            return redirect(url_for("training.session_attendance", session_id=session_id))

        if pid not in eligible_ids:
            flash(
                "One or more submitted players are not eligible for this training session. "
                "No attendance records were saved.",
                "danger",
            )
            return redirect(url_for("training.session_attendance", session_id=session_id))

        status_val = raw_value.strip()
        # Blank ("Unmarked") entries are skipped so previously saved rows are never silently erased
        if status_val == "":
            continue

        if status_val not in VALID_ATTENDANCE_STATUSES:
            flash("Invalid attendance status submitted. No attendance records were saved.", "danger")
            return redirect(url_for("training.session_attendance", session_id=session_id))

        updates_to_save.append((pid, status_val))

    if not updates_to_save:
        flash("No attendance statuses were selected to save.", "info")
        return redirect(url_for("training.session_attendance", session_id=session_id))

    # Save all validated marks in one atomic transaction using MySQL upsert on PK (player_id, session_id)
    connection = get_db_connection()
    cursor = connection.cursor()
    try:
        connection.start_transaction()
        upsert_query = """
            INSERT INTO ATTENDS (player_id, session_id, attendance_status)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE attendance_status = VALUES(attendance_status)
        """
        for pid, status_val in updates_to_save:
            cursor.execute(upsert_query, (pid, session_id, status_val))
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Database error while saving attendance. No changes were saved.", "danger")
        return redirect(url_for("training.session_attendance", session_id=session_id))
    finally:
        cursor.close()
        connection.close()

    flash(f"Attendance saved for {len(updates_to_save)} player(s).", "success")
    return redirect(url_for("training.session_attendance", session_id=session_id))


# ------------------------------------------------------------
# 4. Player Attendance Report (Optional Date Range)
# ------------------------------------------------------------

@training_bp.route("/club/training/report")
def attendance_report():
    """Display per-player attendance summary with optional date range filtering."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    start_raw = request.args.get("start_date", "").strip()
    end_raw = request.args.get("end_date", "").strip()

    start_date = None
    end_date = None
    invalid_range = False

    if start_raw:
        try:
            start_date = date.fromisoformat(start_raw)
        except ValueError:
            flash("Invalid start date format. Please use YYYY-MM-DD.", "danger")
            invalid_range = True

    if end_raw:
        try:
            end_date = date.fromisoformat(end_raw)
        except ValueError:
            flash("Invalid end date format. Please use YYYY-MM-DD.", "danger")
            invalid_range = True

    if not invalid_range and start_date is not None and end_date is not None and start_date > end_date:
        flash("Start date cannot be after end date.", "danger")
        invalid_range = True

    report_rows = []
    if not invalid_range:
        # Count ts.session_id (not COUNT(*)) so players with 0 started sessions show 0.
        # Keep session date filters in the LEFT JOIN ON clause so players whose contract overlaps
        # the selected date range remain visible even when zero sessions started in that range.
        report_query = """
            SELECT
                p.player_id,
                p.name AS player_name,
                p.position,
                COUNT(ts.session_id) AS eligible_sessions,
                COALESCE(SUM(CASE WHEN a.attendance_status = 'Present' THEN 1 ELSE 0 END), 0) AS present_count,
                COALESCE(SUM(CASE WHEN a.attendance_status = 'Late' THEN 1 ELSE 0 END), 0) AS late_count,
                COALESCE(SUM(CASE WHEN a.attendance_status = 'Absent' THEN 1 ELSE 0 END), 0) AS absent_count
            FROM PLAYER AS p
            JOIN CONTRACT AS c
                ON c.player_id = p.player_id
            LEFT JOIN TRAINING_SESSION AS ts
                ON ts.club_id = c.club_id
               AND ts.session_date >= c.start_date
               AND ts.session_date <= c.end_date
               AND TIMESTAMP(ts.session_date, ts.start_time) <= NOW()
               AND (%s IS NULL OR ts.session_date >= %s)
               AND (%s IS NULL OR ts.session_date <= %s)
            LEFT JOIN ATTENDS AS a
                ON a.player_id = p.player_id
               AND a.session_id = ts.session_id
            WHERE c.club_id = %s
              AND (%s IS NULL OR c.end_date >= %s)
              AND (%s IS NULL OR c.start_date <= %s)
            GROUP BY p.player_id, p.name, p.position
            ORDER BY p.name ASC
        """
        raw_rows = fetch_all(
            report_query,
            (
                start_date, start_date,
                end_date, end_date,
                club_id,
                start_date, start_date,
                end_date, end_date,
            ),
        )

        for row in raw_rows:
            eligible = int(row["eligible_sessions"])
            present = int(row["present_count"])
            late = int(row["late_count"])
            absent = int(row["absent_count"])
            marked = present + late + absent
            attended = present + late
            unmarked = eligible - marked
            if marked > 0:
                percentage_display = f"{(100 * attended / marked):.2f}%"
            else:
                percentage_display = "N/A"

            report_rows.append(
                {
                    "player_id": row["player_id"],
                    "player_name": row["player_name"],
                    "position": row["position"],
                    "eligible_sessions": eligible,
                    "marked_sessions": marked,
                    "present_count": present,
                    "late_count": late,
                    "absent_count": absent,
                    "unmarked_count": unmarked,
                    "percentage_display": percentage_display,
                }
            )

    return render_template(
        "training_report.html",
        report_rows=report_rows,
        start_date=start_raw,
        end_date=end_raw,
    )
