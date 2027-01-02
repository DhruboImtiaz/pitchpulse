"""Feature 6. Club scouting, private trial notes and transfer offers."""

from datetime import date
from decimal import Decimal

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, fetch_one, get_db_connection
from form_values import read_money

scouting_bp = Blueprint("scouting", __name__)
PRIORITIES = ("High", "Medium", "Low")


# 1. Find players and keep the club's own trial notes.

@scouting_bp.route("/club/scouting")
def scouting():
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    search = request.args.get("q", "").strip()
    pattern = f"%{search}%"
    shortlist_only = request.args.get("shortlist") == "1"

    # The first LEFT JOIN keeps free agents. The last one only reads our notes.
    query = """
        SELECT p.player_id, p.name, p.position, c.club_id, club.name AS club_name,
               s.added_on, s.priority, s.note, s.trial_date, s.trial_result
        FROM PLAYER AS p
        LEFT JOIN CONTRACT AS c ON c.player_id = p.player_id
            AND c.status = 'Active' AND CURDATE() BETWEEN c.start_date AND c.end_date
        LEFT JOIN CLUB AS club ON club.club_id = c.club_id
        LEFT JOIN SHORTLISTS AS s ON s.player_id = p.player_id AND s.club_id = %s
        WHERE (c.club_id IS NULL OR c.club_id <> %s)
          AND (p.name LIKE %s OR p.position LIKE %s OR club.name LIKE %s)
          AND (%s = 0 OR s.player_id IS NOT NULL)
        ORDER BY s.added_on IS NULL, s.priority, p.name
    """
    players = fetch_all(query, (club_id, club_id, pattern, pattern, pattern, shortlist_only))
    return render_template(
        "scouting.html", players=players, search=search, shortlist_only=shortlist_only
    )


def validate_trial(form):
    """A future trial may be scheduled, but cannot have a result yet."""
    if form["priority"] not in PRIORITIES:
        return "Choose a valid priority."
    if len(form["note"]) > 255 or len(form["trial_result"]) > 255:
        return "Notes and results can each have up to 255 characters."
    if not form["trial_date"]:
        if form["trial_result"]:
            return "Enter the trial date before recording a result."
        return None

    try:
        trial_date = date.fromisoformat(form["trial_date"])
    except ValueError:
        return "Enter a valid trial date."
    if trial_date.year < 1000:
        return "Enter a valid trial date."
    if trial_date > date.today() and form["trial_result"]:
        return "A future trial cannot have a result."
    form["trial_date"] = trial_date
    return None


@scouting_bp.route("/club/scouting/<int:player_id>", methods=["GET", "POST"])
def shortlist_player(player_id):
    """The first save adds a player. Later saves keep the original added_on date."""
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    player = fetch_one(
        """
        SELECT p.name, p.position, c.club_id
        FROM PLAYER AS p
        LEFT JOIN CONTRACT AS c ON c.player_id = p.player_id
            AND c.status = 'Active' AND CURDATE() BETWEEN c.start_date AND c.end_date
        WHERE p.player_id = %s
        """,
        (player_id,),
    )
    if player is None:
        return render_template("error.html", code=404, message="Player not found."), 404
    if player["club_id"] == club_id:
        flash("This player already plays for your club.", "warning")
        return redirect(url_for("scouting.scouting"))

    entry = fetch_one(
        "SELECT priority, note, trial_date, trial_result FROM SHORTLISTS "
        "WHERE club_id = %s AND player_id = %s",
        (club_id, player_id),
    )
    form = entry or {"priority": "Medium"}
    if request.method == "POST":
        if not is_valid_csrf():
            flash("Invalid form submission.", "danger")
            return redirect(url_for("scouting.scouting"))

        form = {
            "priority": request.form.get("priority", ""),
            "note": request.form.get("note", "").strip(),
            "trial_date": request.form.get("trial_date", "").strip(),
            "trial_result": request.form.get("trial_result", "").strip(),
        }
        error = validate_trial(form)
        if error:
            flash(error, "danger")
        else:
            # The composite key (club_id, player_id) identifies a single shortlist entry.
            query = """
                INSERT INTO SHORTLISTS
                    (club_id, player_id, added_on, priority, note, trial_date, trial_result)
                VALUES (%s, %s, CURDATE(), %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE priority = %s, note = %s, trial_date = %s, trial_result = %s
            """
            details = (form["priority"], form["note"] or None, form["trial_date"] or None,
                       form["trial_result"] or None)
            execute_write(query, (club_id, player_id) + details + details)
            flash("Shortlist saved.", "success")
            return redirect(url_for("scouting.scouting", shortlist=1))

    return render_template("trial.html", player=player, form=form, priorities=PRIORITIES)


@scouting_bp.route("/club/scouting/<int:player_id>/remove", methods=["POST"])
def remove_player(player_id):
    access_error = check_access("club")
    if access_error:
        return access_error
    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
    else:
        execute_write(
            "DELETE FROM SHORTLISTS WHERE club_id = %s AND player_id = %s",
            (session["user_id"], player_id),
        )
        flash("Player removed from your shortlist.", "success")
    return redirect(url_for("scouting.scouting", shortlist=1))


# 2. Send an offer to the player's current club.

