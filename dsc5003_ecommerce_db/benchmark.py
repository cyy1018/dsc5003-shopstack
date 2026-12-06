#!/usr/bin/env python3
"""
Index effectiveness benchmark (DSC5003 project evaluation, report Section 6).

Runs five representative workload queries twice:
    A) WITH the full secondary indexing strategy (schema.sql)
    B) WITHOUT any secondary index (dropped, then re-created)

For each query we report the median wall-clock time of N executions and
capture EXPLAIN QUERY PLAN to evidence index (B-tree) usage vs full scans.

Usage:  python3 benchmark.py [--db shopstack.db] [--runs 30]
Outputs: report/figures/benchmark.png, report/figures/benchmark.csv,
         report/figures/query_plans.txt
"""
import argparse
import csv
import os
import sqlite3
import statistics
import time

os.makedirs("report/figures", exist_ok=True)

SECONDARY_INDEXES = [
    ("idx_customers_email",    "CREATE INDEX idx_customers_email ON customers(email)"),
    ("idx_customers_phone",    "CREATE INDEX idx_customers_phone ON customers(phone)"),
    ("idx_orders_customer",    "CREATE INDEX idx_orders_customer ON orders(customer_id, order_date)"),
    ("idx_orders_status_date", "CREATE INDEX idx_orders_status_date ON orders(status, order_date, total_amount)"),
    ("idx_items_product",      "CREATE INDEX idx_items_product ON order_items(product_id)"),
    ("idx_products_category",  "CREATE INDEX idx_products_category ON products(category_id)"),
    ("idx_products_name",      "CREATE INDEX idx_products_name ON products(name COLLATE NOCASE)"),
    ("idx_payments_order",     "CREATE INDEX idx_payments_order ON payments(order_id)"),
]

QUERIES = {
    "Q1 Point lookup:\ncustomer by phone":
        ("SELECT * FROM customers WHERE phone = ?",
         ("91234567",)),
    "Q2 Order history:\norders of one customer":
        ("SELECT order_id, order_date, status, total_amount FROM orders "
         "WHERE customer_id = ? ORDER BY order_date DESC",
         (1234,)),
    "Q3 Ops filter:\nstatus + date range":
        ("SELECT COUNT(*), SUM(total_amount) FROM orders "
         "WHERE status = 'DELIVERED' AND order_date BETWEEN '2017-11-01' AND '2017-12-31'",
         ()),
    "Q4 Product drill-down:\nlines of one product":
        ("SELECT oi.order_id, oi.quantity, oi.unit_price FROM order_items oi "
         "WHERE oi.product_id = ?",
         (7777,)),
    "Q5 Product search:\nname prefix (LIKE)":
        ("SELECT product_id, name, unit_price FROM products "
         "WHERE name LIKE 'Health%' ORDER BY name LIMIT 50",
         ()),
    "Q6 Heavy analytics:\nfull join + group-by":
        ("SELECT p.product_id, p.name, SUM(oi.quantity) AS units "
         "FROM order_items oi JOIN products p ON p.product_id = oi.product_id "
         "JOIN orders o ON o.order_id = oi.order_id "
         "WHERE o.status != 'CANCELLED' "
         "GROUP BY p.product_id ORDER BY units DESC LIMIT 10",
         ()),
}


