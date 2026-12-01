-- Olist Brazilian E-Commerce schema
-- Column ORDER matches the CSV files exactly, because the loader maps by position.
-- Typos in the source headers (e.g. "lenght") are fixed here.

CREATE TABLE customers (
    customer_id              text PRIMARY KEY,   -- one per order, not per person
    customer_unique_id       text NOT NULL,      -- the real person identifier
    customer_zip_code_prefix text,
    customer_city            text,
    customer_state           text
);

CREATE TABLE sellers (
    seller_id              text PRIMARY KEY,
    seller_zip_code_prefix text,
    seller_city            text,
    seller_state           text
);

CREATE TABLE products (
    product_id                 text PRIMARY KEY,
    product_category_name      text,             -- Portuguese, may be NULL
    product_name_length        numeric,
    product_description_length numeric,
    product_photos_qty         numeric,
    product_weight_g           numeric,
    product_length_cm          numeric,
    product_height_cm          numeric,
    product_width_cm           numeric
);

CREATE TABLE product_category_translation (
    product_category_name         text PRIMARY KEY,
    product_category_name_english text
);

CREATE TABLE orders (
    order_id                      text PRIMARY KEY,
    customer_id                   text NOT NULL REFERENCES customers (customer_id),
    order_status                  text,
    order_purchase_timestamp      timestamp,
    order_approved_at             timestamp,
    order_delivered_carrier_date  timestamp,
    order_delivered_customer_date timestamp,
    order_estimated_delivery_date timestamp
);

CREATE TABLE order_items (
    order_id            text NOT NULL REFERENCES orders (order_id),
    order_item_id       integer NOT NULL,        -- 1..n position inside the order
    product_id          text NOT NULL REFERENCES products (product_id),
    seller_id           text NOT NULL REFERENCES sellers (seller_id),
    shipping_limit_date timestamp,
    price               numeric(10, 2),
    freight_value       numeric(10, 2),
    PRIMARY KEY (order_id, order_item_id)
);

CREATE TABLE order_payments (
    order_id             text NOT NULL REFERENCES orders (order_id),
    payment_sequential   integer NOT NULL,
    payment_type         text,
    payment_installments integer,
    payment_value        numeric(10, 2),
    PRIMARY KEY (order_id, payment_sequential)
);

-- review_id is NOT unique in the source data, so there is no primary key here.
CREATE TABLE order_reviews (
    review_id               text,
    order_id                text NOT NULL REFERENCES orders (order_id),
    review_score            smallint,
    review_comment_title    text,
    review_comment_message  text,
    review_creation_date    timestamp,
    review_answer_timestamp timestamp
);

-- Many duplicate rows per zip prefix in the source; kept raw, not exposed to the agent.
CREATE TABLE geolocation (
    geolocation_zip_code_prefix text,
    geolocation_lat             double precision,
    geolocation_lng             double precision,
    geolocation_city            text,
    geolocation_state           text
);

CREATE INDEX idx_orders_customer     ON orders (customer_id);
CREATE INDEX idx_orders_purchase_ts  ON orders (order_purchase_timestamp);
CREATE INDEX idx_orders_status       ON orders (order_status);
CREATE INDEX idx_items_product       ON order_items (product_id);
CREATE INDEX idx_items_seller        ON order_items (seller_id);
CREATE INDEX idx_reviews_order       ON order_reviews (order_id);
CREATE INDEX idx_customers_unique    ON customers (customer_unique_id);