-- Curated views: the agent only ever sees the "analytics" schema.
-- Free-text review comments, zip codes and raw geolocation are deliberately left out.

CREATE SCHEMA IF NOT EXISTS analytics;

CREATE OR REPLACE VIEW analytics.customers AS
SELECT customer_id, customer_unique_id, customer_city, customer_state
FROM public.customers;

CREATE OR REPLACE VIEW analytics.sellers AS
SELECT seller_id, seller_city, seller_state
FROM public.sellers;

CREATE OR REPLACE VIEW analytics.products AS
SELECT p.product_id,
       COALESCE(t.product_category_name_english, p.product_category_name) AS product_category,
       p.product_photos_qty,
       p.product_weight_g,
       p.product_length_cm,
       p.product_height_cm,
       p.product_width_cm
FROM public.products p
LEFT JOIN public.product_category_translation t
       ON t.product_category_name = p.product_category_name;

CREATE OR REPLACE VIEW analytics.orders AS
SELECT order_id, customer_id, order_status,
       order_purchase_timestamp, order_approved_at,
       order_delivered_carrier_date, order_delivered_customer_date,
       order_estimated_delivery_date
FROM public.orders;

CREATE OR REPLACE VIEW analytics.order_items AS
SELECT order_id, order_item_id, product_id, seller_id,
       shipping_limit_date, price, freight_value
FROM public.order_items;

CREATE OR REPLACE VIEW analytics.order_payments AS
SELECT order_id, payment_sequential, payment_type,
       payment_installments, payment_value
FROM public.order_payments;

CREATE OR REPLACE VIEW analytics.order_reviews AS
SELECT review_id, order_id, review_score, review_creation_date
FROM public.order_reviews;

-- Read-only role used by the agent. CHANGE THE PASSWORD outside local development.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent_readonly') THEN
        CREATE ROLE agent_readonly LOGIN PASSWORD 'change_me';
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO agent_readonly', current_database());
END
$$;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA analytics TO agent_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO agent_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA analytics GRANT SELECT ON TABLES TO agent_readonly;

ALTER ROLE agent_readonly SET search_path = analytics;
ALTER ROLE agent_readonly SET statement_timeout = '10s';
ALTER ROLE agent_readonly SET default_transaction_read_only = on;