def time_queries(db: sqlite3.Connection, runs: int) -> dict:
    out = {}
    for name, (sql, params) in QUERIES.items():
        db.execute(sql, params).fetchall()          # warm-up
        samples = []
        for _ in range(runs):
            t0 = time.perf_counter()
            db.execute(sql, params).fetchall()
            samples.append((time.perf_counter() - t0) * 1000)
        plan = db.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
        out[name] = {"median_ms": statistics.median(samples),
                     "min_ms": min(samples),
                     "plan": " | ".join(" ".join(map(str, r)) for r in plan)}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="shopstack.db")
    ap.add_argument("--runs", type=int, default=30)
    args = ap.parse_args()

    db = sqlite3.connect(args.db)
    db.execute("PRAGMA foreign_keys = ON;")

    # pick a real phone from the data so Q1 is an actual point lookup
    real_phone = db.execute(
        "SELECT phone FROM customers ORDER BY customer_id LIMIT 1 OFFSET 2500"
    ).fetchone()[0]
    QUERIES["Q1 Point lookup:\ncustomer by phone"] = (
        "SELECT * FROM customers WHERE phone = ?", (real_phone,))

    # Q3: anchor the 62-day window to each DB's latest data so both the real
    # (2016-2018) and synthetic (2024-2026) workloads measure the same thing
    from datetime import datetime, timedelta
    max_dt = datetime.fromisoformat(
        db.execute("SELECT MAX(order_date) FROM orders").fetchone()[0])
    w_end = max_dt.strftime("%Y-%m-%d")
    w_start = (max_dt - timedelta(days=61)).strftime("%Y-%m-%d")
    QUERIES["Q3 Ops filter:\nstatus + date range"] = (
        "SELECT COUNT(*), SUM(total_amount) FROM orders "
        f"WHERE status = 'DELIVERED' AND order_date BETWEEN '{w_start}' AND '{w_end}'",
        ())

    print(f"[1/3] WITH indexes ({args.runs} runs per query) ...")
    with_idx = time_queries(db, args.runs)
    db.close()

    print("[2/3] dropping secondary indexes ...")
    db = sqlite3.connect(args.db)
    for name, _ in SECONDARY_INDEXES:
        db.execute(f"DROP INDEX IF EXISTS {name}")
    db.commit()
    db.close()
    # fresh connection: bypass the driver statement cache so that both the
    # timings AND the EXPLAIN QUERY PLAN output reflect the dropped indexes
    db = sqlite3.connect(args.db)
    db.execute("PRAGMA foreign_keys = ON;")
    without_idx = time_queries(db, args.runs)
    db.close()

    print("[3/3] re-creating indexes ...")
    db = sqlite3.connect(args.db)
    for name, ddl in SECONDARY_INDEXES:
        db.execute(ddl)
    db.execute("ANALYZE;")
    db.commit()
    db.close()

    # ---- console + csv + plans ------------------------------------------
    rows = []
    print(f"\n{'Query':<46}{'no-idx (ms)':>12}{'idx (ms)':>10}{'speed-up':>10}")
    for q in QUERIES:
        a, b = without_idx[q]["median_ms"], with_idx[q]["median_ms"]
        rows.append((q, b, a, a / b if b else float("inf")))
        print(f"{q.replace(chr(10), ' '):<46}{a:>12.2f}{b:>10.2f}{a/b:>9.1f}x")

    with open("report/figures/benchmark.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["query", "with_index_ms", "without_index_ms", "speedup"])
        for q, b, a, s in rows:
            w.writerow([q.replace("\n", " "), f"{b:.3f}", f"{a:.3f}", f"{s:.1f}"])

    with open("report/figures/query_plans.txt", "w", encoding="utf-8") as f:
        for q in QUERIES:
            f.write(f"== {q.replace(chr(10),' ')} ==\n")
            f.write(f"WITH index:    {with_idx[q]['plan']}\n")
            f.write(f"WITHOUT index: {without_idx[q]['plan']}\n\n")

    # ---- chart -------------------------------------------------------------
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    db0 = sqlite3.connect(args.db)
    n_orders = db0.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    n_items = db0.execute("SELECT COUNT(*) FROM order_items").fetchone()[0]
    db0.close()

    labels = [q.split(":")[0] + "\n" + q.split(":")[1].strip().replace("\n", " ")
              for q in QUERIES]
    a = [without_idx[q]["median_ms"] for q in QUERIES]
    b = [with_idx[q]["median_ms"] for q in QUERIES]
    x = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(10, 5.4))
    ax.bar(x - 0.2, a, 0.38, label="Without secondary indexes", color="#f87171")
    ax.bar(x + 0.2, b, 0.38, label="With indexes", color="#38bdf8")
    for i, (ai, bi) in enumerate(zip(a, b)):
        s = ai / bi
        txt = f"{s:.0f}x" if s >= 1 else f"{s:.1f}x slower"
        ax.annotate(txt, (x[i] + 0.2, bi), textcoords="offset points",
                    xytext=(0, 4), ha="center", fontsize=10, fontweight="bold",
                    color="#15803d" if s >= 1 else "#b91c1c")
    ax.set_yscale("log")
    ax.set_ylabel("Median execution time (ms, log scale)")
    ax.set_title("Index effectiveness on 6 representative queries "
                 f"(real Olist dataset: {n_orders:,} orders / {n_items:,} items, "
                 "median of %d runs)" % args.runs)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.legend(loc="upper left")
    ax.grid(axis="y", alpha=0.3, which="both")
    fig.tight_layout()
    fig.savefig("report/figures/benchmark.png", dpi=160)
    print("\nWrote report/figures/benchmark.png, benchmark.csv, query_plans.txt")


if __name__ == "__main__":
    main()
