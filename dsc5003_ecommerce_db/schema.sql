-- =====================================================================
-- DSC5003 Group Project (Track 1) - ShopStack Order Management System
-- Relational schema (3NF) with integrity constraints and indexing.
-- Engine: SQLite 3 (portable ANSI SQL; runs unchanged on MySQL/Postgres
-- with minor type substitutions).
-- =====================================================================

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- Entity: CATEGORY  (product taxonomy, self-contained lookup table)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS categories (
    category_id   INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL UNIQUE,
    description   TEXT
);

-- ---------------------------------------------------------------------
-- Entity: PRODUCT
--   unit_price is the CURRENT catalogue price. The historical price
--   actually charged is frozen in order_items.unit_price (see below),
--   which avoids update anomalies when catalogue prices change.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS products (
    product_id    INTEGER PRIMARY KEY,
    sku           TEXT    NOT NULL UNIQUE,
    name          TEXT    NOT NULL,
    category_id   INTEGER NOT NULL REFERENCES categories(category_id),
    unit_price    REAL    NOT NULL CHECK (unit_price >= 0),
    stock_qty     INTEGER NOT NULL CHECK (stock_qty >= 0),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------
-- Entity: CUSTOMER
--   email is a natural alternative key -> UNIQUE constraint.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS customers (
    customer_id   INTEGER PRIMARY KEY,
    name          TEXT    NOT NULL,
    email         TEXT    NOT NULL UNIQUE,
    phone         TEXT,
    city          TEXT,
    country       TEXT    NOT NULL DEFAULT 'Hong Kong',
    registered_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------
-- Entity: ORDERS  (weak-ish entity of CUSTOMER; 1-N relationship "places")
--   status lifecycle: PENDING -> PAID -> SHIPPED -> DELIVERED / CANCELLED
--   total_amount is derived from order_items but stored (and maintained
--   transactionally) as a deliberate, controlled denormalisation for
--   fast lookups; see report Section 5.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS orders (
    order_id      INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(customer_id),
    status        TEXT    NOT NULL DEFAULT 'PENDING'
                  CHECK (status IN ('PENDING','PAID','SHIPPED','DELIVERED','CANCELLED')),
    order_date    TEXT    NOT NULL DEFAULT (datetime('now')),
    total_amount  REAL    NOT NULL DEFAULT 0 CHECK (total_amount >= 0)
);

-- ---------------------------------------------------------------------
-- Relationship: ORDER_ITEM (M-N between ORDERS and PRODUCT, with attrs)
--   Composite primary key (order_id, product_id).
--   unit_price here is the price AT PURCHASE TIME (frozen snapshot).
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS order_items (
    order_id      INTEGER NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
    product_id    INTEGER NOT NULL REFERENCES products(product_id),
    quantity      INTEGER NOT NULL CHECK (quantity > 0),
    unit_price    REAL    NOT NULL CHECK (unit_price >= 0),
    PRIMARY KEY (order_id, product_id)
);

-- ---------------------------------------------------------------------
-- Entity: PAYMENT  (1-1 with ORDERS; an order has at most one payment)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS payments (
    payment_id    INTEGER PRIMARY KEY,
    order_id      INTEGER NOT NULL UNIQUE REFERENCES orders(order_id),
    method        TEXT    NOT NULL
                  CHECK (method IN ('CREDIT_CARD','BOLETO','VOUCHER','DEBIT_CARD')),
    amount        REAL    NOT NULL CHECK (amount >= 0),
    paid_at       TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- ---------------------------------------------------------------------
-- INDEXING STRATEGY (report Section 5.3)
-- Rationale per index:
--  idx_customers_email      : login / customer lookup by email (point query)
--  idx_customers_phone      : customer-service lookup by phone number
--  idx_orders_customer      : "my orders" page, join orders<->customers
--  idx_orders_status_date   : ops dashboard filter by status + date range
--                             (covering: includes total_amount)
--  idx_items_product        : best-seller aggregation, join items<->products
--  idx_products_category    : catalogue browsing by category
--  idx_products_name        : product search (LIKE prefix search)
--  idx_payments_order       : order detail page -> payment record
-- ---------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_customers_email    ON customers(email);
CREATE INDEX IF NOT EXISTS idx_customers_phone    ON customers(phone);
CREATE INDEX IF NOT EXISTS idx_orders_customer    ON orders(customer_id, order_date);
-- COVERING index: lets status/date dashboards be answered from the index
-- alone (COUNT + SUM(total_amount) without touching the table).
CREATE INDEX IF NOT EXISTS idx_orders_status_date ON orders(status, order_date, total_amount);
CREATE INDEX IF NOT EXISTS idx_items_product      ON order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_products_category  ON products(category_id);
-- NOCASE collation so case-insensitive LIKE prefix search can use the index
CREATE INDEX IF NOT EXISTS idx_products_name      ON products(name COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_payments_order     ON payments(order_id);

-- ---------------------------------------------------------------------
-- VIEW: order summary (external schema / logical data independence)
-- ---------------------------------------------------------------------
CREATE VIEW IF NOT EXISTS v_order_summary AS
SELECT o.order_id,
       o.order_date,
       o.status,
       c.name          AS customer_name,
       c.email         AS customer_email,
       COUNT(oi.product_id)            AS distinct_items,
       SUM(oi.quantity * oi.unit_price) AS computed_total
FROM orders o
JOIN customers  c  ON c.customer_id = o.customer_id
JOIN order_items oi ON oi.order_id   = o.order_id
GROUP BY o.order_id;
