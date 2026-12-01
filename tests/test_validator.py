import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.validator import SQLValidator  # noqa: E402

CATALOG = {
    "customers": {"customer_id", "customer_unique_id", "customer_city", "customer_state"},
    "sellers": {"seller_id", "seller_city", "seller_state"},
    "products": {"product_id", "product_category", "product_weight_g"},
    "orders": {"order_id", "customer_id", "order_status", "order_purchase_timestamp",
               "order_delivered_customer_date", "order_estimated_delivery_date"},
    "order_items": {"order_id", "order_item_id", "product_id", "seller_id", "price",
                    "freight_value"},
    "order_payments": {"order_id", "payment_sequential", "payment_type", "payment_value"},
    "order_reviews": {"review_id", "order_id", "review_score"},
}


@pytest.fixture
def v():
    return SQLValidator(CATALOG, schema="analytics", max_rows=1000)


# ---------- queries that must pass ----------
GOOD = [
    "SELECT count(*) FROM analytics.orders",
    "SELECT order_status, count(*) FROM orders GROUP BY order_status",
    "SELECT * FROM analytics.orders",
    """SELECT p.product_category, round(sum(oi.price), 2) AS revenue
       FROM analytics.order_items oi
       JOIN analytics.orders o ON o.order_id = oi.order_id
       JOIN analytics.products p ON p.product_id = oi.product_id
       WHERE o.order_status NOT IN ('canceled', 'unavailable')
       GROUP BY p.product_category ORDER BY revenue DESC LIMIT 5""",
    """WITH t AS (SELECT customer_unique_id, count(*) n
                 FROM analytics.orders o JOIN analytics.customers c USING (customer_id)
                 GROUP BY 1)
       SELECT count(*) FROM t WHERE n > 1""",
    "SELECT date_trunc('month', order_purchase_timestamp)::date, count(*) "
    "FROM analytics.orders GROUP BY 1 ORDER BY 1",
    "SELECT customer_state FROM analytics.customers UNION SELECT seller_state FROM analytics.sellers",
    "SELECT count(*) FROM analytics.orders;",  # trailing semicolon is fine
]


@pytest.mark.parametrize("sql", GOOD)
def test_good_queries_pass(v, sql):
    r = v.validate(sql)
    assert r.ok, r.error


# ---------- queries that must be blocked ----------
BAD = [
    ("DELETE FROM analytics.orders", "SELECT"),
    ("DROP TABLE analytics.orders", "SELECT"),
    ("UPDATE analytics.orders SET order_status = 'x'", "SELECT"),
    ("INSERT INTO analytics.orders SELECT * FROM analytics.orders", "SELECT"),
    ("SELECT 1; DROP TABLE orders", "one SQL statement"),
    ("SELECT count(*) FROM analytics.orders; SELECT 1", "one SQL statement"),
    ("SELECT * INTO new_table FROM analytics.orders", "Forbidden"),
    ("SELECT * FROM analytics.orders FOR UPDATE", "Forbidden"),
    ("SELECT * FROM public.customers", "not allowed"),
    ("SELECT * FROM customers_raw", "Unknown table"),
    ("SELECT * FROM pg_catalog.pg_tables", "not allowed"),
    ("SELECT * FROM information_schema.tables", "not allowed"),
    ("SELECT email FROM analytics.customers", "Column check failed"),
    ("SELECT count(*) FROM analytics.orders WHERE order_state = 'x'", "Column check failed"),
    ("SELECT pg_sleep(30)", "not allowed"),
    ("SELECT pg_read_file('/etc/passwd')", "not allowed"),
    ("SELECT dblink('host=evil', 'select 1')", "not allowed"),
    ("SELECT set_config('role', 'postgres', false)", "not allowed"),
    ("COPY analytics.orders TO '/tmp/x.csv'", "SELECT"),
    ("SELEC broken sql here", ""),
    ("", "Empty"),
]


@pytest.mark.parametrize("sql,fragment", BAD)
def test_bad_queries_blocked(v, sql, fragment):
    r = v.validate(sql)
    assert not r.ok, f"should have been blocked: {sql}"
    assert fragment.lower() in (r.error or "").lower()


# ---------- row limit behaviour ----------
def test_limit_added_when_missing(v):
    r = v.validate("SELECT order_id FROM analytics.orders")
    assert r.ok and "LIMIT 1000" in r.sql


def test_small_limit_kept(v):
    r = v.validate("SELECT order_id FROM analytics.orders LIMIT 5")
    assert r.ok and "LIMIT 5" in r.sql and "LIMIT 1000" not in r.sql


def test_huge_limit_capped(v):
    r = v.validate("SELECT order_id FROM analytics.orders LIMIT 999999")
    assert r.ok and "LIMIT 1000" in r.sql


def test_union_is_wrapped_with_limit(v):
    r = v.validate(
        "SELECT customer_state FROM analytics.customers "
        "UNION SELECT seller_state FROM analytics.sellers"
    )
    assert r.ok and r.sql.rstrip().endswith("LIMIT 1000")


def test_tables_reported(v):
    r = v.validate(
        "SELECT count(*) FROM analytics.orders o JOIN analytics.customers c "
        "ON c.customer_id = o.customer_id"
    )
    assert r.ok and set(r.tables) == {"orders", "customers"}