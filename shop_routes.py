"""Feature 9. Club inventory, fan checkout and order tracking."""

from decimal import Decimal

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
import mysql.connector

from auth_routes import check_access, is_valid_csrf
from db import execute_write, fetch_all, get_db_connection
from form_values import read_count, read_money

shop_bp = Blueprint("shop", __name__)
CATEGORIES = ("Jersey", "Scarf", "Cap", "Other")
MAX_PRICE = Decimal("99999999.99")


# 1. Clubs list products and add stock.

def validate_product(form):
    if not 1 <= len(form["name"]) <= 100:
        return "Product names must have 1 to 100 characters."
    if form["category"] not in CATEGORIES:
        return "Choose a product category."
    if not 1 <= len(form["size"]) <= 20:
        return "Enter a size or use One size."
    if not read_money(form["price"], MAX_PRICE):
        return "Enter a positive price with at most two decimal places."
    if read_count(form["stock_qty"]) is None:
        return "Stock must be a non-negative whole number."
    return None


@shop_bp.route("/club/products", methods=["GET", "POST"])
def products():
    access_error = check_access("club")
    if access_error:
        return access_error

    club_id = session["user_id"]
    form = {}
    if request.method == "POST":
        if not is_valid_csrf():
            flash("Invalid form submission.", "danger")
            return redirect(url_for("shop.products"))

        form = {
            "name": request.form.get("name", "").strip(),
            "category": request.form.get("category", ""),
            "size": request.form.get("size", "").strip(),
            "price": request.form.get("price", "").strip(),
            "stock_qty": request.form.get("stock_qty", "").strip(),
        }
        error = validate_product(form)
        if error:
            flash(error, "danger")
        else:
            execute_write(
                """
                INSERT INTO PRODUCT (name, category, size, price, stock_qty, club_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (form["name"], form["category"], form["size"], Decimal(form["price"]),
                 int(form["stock_qty"]), club_id),
            )
            flash("Product listed.", "success")
            return redirect(url_for("shop.products"))

    inventory = fetch_all(
        "SELECT product_id, name, category, size, price, stock_qty FROM PRODUCT "
        "WHERE club_id = %s ORDER BY name, size",
        (club_id,),
    )
    return render_template("products.html", products=inventory, categories=CATEGORIES, form=form)


@shop_bp.route("/club/products/<int:product_id>/update", methods=["POST"])
def update_product(product_id):
    """Add new units to the current stock so a stale form cannot undo a sale."""
    access_error = check_access("club")
    if access_error:
        return access_error

    back = url_for("shop.products")
    price = read_money(request.form.get("price", ""), MAX_PRICE)
    extra = read_count(request.form.get("add_stock", "0"))
    if not is_valid_csrf() or not price or extra is None:
        flash("Check the price and number of new units.", "danger")
        return redirect(back)

    changed = execute_write(
        """
        UPDATE PRODUCT SET price = %s, stock_qty = stock_qty + %s
        WHERE product_id = %s AND club_id = %s AND stock_qty <= %s
        """,
        (price, extra, product_id, session["user_id"], 4294967295 - extra),
    )
    if changed:
        flash("Inventory updated.", "success")
    else:
        flash("No change made. Check the product and stock limit.", "warning")
    return redirect(back)


# 2. Each form places one order with one club.

def read_items(form, products):
    """Read quantity_12, name_12 and number_12 for product 12, for example."""
    product_ids = {str(product["product_id"]) for product in products}
    for field in form:
        if field.startswith(("quantity_", "name_", "number_")):
            product_id = field.split("_", 1)[1]
            if product_id not in product_ids or len(form.getlist(field)) != 1:
                return None, "Invalid product selection. Reload the shop."

    items = []
    for product in products:
        product_id = product["product_id"]
        quantity = read_count(form.get(f"quantity_{product_id}", "0"))
        name = form.get(f"name_{product_id}", "").strip()
        number = form.get(f"number_{product_id}", "").strip()

        if quantity is None:
            return None, "Quantities must be non-negative whole numbers."
        if quantity == 0:
            if name or number:
                return None, "Enter a quantity for the personalized jersey."
            continue
        if quantity > product["stock_qty"]:
            return None, f"Insufficient stock for {product['name']}."
        if (name or number) and product["category"] != "Jersey":
            return None, "Only jerseys can be personalized."
        if len(name) > 30:
            return None, "Jersey names can have up to 30 characters."
        if number and not read_count(number, 99):
            return None, "Jersey numbers must be between 1 and 99."

        items.append((product_id, quantity, product["price"], name or None, int(number) if number else None))

    if not items:
        return None, "Select at least one item."
    return items, None


def save_order(cursor, fan_id, items):
    """The order and all item rows share one transaction with the stock changes."""
    cursor.execute("INSERT INTO `ORDER` (fan_id) VALUES (%s)", (fan_id,))
    order_id = cursor.lastrowid
    item_no = 1
    for product_id, quantity, price, name, number in items:
        # Store the purchase price so later price changes do not rewrite history.
        cursor.execute(
            """
            INSERT INTO ORDER_ITEM
                (order_id, item_no, quantity, unit_price, custom_name, custom_number, product_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (order_id, item_no, quantity, price, name, number, product_id),
        )
        cursor.execute(
            "UPDATE PRODUCT SET stock_qty = stock_qty - %s WHERE product_id = %s",
            (quantity, product_id),
        )
        item_no += 1
    return order_id


@shop_bp.route("/fan/shop")
def shop():
    access_error = check_access("fan")
    if access_error:
        return access_error

    products = fetch_all(
        """
        SELECT p.product_id, p.name, p.category, p.size, p.price, p.stock_qty,
               c.club_id, c.name AS club_name
        FROM PRODUCT AS p
        JOIN CLUB AS c ON c.club_id = p.club_id
        ORDER BY c.name, p.name, p.size
        """
    )
    # Keep the alphabetical order from SQL and give each club its own checkout.
    club_products = {}
    for product in products:
        club_id = product["club_id"]
        if club_id not in club_products:
            club_products[club_id] = []
        club_products[club_id].append(product)
    return render_template("shop.html", club_products=club_products)


@shop_bp.route("/fan/shop/<int:club_id>/order", methods=["POST"])
def place_order(club_id):
    access_error = check_access("fan")
    if access_error:
        return access_error

    back = url_for("shop.shop")
    if not is_valid_csrf():
        flash("Invalid form submission.", "danger")
        return redirect(back)

    connection = get_db_connection()
    cursor = connection.cursor(dictionary=True)
    try:
        connection.start_transaction()
        # Lock before checking quantity so two fans cannot buy the last unit.
        cursor.execute(
            """
            SELECT product_id, name, category, price, stock_qty
            FROM PRODUCT WHERE club_id = %s ORDER BY product_id FOR UPDATE
            """,
            (club_id,),
        )
        products = cursor.fetchall()
        items, error = read_items(request.form, products)
        if error:
            connection.rollback()
            flash(error, "danger")
            return redirect(back)

        order_id = save_order(cursor, session["user_id"], items)
        connection.commit()
    except mysql.connector.Error:
        connection.rollback()
        flash("Order could not be saved. No stock was deducted.", "danger")
        return redirect(back)
    finally:
        cursor.close()
        connection.close()

    flash(f"Order #{order_id} placed.", "success")
    return redirect(url_for("shop.my_orders"))


# 3. Fans follow their orders. Clubs manage orders for their own products.

def get_orders(club_id=None, fan_id=None):
    """An order belongs to a fan directly and to a club through its products."""
    query = """
        SELECT o.order_id, o.order_date, o.status, f.name AS fan_name, c.name AS club_name,
               p.name, p.size, i.quantity, i.unit_price, i.custom_name, i.custom_number,
               i.quantity * i.unit_price AS subtotal
        FROM `ORDER` AS o
        JOIN FAN AS f ON f.fan_id = o.fan_id
        JOIN ORDER_ITEM AS i ON i.order_id = o.order_id
        JOIN PRODUCT AS p ON p.product_id = i.product_id
        JOIN CLUB AS c ON c.club_id = p.club_id
    """
    if club_id is not None:
        query += " WHERE c.club_id = %s"
        params = (club_id,)
    else:
        query += " WHERE o.fan_id = %s"
        params = (fan_id,)
    query += " ORDER BY o.order_id DESC, i.item_no"

    orders = {}
    for row in fetch_all(query, params):
        order_id = row["order_id"]
        if order_id not in orders:
            orders[order_id] = {
                "order_id": order_id,
                "date": row["order_date"],
                "status": row["status"],
                "fan": row["fan_name"],
                "club": row["club_name"],
                "lines": [],
                "total": 0,
            }
        orders[order_id]["lines"].append(row)
        orders[order_id]["total"] += row["subtotal"]
    return orders.values()


@shop_bp.route("/fan/orders")
def my_orders():
    access_error = check_access("fan")
    if access_error:
        return access_error
    orders = get_orders(fan_id=session["user_id"])
    return render_template("orders.html", orders=orders, is_club=False)


@shop_bp.route("/club/orders")
def club_orders():
    access_error = check_access("club")
    if access_error:
        return access_error
    orders = get_orders(club_id=session["user_id"])
    return render_template("orders.html", orders=orders, is_club=True)


@shop_bp.route("/club/orders/<int:order_id>/advance", methods=["POST"])
def advance_order(order_id):
    access_error = check_access("club")
    if access_error:
        return access_error

    back = url_for("shop.club_orders")
    current = request.form.get("status")
    if not is_valid_csrf() or current not in ("Placed", "Shipped"):
        flash("Invalid order update.", "danger")
        return redirect(back)

    next_status = "Shipped" if current == "Placed" else "Delivered"
    # Check the old status as well as ownership. A double click cannot skip a step.
    changed = execute_write(
        """
        UPDATE `ORDER` AS o
        SET o.status = %s
        WHERE o.order_id = %s AND o.status = %s
          AND EXISTS (
              SELECT 1 FROM ORDER_ITEM AS i
              JOIN PRODUCT AS p ON p.product_id = i.product_id
              WHERE i.order_id = o.order_id AND p.club_id = %s
          )
        """,
        (next_status, order_id, current, session["user_id"]),
    )
    if changed:
        flash(f"Order marked {next_status}.", "success")
    else:
        flash("This order is unavailable or its status has changed.", "warning")
    return redirect(back)
