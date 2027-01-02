"""Features 6 and 9. Called by test_pitchpulse.py on its fresh test database."""

from datetime import timedelta
from decimal import Decimal
import threading

from app import app
from db import execute_write, fetch_all, fetch_one


def check_final_features(check, today, login_as, get_csrf):
    barca = app.test_client()
    madrid = app.test_client()
    arsenal = app.test_client()
    fan = app.test_client()
    other_fan = app.test_client()
    login_as(barca, "club", "barcelona@example.com")
    login_as(madrid, "club", "realmadrid@example.com")
    login_as(arsenal, "club", "arsenal@example.com")
    login_as(fan, "fan", "dhrubo@example.com")
    login_as(other_fan, "fan", "fan2@example.com")

    def post(client, path, **fields):
        fields["csrf_token"] = get_csrf(client)
        return client.post(path, data=fields, follow_redirects=True)

    # The initial order and offer belong to the sample data.
    check("Fan can view the sample jersey", "ARIF" in fan.get("/fan/orders").get_data(as_text=True))
    check("Barcelona has an incoming offer", "Pedri Gonzalez" in barca.get("/club/transfers").get_data(as_text=True))
    check("Real Madrid sees the trial", "Pedri Gonzalez" in madrid.get("/club/scouting?shortlist=1").get_data(as_text=True))

    # Roles and navigation
    public = app.test_client()
    for path in ("/club/scouting", "/club/scouting/7", "/club/transfers", "/club/products", "/club/orders"):
        check(f"Club page opens {path}", barca.get(path).status_code == 200)
        check(f"Fan blocked {path}", fan.get(path).status_code == 403)
        check(f"Login required {path}", public.get(path).status_code == 302)
    for path in ("/fan/shop", "/fan/orders"):
        check(f"Fan page opens {path}", fan.get(path).status_code == 200)
        check(f"Club blocked {path}", barca.get(path).status_code == 403)

    # Barcelona scouts Madrid's Bellingham. Each club keeps its own trial notes.
    trial = "/club/scouting/7"
    search = barca.get("/club/scouting?q=Bellingham").get_data(as_text=True)
    check("Search limits results", "Jude Bellingham" in search and "Courtois" not in search)
    barca.post(trial, data={"priority": "High"})
    post(barca, trial, priority="High", trial_result="No date")
    post(barca, trial, priority="Low", trial_date=str(today + timedelta(days=1)), trial_result="Too early")
    post(madrid, trial, priority="High")
    check("CSRF, invalid trials and own player blocked", not fetch_all("SELECT * FROM SHORTLISTS WHERE player_id = 7"))

    post(barca, trial, priority="Medium", trial_date=str(today))
    post(barca, trial, priority="High", trial_date=str(today), trial_result="Excellent", note="Private report")
    entries = fetch_all("SELECT * FROM SHORTLISTS WHERE player_id = 7")
    check("Editing a trial keeps one record", len(entries) == 1 and entries[0]["trial_result"] == "Excellent")
    check("Private notes stay private", "Private report" not in arsenal.get("/club/scouting").get_data(as_text=True))
    post(arsenal, trial, priority="Low")
    post(arsenal, trial + "/remove")
    check("Shortlist removal is club-specific", "Private report" in barca.get("/club/scouting?shortlist=1").get_data(as_text=True))

    # The fee and offer response belong to two different clubs.
    send = trial + "/offer"
    post(arsenal, send, transfer_fee="125")
    for fee in ("NaN", "-1", "1.999", "10000000000"):
        post(barca, send, transfer_fee=fee)
    barca.post(send, data={"transfer_fee": "50"})
    check("No offer without shortlist, token or valid fee", not fetch_all("SELECT * FROM TRANSFER_OFFER WHERE player_id = 7"))
    post(barca, send, transfer_fee="123.45", selling_club_id="5", buying_club_id="4")
    post(barca, send, transfer_fee="124")
    offers = fetch_all("SELECT * FROM TRANSFER_OFFER WHERE player_id = 7")
    check("No duplicate pending bid", len(offers) == 1)
    check("Club IDs from session and contract", offers[0]["buying_club_id"] == 1 and offers[0]["selling_club_id"] == 2)
    check("Unrelated club cannot read offers", "123.45" not in arsenal.get("/club/transfers").get_data(as_text=True))
    respond = "/club/transfers/2/respond"
    check("Only seller can respond", post(barca, respond, decision="Accepted").status_code == 403)
    madrid.post(respond, data={"decision": "Accepted"})
    post(madrid, respond, decision="Invalid")
    check("Bad decision leaves offer pending", fetch_one("SELECT status FROM TRANSFER_OFFER WHERE offer_id = 2")["status"] == "Pending")
    post(madrid, respond, decision="Rejected")
    post(madrid, respond, decision="Accepted")
    first = fetch_one("SELECT * FROM TRANSFER_OFFER WHERE offer_id = 2")
    check("Rejection is final and dated", first["status"] == "Rejected" and first["responded_on"] == today)

    post(barca, send, transfer_fee="200")
    post(arsenal, trial, priority="High")
    post(arsenal, send, transfer_fee="210")
    post(madrid, "/club/transfers/3/respond", decision="Accepted")
    post(arsenal, send, transfer_fee="230")
    decisions = fetch_all("SELECT status FROM TRANSFER_OFFER WHERE player_id = 7 ORDER BY offer_id")
    check("One accepted offer closes competing bids",
          [row["status"] for row in decisions] == ["Rejected", "Accepted", "Rejected"])
    check("Acceptance leaves the contract intact",
          fetch_one("SELECT club_id FROM CONTRACT WHERE player_id = 7")["club_id"] == 2)
    post(barca, "/club/scouting/6", priority="Medium")
    post(barca, "/club/scouting/6/offer", transfer_fee="100")
    post(madrid, "/club/contracts/6/end")
    post(madrid, "/club/transfers/5/respond", decision="Accepted")
    check("An ended contract cannot be used to accept a bid",
          fetch_one("SELECT status FROM TRANSFER_OFFER WHERE offer_id = 5")["status"] == "Pending")

    # Product ownership, stock and purchase prices
    products = "/club/products"
    product = dict(name="Club cap", category="Cap", size="One size", price="20.50", stock_qty="1")
    barca.post(products, data=product)
    for bad_price in ("-9", "0", "NaN", "3.333", "100000000"):
        post(barca, products, **dict(product, price=bad_price))
    post(barca, products, **dict(product, stock_qty="-1"))
    check("Invalid product submissions do not change inventory", len(fetch_all("SELECT * FROM PRODUCT")) == 3)
    post(barca, products, **product)
    check("New product is visible to fans", "Club cap" in fan.get("/fan/shop").get_data(as_text=True))

    def stock(product_id):
        return fetch_one("SELECT stock_qty FROM PRODUCT WHERE product_id = %s", (product_id,))["stock_qty"]

    post(madrid, "/club/products/1/update", price="1", add_stock="30")
    order = "/fan/shop/1/order"
    fan.post(order, data={"quantity_1": "1"})
    for invalid in (
        {}, {"quantity_1": "-1"}, {"quantity_1": "1.5"}, {"quantity_1": "1", "number_1": "100"},
        {"quantity_1": "1", "name_1": "x" * 31}, {"quantity_2": "1", "number_2": "9"},
        {"quantity_1": "1", "quantity_2": "11"}, {"quantity_3": "1"}, {"quantity_999": "1"},
        {"quantity_1": ["1", "2"]},
    ):
        post(fan, order, **invalid)
    check("Failed checkout leaves stock and orders untouched",
          stock(1) == 5 and stock(2) == 10 and len(fetch_all("SELECT * FROM `ORDER`")) == 1)
    post(fan, order, quantity_1="2", name_1="NOVA", number_1="10", quantity_2="1", price="1", fan_id="2")
    lines = fetch_all("SELECT * FROM ORDER_ITEM WHERE order_id = 2 ORDER BY item_no")
    check("One order has two numbered items", len(lines) == 2 and lines[0]["item_no"] == 1 and lines[1]["item_no"] == 2)
    check("Jersey printing saved", lines[0]["custom_name"] == "NOVA" and lines[0]["custom_number"] == 10)
    check("Price comes from the product", lines[0]["unit_price"] == Decimal("65.00"))
    check("Only ordered stock is deducted", stock(1) == 3 and stock(2) == 9 and stock(3) == 4)
    check("A different fan cannot see the order", "NOVA" not in other_fan.get("/fan/orders").get_data(as_text=True))
    check("Another club cannot see the sale", "NOVA" not in madrid.get("/club/orders").get_data(as_text=True))
    post(barca, "/club/products/1/update", price="75", add_stock="2")
    check("Restock adds to current stock", stock(1) == 5)
    check("Price changes preserve order total", "$145.50" in fan.get("/fan/orders").get_data(as_text=True))

    def status():
        return fetch_one("SELECT status FROM `ORDER` WHERE order_id = 2")["status"]

    advance = "/club/orders/2/advance"
    post(madrid, advance, status="Placed")
    post(barca, advance, status="Shipped")
    barca.post(advance, data={"status": "Placed"})
    check("Only the seller can advance an order in sequence", status() == "Placed")
    post(barca, advance, status="Placed")
    post(barca, advance, status="Placed")
    check("Repeated submission cannot skip shipping", status() == "Shipped")
    post(barca, advance, status="Shipped")
    check("Delivery is visible and does not deduct stock again",
          "Delivered" in fan.get("/fan/orders").get_data(as_text=True) and stock(1) == 5)

    # Two independent fan sessions try to buy the same last cap.
    start = threading.Barrier(2)
    results = []

    def buy_cap(client):
        start.wait(timeout=5)
        response = post(client, order, quantity_4="1")
        results.append("placed." in response.get_data(as_text=True))

    buyers = [threading.Thread(target=buy_cap, args=(client,)) for client in (fan, other_fan)]
    for buyer in buyers:
        buyer.start()
    for buyer in buyers:
        buyer.join()
    check("Only one fan gets the last unit", sorted(results) == [False, True] and stock(4) == 0)
    check("Sold-out state is visible", "Sold out" in fan.get("/fan/shop").get_data(as_text=True))
