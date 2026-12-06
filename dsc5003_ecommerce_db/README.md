# ShopStack — Relational-Database Powered E-commerce Order Management

DSC5003 *Storing and Retrieving Data* — Group Project, **Track 1: Database Application Development**
Team N (one-member team): Yuyang CHEN (60942377), undergraduate major: Statistics.

A full-stack order-management system whose core is a well-normalised **relational
database** (SQLite 3, WAL mode) with a measured indexing strategy and ACID
transaction control. The database is loaded with the **real Olist Brazilian
E-Commerce Public Dataset** (99,441 real marketplace orders, 2016–2018) via a
documented ETL pipeline; a synthetic 1M-order stress workload is also included
to evaluate scalability.

## Repository structure

```
schema.sql         -- DDL: 6 tables (3NF), PK/FK/CHECK constraints, 8 indexes, 1 view
app.py             -- Flask REST API + ACID order-placement transaction (the backend)
templates/index.html
                   -- single-page dashboard (analytics, orders, place order, products, customers)
etl_olist.py       -- ETL: loads the real Olist dataset (see olist_raw/ download note below)
generate_data.py   -- seeded synthetic generator for the 1M-order scalability workload
benchmark.py       -- index effectiveness experiment (with/without indexes, EXPLAIN QUERY PLAN)
diagrams.py        -- regenerates ER diagram + architecture diagram (graphviz)
report/figures/    -- generated experiment outputs (charts, CSV results, EXPLAIN plans)
requirements.txt   -- Python dependencies
```

## Data

**Primary (real) dataset** — Olist Brazilian E-Commerce Public Dataset
(Kaggle / Olist official GitHub mirror): 99,441 orders, 112,650 item lines,
103,886 payment rows, 32,951 products, 99,441 customers, placed 2016-09 → 2018-10.
Download the six CSVs into `../olist_raw/` (or adjust `--raw`):
`olist_customers_dataset.csv`, `olist_orders_dataset.csv`,
`olist_order_items_dataset.csv`, `olist_order_payments_dataset.csv`,
`olist_products_dataset.csv`, `product_category_name_translation.csv`.
What is real vs synthesised is documented in `etl_olist.py` and the report
(prices, dates, cities, statuses, baskets are real; product display names,
customer contact fields and stock are ETL conveniences — the source has none).

**Scalability workload (synthetic)** — `generate_data.py` builds a clearly-labelled
1M-order / 2.1M-item database used only for the scale experiment in report §6.3.

## Dependencies

- Python 3.10+ (tested on 3.12), SQLite 3 (bundled with Python)
- `pip install -r requirements.txt` (flask, matplotlib; graphviz only for `diagrams.py`)

## How to run

```bash
# 1a. build the database from the real Olist CSVs (~10 s)
python3 etl_olist.py
# 1b. (optional) build the 1M-order synthetic stress DB (~15-20 min, ~300 MB)
python3 generate_data.py --db shopstack_big.db

# 2. start the app
python3 app.py
#    open http://127.0.0.1:5000

# 3. reproduce the index experiment (median of N runs, writes report/figures/)
python3 benchmark.py --runs 10                          # real dataset
python3 benchmark.py --db shopstack_big.db --runs 10    # scalability workload
```

## Key features to demo

1. **Analytics dashboard** — revenue by month, category share, top customers,
   best sellers (join + aggregation queries; each shows its server-side execution time).
2. **Orders** — filter by status + date range (covering index), order detail view
   (order + items + payment join), status lifecycle updates (CHECK constraint).
3. **Place Order** — a multi-write **ACID transaction**: stock verification and
   deduction, order/items/payment insert, total maintenance; an impossible order
   (qty > stock) is rejected and **rolled back** with no partial writes.
4. **Products / Customers** — indexed prefix search (NOCASE index), point lookups,
   customer order history.

## License / originality

All code was written for this project. Libraries (Flask, Chart.js, matplotlib) are
used under their respective licenses and cited in the report.