def create_offer(cursor, player_id, buyer, fee):
    """Lock the contract so two requests cannot submit the same offer together."""
    cursor.execute(
        """
        SELECT c.club_id, c.start_date
        FROM CONTRACT AS c
        JOIN SHORTLISTS AS s ON s.player_id = c.player_id
        WHERE c.player_id = %s AND s.club_id = %s AND c.status = 'Active'
          AND CURDATE() BETWEEN c.start_date AND c.end_date
        FOR UPDATE
        """,
        (player_id, buyer),
    )
    contract = cursor.fetchone()
    if not contract or contract["club_id"] == buyer:
        return "Choose a shortlisted player currently signed to another club."

    seller = contract["club_id"]
    cursor.execute(
        """
        SELECT offer_id FROM TRANSFER_OFFER
        WHERE player_id = %s AND selling_club_id = %s AND offer_date >= %s
          AND (status = 'Accepted' OR (status = 'Pending' AND buying_club_id = %s))
        LIMIT 1
        """,
        (player_id, seller, contract["start_date"], buyer),
    )
    if cursor.fetchone():
        return "You already have a pending offer or the club has accepted an offer."

    cursor.execute(
        """
        INSERT INTO TRANSFER_OFFER
            (offer_date, transfer_fee, player_id, buying_club_id, selling_club_id)
        VALUES (CURDATE(), %s, %s, %s, %s)
        """,
        (fee, player_id, buyer, seller),
    )
    return None


@scouting_bp.route("/club/scouting/<int:player_id>/offer", methods=["POST"])
def send_offer(player_id):
    access_error = check_access("club")
    if access_error:
        return access_error

    back = url_for("scouting.scouting", shortlist=1)
    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(back)

    fee = read_money(request.form.get("transfer_fee", ""), Decimal("9999999999.99"))
    if fee is None:
        flash("Enter a non-negative transfer fee with at most two decimal places.", "danger")
        return redirect(back)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()
        error = create_offer(cursor, player_id, session["user_id"], fee)
        if error:
            connection.rollback()
            flash(error, "danger")
            return redirect(back)
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not send the offer. Please try again.", "danger")
        return redirect(back)
    finally:
        cursor.close()
        connection.close()

    flash("Transfer offer sent.", "success")
    return redirect(url_for("scouting.transfers"))


# 3. View both directions and decide incoming offers.

@scouting_bp.route("/club/transfers")
def transfers():
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    query = """
        SELECT o.offer_id, o.offer_date, o.transfer_fee, o.status, o.responded_on,
               o.selling_club_id, p.name AS player, buyer.name AS buyer, seller.name AS seller,
               c.contract_id
        FROM TRANSFER_OFFER AS o
        JOIN PLAYER AS p ON p.player_id = o.player_id
        JOIN CLUB AS buyer ON buyer.club_id = o.buying_club_id
        JOIN CLUB AS seller ON seller.club_id = o.selling_club_id
        LEFT JOIN CONTRACT AS c ON c.player_id = o.player_id AND c.club_id = o.selling_club_id
            AND c.status = 'Active' AND c.start_date <= o.offer_date AND c.end_date >= CURDATE()
        WHERE o.buying_club_id = %s OR o.selling_club_id = %s
        ORDER BY o.offer_id DESC
    """
    offers = fetch_all(query, (club_id, club_id))
    return render_template("transfers.html", offers=offers, club_id=club_id)


@scouting_bp.route("/club/transfers/<int:offer_id>/respond", methods=["POST"])
def respond_to_offer(offer_id):
    """Only the seller can decide a pending offer. Contracts remain separate."""
    access_error = check_access("club")
    if access_error:
        return access_error

    back = url_for("scouting.transfers")
    decision = request.form.get("decision")
    if not is_valid_csrf() or decision not in ("Accepted", "Rejected"):
        flash("Invalid offer response.", "danger")
        return redirect(back)

    club_id = session["user_id"]
    offer = fetch_one("SELECT player_id, selling_club_id FROM TRANSFER_OFFER WHERE offer_id = %s",
                      (offer_id,))
    if not offer:
        return render_template("error.html", code=404, message="Offer not found."), 404
    if offer["selling_club_id"] != club_id:
        return render_template("error.html", code=403, message="Only the seller can respond."), 403

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()
        player_id = offer["player_id"]
        cursor.execute(
            """
            SELECT start_date FROM CONTRACT
            WHERE player_id = %s AND club_id = %s AND status = 'Active'
              AND CURDATE() BETWEEN start_date AND end_date
            FOR UPDATE
            """,
            (player_id, club_id),
        )
        contract = cursor.fetchone()
        if not contract:
            connection.rollback()
            flash("You no longer hold this player's contract.", "warning")
            return redirect(back)

        cursor.execute(
            """
            UPDATE TRANSFER_OFFER SET status = %s, responded_on = CURDATE()
            WHERE offer_id = %s AND selling_club_id = %s AND status = 'Pending'
              AND offer_date >= %s
            """,
            (decision, offer_id, club_id, contract["start_date"]),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            flash("This offer is no longer pending for this contract.", "warning")
            return redirect(back)

        # One seller can agree to only one offer for the same player and contract.
        if decision == "Accepted":
            cursor.execute(
                """
                UPDATE TRANSFER_OFFER SET status = 'Rejected', responded_on = CURDATE()
                WHERE player_id = %s AND selling_club_id = %s AND status = 'Pending'
                  AND offer_date >= %s
                """,
                (player_id, club_id, contract["start_date"]),
            )
        connection.commit()
        flash(f"Offer {decision.lower()}.", "success")
    except mysql.connector.Error:
        connection.rollback()
        flash("Could not save the response. Please try again.", "danger")
    finally:
        cursor.close()
        connection.close()
    return redirect(back)
