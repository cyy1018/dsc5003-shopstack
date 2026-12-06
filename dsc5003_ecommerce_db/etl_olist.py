#!/usr/bin/env python3
"""
ETL: load the real Olist Brazilian E-Commerce Public Dataset into the
ShopStack schema (report Section 6.1).

Source: Olist / Kaggle "Brazilian E-Commerce Public Dataset by Olist"
(99,441 real marketplace orders placed 2016-2018).

Mapping notes (documented in the report):
  * hash ids (order_id, product_id, customer_id) -> surrogate INTEGER keys;
    original hashes are preserved in products.sku for traceability.
  * Olist has no product names / customer names / emails / phones / stock:
    product display names are derived from the (translated) category;
    customer contact fields are synthesised; stock_qty is assigned
    synthetically to enable the stock-control demo. Everything else
    (prices, dates, cities, statuses, payment values, basket composition)
    is 100% real.
  * duplicate (order_id, product_id) item lines are aggregated into one
    line (quantity summed) to satisfy the composite PRIMARY KEY.
  * multi-row payment sequences are aggregated to one payment per order
    (amount = SUM, method = dominant type) to match the 1:1 settlement.
  * order status is mapped onto the schema's CHECK-constrained lifecycle.

Usage:  python3 etl_olist.py [--raw ../olist_raw] [--db shopstack.db]
"""
import argparse
import csv
import random
import sqlite3
import time
from collections import defaultdict

STATUS_MAP = {
    "delivered": "DELIVERED",
    "shipped": "SHIPPED",
    "approved": "PAID",
    "invoiced": "PAID",
    "processing": "PAID",
    "created": "PENDING",
    "canceled": "CANCELLED",
    "unavailable": "CANCELLED",
}
PAY_MAP = {
    "credit_card": "CREDIT_CARD",
    "boleto": "BOLETO",
    "voucher": "VOUCHER",
    "debit_card": "DEBIT_CARD",
}


def rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="../olist_raw")
    ap.add_argument("--db", default="shopstack.db")
    ap.add_argument("--seed", type=int, default=5003)
    args = ap.parse_args()
    rng = random.Random(args.seed)
    t0 = time.time()
    R = args.raw

    # ---- load raw CSVs ---------------------------------------------------
    print("loading CSVs ...")
    trans = {r["product_category_name"]: r["product_category_name_english"]
             for r in rows(f"{R}/product_category_name_translation.csv")}
    cats_en = sorted({v.replace("_", " ").title() for v in trans.values()}
                     | {"Unknown"})
    cat_id = {name: i + 1 for i, name in enumerate(cats_en)}

    prods_raw = list(rows(f"{R}/olist_products_dataset.csv"))
    prod_pid, products = {}, []
    for i, p in enumerate(prods_raw, 1):
        cat_en = trans.get(p["product_category_name"] or "", "")
        cat_en = cat_en.replace("_", " ").title() if cat_en else "Unknown"
        prod_pid[p["product_id"]] = i
        products.append((i, p["product_id"], cat_en, cat_id[cat_en]))

    custs_raw = list(rows(f"{R}/olist_customers_dataset.csv"))
    cust_cid, customers = {}, []
    for i, c in enumerate(custs_raw, 1):
        cust_cid[c["customer_id"]] = i
        customers.append((i, c["customer_city"].title(), c["customer_state"]))

    orders_raw = list(rows(f"{R}/olist_orders_dataset.csv"))
    order_oid, orders = {}, []
    for i, o in enumerate(orders_raw, 1):
        order_oid[o["order_id"]] = i
        orders.append((i, cust_cid[o["customer_id"]],
                       STATUS_MAP.get(o["order_status"], "PENDING"),
                       o["order_purchase_timestamp"] or "2017-01-01 00:00:00"))

    items_raw = list(rows(f"{R}/olist_order_items_dataset.csv"))
    # aggregate duplicate (order, product) lines
    agg = defaultdict(lambda: [0, 0.0])
    for it in items_raw:
        key = (order_oid[it["order_id"]], prod_pid[it["product_id"]])
        agg[key][0] += 1
        agg[key][1] = float(it["price"])        # unit price (same per line)
    items = [(o, p, q, pr) for (o, p), (q, pr) in agg.items()]

    pays_raw = list(rows(f"{R}/olist_order_payments_dataset.csv"))
    pay_amt, pay_meth = defaultdict(float), defaultdict(lambda: defaultdict(float))
    for p in pays_raw:
        if p["order_id"] not in order_oid:
            continue
        oid = order_oid[p["order_id"]]
        v = float(p["payment_value"])
        pay_amt[oid] += v
        pay_meth[oid][PAY_MAP.get(p["payment_type"], "CREDIT_CARD")] += v

    # ---- write DB ----------------------------------------------------------
    print("writing database ...")
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()
    with open("schema.sql", encoding="utf-8") as f:
        cur.executescript(f.read())
    for tbl in ["payments", "order_items", "orders", "products",
                "customers", "categories"]:
        cur.execute(f"DELETE FROM {tbl};")

    cur.executemany("INSERT INTO categories VALUES (?,?,?)",
                    [(cid, name, f"Olist category: {name}")
                     for name, cid in cat_id.items()])

    # catalogue price = last observed item price; stock is synthetic (no
    # stock data in the source dataset - documented in report)
    last_price = {}
    for o, p, q, pr in items:
        last_price[p] = pr
    cur.executemany(
        "INSERT INTO products VALUES (?,?,?,?,?,?,?)",
        [(pid, sku, f"{cat} Product {sku[:6]}", cid,
          last_price.get(pid, round(rng.uniform(20, 500), 2)),
          rng.randint(0, 300), "2016-09-04 00:00:00")
         for pid, sku, cat, cid in products])

    first_seen = {}
    for oid, cid, st, dt in orders:
        if cid not in first_seen or dt < first_seen[cid]:
            first_seen[cid] = dt
    cur.executemany(
        "INSERT INTO customers VALUES (?,?,?,?,?,?,?)",
        [(cid, f"Customer {cid:05d}", f"customer{cid:05d}@olist.example",
          f"55{rng.randint(100000000, 999999999)}", city, state,
          first_seen.get(cid, "2016-09-04 00:00:00"))
         for cid, city, state in customers])

    totals = defaultdict(float)
    for o, p, q, pr in items:
        totals[o] += q * pr
    cur.executemany(
        "INSERT INTO orders VALUES (?,?,?,?,?)",
        [(oid, cid, st, dt, round(totals[oid], 2))
         for oid, cid, st, dt in orders])
    cur.executemany("INSERT INTO order_items VALUES (?,?,?,?)", items)

    order_date = {oid: dt for oid, _, _, dt in orders}
    pay_rows = []
    for oid, amount in pay_amt.items():
        methods = pay_meth[oid]
        pay_rows.append((len(pay_rows) + 1, oid,
                         max(methods, key=methods.get),
                         round(amount, 2), order_date[oid]))
    cur.executemany("INSERT INTO payments VALUES (?,?,?,?,?)", pay_rows)

    conn.commit()
    cur.execute("ANALYZE;")
    conn.commit()
    stats = {t: cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ["categories", "products", "customers", "orders",
                       "order_items", "payments"]}
    conn.close()
    print(f"\nDone in {time.time()-t0:.1f}s -> {args.db}")
    for k, v in stats.items():
        print(f"  {k:<12} {v:>9,}")


if __name__ == "__main__":
    main()
