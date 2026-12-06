#!/usr/bin/env python3
"""
Synthetic data generator for ShopStack (DSC5003 Track 1 project).

Generates a realistically skewed e-commerce workload:
  - 20 categories, 10,000 products, 50,000 customers
  - 1,000,000 orders / ~2.1M order items / ~800,000 payments
  - Zipf-like popularity for products (a few best-sellers, long tail)
  - Seasonal order dates over 24 months (Nov/Dec peak)
Deterministic (seeded) so results are reproducible.

Usage:  python3 generate_data.py [--db shopstack.db] [--orders 100000]
"""
import argparse
import random
import sqlite3
import time
from datetime import datetime, timedelta

FIRST = ["Jason", "Emily", "Kevin", "Chloe", "Marcus", "Sophie", "Daniel", "Ivy",
         "Leo", "Mandy", "Oscar", "Fiona", "Ryan", "Gigi", "Henry", "Yuki",
         "Tom", "Ada", "Chris", "Bella", "Eric", "Coco", "Andy", "Doris"]
LAST = ["Chan", "Wong", "Li", "Zhang", "Lau", "Cheung", "Ng", "Ho", "Lam",
        "Chen", "Wang", "Liu", "Yang", "Huang", "Zhou", "Wu", "Xu", "Sun"]
CITIES = ["Hong Kong", "Kowloon", "New Territories", "Shenzhen", "Guangzhou",
          "Shanghai", "Beijing", "Taipei", "Singapore", "Tokyo"]
CATEGORIES = [
    ("Electronics", "Phones, laptops, accessories"),
    ("Home & Kitchen", "Appliances and cookware"),
    ("Books", "Printed books and textbooks"),
    ("Fashion", "Clothing and shoes"),
    ("Beauty", "Skincare and cosmetics"),
    ("Sports", "Fitness and outdoor gear"),
    ("Toys", "Toys and games"),
    ("Grocery", "Snacks and beverages"),
    ("Pet Supplies", "Food and accessories for pets"),
    ("Stationery", "Office and school supplies"),
    ("Gaming", "Consoles and video games"),
    ("Audio", "Headphones and speakers"),
    ("Camera", "Cameras and lenses"),
    ("Furniture", "Home furniture"),
    ("Health", "Supplements and personal care"),
    ("Automotive", "Car accessories"),
    ("Garden", "Tools and plants"),
    ("Baby", "Baby products"),
    ("Jewellery", "Watches and jewellery"),
    ("Office", "Office electronics"),
]
ADJECTIVES = ["Pro", "Ultra", "Mini", "Max", "Lite", "Plus", "Eco", "Smart",
              "Classic", "Premium", "Portable", "Wireless", "Vintage", "Turbo"]
NOUNS = ["Hub", "Mate", "Kit", "Set", "Pack", "Box", "Station", "Dock",
         "Series", "Edition", "Bundle", "Module", "Unit", "Device"]
PAY_METHODS = ["CREDIT_CARD", "BOLETO", "VOUCHER", "DEBIT_CARD"]
STATUS_FLOW = ["DELIVERED"] * 55 + ["SHIPPED"] * 10 + ["PAID"] * 15 + \
              ["PENDING"] * 10 + ["CANCELLED"] * 10


