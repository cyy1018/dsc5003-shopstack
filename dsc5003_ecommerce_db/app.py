#!/usr/bin/env python3
"""
ShopStack - E-commerce Order Management System (DSC5003 Track 1).

Three-tier architecture:
    Browser (presentation)  ->  Flask REST API (application)  ->  SQLite (data)

Run:  python3 app.py            then open http://127.0.0.1:5000
"""
import sqlite3
import time
from contextlib import closing

from flask import Flask, g, jsonify, request, send_from_directory

DB_PATH = "shopstack.db"
app = Flask(__name__, static_folder="static", template_folder="templates")


# ---------------------------------------------------------------------------
# DB helpers
# ---------------------------------------------------------------------------
def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON;")
        # READ COMMITTED-ish behaviour; WAL improves read/write concurrency
        g.db.execute("PRAGMA journal_mode = WAL;")
    return g.db


@app.teardown_appcontext
def close_db(exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def rows(cur) -> list:
    return [dict(r) for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# Presentation tier
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return send_from_directory("templates", "index.html")


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------
@app.get("/api/customers")
def list_customers():
    q = request.args.get("q", "").strip()
    db = get_db()
    if q:  # point lookup / prefix search - exercises idx_customers_email
        cur = db.execute(
            "SELECT * FROM customers WHERE email LIKE ? OR name LIKE ? LIMIT 50",
            (q + "%", "%" + q + "%"))
    else:
        cur = db.execute("SELECT * FROM customers ORDER BY customer_id LIMIT 50")
    return jsonify(rows(cur))


@app.get("/api/customers/<int:cid>")
def customer_detail(cid: int):
    db = get_db()
    cust = db.execute("SELECT * FROM customers WHERE customer_id=?", (cid,)).fetchone()
    if not cust:
        return jsonify({"error": "customer not found"}), 404
    orders = db.execute(
        """SELECT order_id, order_date, status, total_amount
           FROM orders WHERE customer_id=? ORDER BY order_date DESC LIMIT 100""",
        (cid,))
    return jsonify({"customer": dict(cust), "orders": rows(orders)})


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------
@app.get("/api/products")
def list_products():
    q = request.args.get("q", "").strip()
    cat = request.args.get("category", type=int)
    db = get_db()
    sql = """SELECT p.*, c.name AS category_name FROM products p
             JOIN categories c ON c.category_id = p.category_id"""
    cond, params = [], []
    if q:
        cond.append("p.name LIKE ?")
        params.append(q + "%")          # prefix match can use idx_products_name
    if cat:
        cond.append("p.category_id = ?")
        params.append(cat)
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY p.product_id LIMIT 100"
    return jsonify(rows(db.execute(sql, params)))


@app.get("/api/categories")
def list_categories():
    return jsonify(rows(get_db().execute("SELECT * FROM categories ORDER BY name")))


# ---------------------------------------------------------------------------
# Orders - read side
# ---------------------------------------------------------------------------
@app.get("/api/orders")
def list_orders():
    db = get_db()
    status = request.args.get("status")
    date_from = request.args.get("from")
    date_to = request.args.get("to")
    sql = "SELECT * FROM v_order_summary"
    cond, params = [], []
    if status:
        cond.append("status = ?")
        params.append(status)
    if date_from:
        cond.append("order_date >= ?")
        params.append(date_from)
    if date_to:
        cond.append("order_date <= ?")
        params.append(date_to + " 23:59:59")
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY order_date DESC LIMIT 200"
    return jsonify(rows(db.execute(sql, params)))


@app.get("/api/orders/<int:oid>")
def order_detail(oid: int):
    db = get_db()
    order = db.execute(
        """SELECT o.*, c.name AS customer_name, c.email AS customer_email
           FROM orders o JOIN customers c ON c.customer_id=o.customer_id
           WHERE o.order_id=?""", (oid,)).fetchone()
    if not order:
        return jsonify({"error": "order not found"}), 404
    items = db.execute(
        """SELECT oi.product_id, p.name, oi.quantity, oi.unit_price,
                  oi.quantity*oi.unit_price AS line_total
           FROM order_items oi JOIN products p ON p.product_id=oi.product_id
           WHERE oi.order_id=?""", (oid,))
    payment = db.execute("SELECT * FROM payments WHERE order_id=?", (oid,)).fetchone()
    return jsonify({"order": dict(order), "items": rows(items),
                    "payment": dict(payment) if payment else None})


# ---------------------------------------------------------------------------
# Orders - write side (TRANSACTIONS, report Section 5.4)
# ---------------------------------------------------------------------------
@app.post("/api/orders")
def place_order():
    """
    Place an order as ONE ACID transaction:
        1. lock & verify stock for every line         (consistency)
        2. decrement stock                            (atomic with 3-5)
        3. insert order + items + payment
        4. update denormalised orders.total_amount
    Any failure -> ROLLBACK, nothing is persisted (atomicity).
    """
    data = request.get_json(force=True)
    cid = data.get("customer_id")
    lines = data.get("items", [])          # [{product_id, quantity}]
    method = data.get("method", "CREDIT_CARD")
    if not cid or not lines:
        return jsonify({"error": "customer_id and items are required"}), 400

    db = get_db()
    try:
        db.execute("BEGIN IMMEDIATE;")     # acquire write lock up-front
        if not db.execute("SELECT 1 FROM customers WHERE customer_id=?",
                          (cid,)).fetchone():
            raise ValueError("customer does not exist")

        total = 0.0
        checked = []
        for ln in lines:
            pid, qty = int(ln["product_id"]), int(ln["quantity"])
            if qty <= 0:
                raise ValueError(f"invalid quantity for product {pid}")
            p = db.execute("SELECT unit_price, stock_qty FROM products "
                           "WHERE product_id=?", (pid,)).fetchone()
            if not p:
                raise ValueError(f"product {pid} does not exist")
            if p["stock_qty"] < qty:
                raise ValueError(
                    f"insufficient stock for product {pid} "
                    f"(have {p['stock_qty']}, need {qty})")
            checked.append((pid, qty, p["unit_price"]))
            total += qty * p["unit_price"]

        cur = db.execute(
            "INSERT INTO orders(customer_id, status) VALUES (?, 'PENDING')", (cid,))
        oid = cur.lastrowid
        for pid, qty, price in checked:
            db.execute("INSERT INTO order_items VALUES (?,?,?,?)",
                       (oid, pid, qty, price))
            db.execute("UPDATE products SET stock_qty = stock_qty - ? "
                       "WHERE product_id=?", (qty, pid))
        db.execute("UPDATE orders SET total_amount=? WHERE order_id=?",
                   (round(total, 2), oid))
        db.execute("INSERT INTO payments(order_id, method, amount) VALUES (?,?,?)",
                   (oid, method, round(total, 2)))
        db.execute("UPDATE orders SET status='PAID' WHERE order_id=?", (oid,))
        db.commit()
        return jsonify({"order_id": oid, "total_amount": round(total, 2),
                        "status": "PAID"}), 201
    except ValueError as e:
        db.rollback()
        return jsonify({"error": str(e), "rolled_back": True}), 409
    except sqlite3.Error as e:
        db.rollback()
        return jsonify({"error": f"database error: {e}", "rolled_back": True}), 500


@app.patch("/api/orders/<int:oid>/status")
def update_status(oid: int):
    new = request.get_json(force=True).get("status", "")
    allowed = {"PENDING", "PAID", "SHIPPED", "DELIVERED", "CANCELLED"}
    if new not in allowed:
        return jsonify({"error": f"status must be one of {sorted(allowed)}"}), 400
    db = get_db()
    cur = db.execute("UPDATE orders SET status=? WHERE order_id=?", (new, oid))
    db.commit()
    if cur.rowcount == 0:
        return jsonify({"error": "order not found"}), 404
    return jsonify({"order_id": oid, "status": new})


# ---------------------------------------------------------------------------
# Analytics (meaningful complex queries, report Section 5.5)
# ---------------------------------------------------------------------------
@app.get("/api/analytics/revenue-by-month")
def revenue_by_month():
    """Multi-table join + aggregation + date bucketing."""
    t0 = time.perf_counter()
    res = rows(get_db().execute(
        """SELECT strftime('%Y-%m', o.order_date) AS month,
                  COUNT(DISTINCT o.order_id)      AS orders,
                  ROUND(SUM(oi.quantity * oi.unit_price), 2) AS revenue
           FROM orders o JOIN order_items oi ON oi.order_id = o.order_id
           WHERE o.status != 'CANCELLED'
           GROUP BY month ORDER BY month"""))
    return jsonify({"data": res, "elapsed_ms": (time.perf_counter() - t0) * 1000})


@app.get("/api/analytics/top-customers")
def top_customers():
    """Join + nested aggregation + ranking."""
    t0 = time.perf_counter()
    res = rows(get_db().execute(
        """SELECT c.customer_id, c.name, c.email,
                  COUNT(o.order_id)            AS num_orders,
                  ROUND(SUM(o.total_amount),2) AS lifetime_value
           FROM customers c JOIN orders o ON o.customer_id = c.customer_id
           WHERE o.status != 'CANCELLED'
           GROUP BY c.customer_id
           ORDER BY lifetime_value DESC LIMIT 10"""))
    return jsonify({"data": res, "elapsed_ms": (time.perf_counter() - t0) * 1000})


@app.get("/api/analytics/top-products")
def top_products():
    t0 = time.perf_counter()
    res = rows(get_db().execute(
        """SELECT p.product_id, p.name, cat.name AS category,
                  SUM(oi.quantity)                       AS units_sold,
                  ROUND(SUM(oi.quantity*oi.unit_price),2) AS revenue
           FROM order_items oi
           JOIN products p   ON p.product_id = oi.product_id
           JOIN categories cat ON cat.category_id = p.category_id
           JOIN orders o     ON o.order_id = oi.order_id
           WHERE o.status != 'CANCELLED'
           GROUP BY p.product_id
           ORDER BY units_sold DESC LIMIT 10"""))
    return jsonify({"data": res, "elapsed_ms": (time.perf_counter() - t0) * 1000})


@app.get("/api/analytics/category-share")
def category_share():
    t0 = time.perf_counter()
    res = rows(get_db().execute(
        """SELECT cat.name AS category,
                  ROUND(SUM(oi.quantity*oi.unit_price),2) AS revenue
           FROM order_items oi
           JOIN products p     ON p.product_id = oi.product_id
           JOIN categories cat ON cat.category_id = p.category_id
           JOIN orders o       ON o.order_id = oi.order_id
           WHERE o.status != 'CANCELLED'
           GROUP BY cat.category_id ORDER BY revenue DESC"""))
    return jsonify({"data": res, "elapsed_ms": (time.perf_counter() - t0) * 1000})


@app.get("/api/analytics/summary")
def summary():
    db = get_db()
    out = {}
    for key, sql in {
        "customers": "SELECT COUNT(*) FROM customers",
        "products": "SELECT COUNT(*) FROM products",
        "orders": "SELECT COUNT(*) FROM orders",
        "revenue": "SELECT ROUND(SUM(total_amount),2) FROM orders "
                   "WHERE status != 'CANCELLED'",
        "avg_basket": "SELECT ROUND(AVG(total_amount),2) FROM orders "
                      "WHERE status != 'CANCELLED'",
    }.items():
        out[key] = db.execute(sql).fetchone()[0]
    return jsonify(out)


if __name__ == "__main__":
    with closing(sqlite3.connect(DB_PATH)):
        pass
    app.run(host="127.0.0.1", port=5000, debug=False)