def season_weight(month: int) -> float:
    """Peak in Nov/Dec (Black Friday / Christmas), trough in Feb."""
    return {1: .9, 2: .6, 3: .8, 4: .8, 5: .9, 6: 1.0,
            7: 1.0, 8: 1.1, 9: 1.1, 10: 1.2, 11: 1.6, 12: 1.8}[month]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="shopstack.db")
    ap.add_argument("--orders", type=int, default=1_000_000)
    ap.add_argument("--customers", type=int, default=50_000)
    ap.add_argument("--products", type=int, default=10_000)
    ap.add_argument("--seed", type=int, default=5003)
    args = ap.parse_args()

    rng = random.Random(args.seed)
    t0 = time.time()
    conn = sqlite3.connect(args.db)
    cur = conn.cursor()
    cur.execute("PRAGMA foreign_keys = ON;")
    cur.execute("PRAGMA journal_mode = WAL;")

    with open("schema.sql", encoding="utf-8") as f:
        cur.executescript(f.read())

    # Wipe previous data (idempotent regeneration)
    for tbl in ["payments", "order_items", "orders", "products", "customers", "categories"]:
        cur.execute(f"DELETE FROM {tbl};")

    # ---- categories ---------------------------------------------------
    cur.executemany(
        "INSERT INTO categories(category_id, name, description) VALUES (?,?,?)",
        [(i + 1, n, d) for i, (n, d) in enumerate(CATEGORIES)])

    # ---- products (Zipf-ish price tiers) ------------------------------
    products = []
    for pid in range(1, args.products + 1):
        name = f"{rng.choice(ADJECTIVES)} {rng.choice(CATEGORIES)[0].split()[0]} " \
               f"{rng.choice(NOUNS)} {rng.randint(100, 999)}"
        price = round(rng.choice([rng.uniform(5, 50), rng.uniform(50, 300),
                                  rng.uniform(300, 2000)]), 2)
        products.append((pid, f"SKU-{pid:06d}", name, rng.randint(1, len(CATEGORIES)),
                         price, rng.randint(0, 500)))
    cur.executemany(
        "INSERT INTO products(product_id, sku, name, category_id, unit_price, stock_qty)"
        " VALUES (?,?,?,?,?,?)", products)

    # product popularity weights ~ Zipf
    weights = [1.0 / (i ** 0.8) for i in range(1, args.products + 1)]
    total_w = sum(weights)
    weights = [w / total_w for w in weights]
    cum = []
    s = 0.0
    for w in weights:
        s += w
        cum.append(s)

    def pick_product() -> int:
        x = rng.random()
        lo, hi = 0, len(cum) - 1
        while lo < hi:  # binary search over CDF
            mid = (lo + hi) // 2
            if cum[mid] < x:
                lo = mid + 1
            else:
                hi = mid
        return lo + 1

    # ---- customers ------------------------------------------------------
    customers, used_emails = [], set()
    for cid in range(1, args.customers + 1):
        fn, ln = rng.choice(FIRST), rng.choice(LAST)
        email = f"{fn.lower()}.{ln.lower()}{rng.randint(1, 9999)}@example.com"
        while email in used_emails:
            email = f"{fn.lower()}.{ln.lower()}{rng.randint(1, 99999)}@example.com"
        used_emails.add(email)
        reg = datetime(2024, 1, 1) + timedelta(days=rng.randint(0, 690))
        customers.append((cid, f"{fn} {ln}", email,
                          f"9{rng.randint(1000000, 9999999)}",
                          rng.choice(CITIES), "Hong Kong",
                          reg.strftime("%Y-%m-%d %H:%M:%S")))
    cur.executemany(
        "INSERT INTO customers(customer_id, name, email, phone, city, country, registered_at)"
        " VALUES (?,?,?,?,?,?,?)", customers)

    # ---- orders + items + payments --------------------------------------
    # Build a date pool weighted by seasonality over 24 months.
    start = datetime(2024, 11, 1)
    days, dweights = [], []
    for d in range(730):
        dt = start + timedelta(days=d)
        days.append(dt)
        dweights.append(season_weight(dt.month))
    dtotal = sum(dweights)
    dcum, s = [], 0.0
    for w in dweights:
        s += w / dtotal
        dcum.append(s)

    def pick_date() -> datetime:
        x = rng.random()
        lo, hi = 0, len(dcum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if dcum[mid] < x:
                lo = mid + 1
            else:
                hi = mid
        return days[lo] + timedelta(hours=rng.randint(0, 23), minutes=rng.randint(0, 59))

    price_of = {p[0]: p[4] for p in products}
    batch_o, batch_i, batch_p = [], [], []
    pid_counter = 1
    for oid in range(1, args.orders + 1):
        cid = rng.randint(1, args.customers)
        status = rng.choice(STATUS_FLOW)
        odate = pick_date()
        n_items = min(5, max(1, int(rng.expovariate(0.6)) + 1))
        chosen = set()
        total = 0.0
        while len(chosen) < n_items:
            chosen.add(pick_product())
        for pid in chosen:
            qty = min(3, max(1, int(rng.expovariate(1.2)) + 1))
            price = price_of[pid]
            total += qty * price
            batch_i.append((oid, pid, qty, price))
        batch_o.append((oid, cid, status, odate.strftime("%Y-%m-%d %H:%M:%S"),
                        round(total, 2)))
        if status in ("PAID", "SHIPPED", "DELIVERED"):
            paid_at = odate + timedelta(minutes=rng.randint(1, 120))
            batch_p.append((pid_counter, oid, rng.choice(PAY_METHODS),
                            round(total, 2), paid_at.strftime("%Y-%m-%d %H:%M:%S")))
            pid_counter += 1
        if oid % 10000 == 0:
            cur.executemany("INSERT INTO orders VALUES (?,?,?,?,?)", batch_o)
            cur.executemany("INSERT INTO order_items VALUES (?,?,?,?)", batch_i)
            cur.executemany("INSERT INTO payments VALUES (?,?,?,?,?)", batch_p)
            batch_o, batch_i, batch_p = [], [], []
            print(f"  ... {oid:>7,} orders", flush=True)
    if batch_o:
        cur.executemany("INSERT INTO orders VALUES (?,?,?,?,?)", batch_o)
        cur.executemany("INSERT INTO order_items VALUES (?,?,?,?)", batch_i)
        cur.executemany("INSERT INTO payments VALUES (?,?,?,?,?)", batch_p)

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
