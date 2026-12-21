#!/usr/bin/env python3
"""Load the CSV files into Postgres with COPY.

Usage:
    python scripts/load_data.py [data_dir]

data_dir defaults to ./data and must contain the 9 CSV files.
Connection string comes from DATABASE_URL (defaults to the docker-compose setup).
The script is safe to re-run: it truncates all tables before loading.
"""
import os
import sys
from pathlib import Path

import psycopg

DSN = os.environ.get(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/ecommerce"
)
DATA_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else "data")

# (table, csv file, columns in CSV order). Order here respects foreign keys.
TABLES = [
    ("customers", "customers_dataset.csv",
     ["customer_id", "customer_unique_id", "customer_zip_code_prefix",
      "customer_city", "customer_state"]),
    ("sellers", "sellers_dataset.csv",
     ["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"]),
    ("products", "products_dataset.csv",
     ["product_id", "product_category_name", "product_name_length",
      "product_description_length", "product_photos_qty", "product_weight_g",
      "product_length_cm", "product_height_cm", "product_width_cm"]),
    ("product_category_translation", "product_category_name_translation.csv",
     ["product_category_name", "product_category_name_english"]),
    ("orders", "orders_dataset.csv",
     ["order_id", "customer_id", "order_status", "order_purchase_timestamp",
      "order_approved_at", "order_delivered_carrier_date",
      "order_delivered_customer_date", "order_estimated_delivery_date"]),
    ("order_items", "order_items_dataset.csv",
     ["order_id", "order_item_id", "product_id", "seller_id",
      "shipping_limit_date", "price", "freight_value"]),
    ("order_payments", "order_payments_dataset.csv",
     ["order_id", "payment_sequential", "payment_type",
      "payment_installments", "payment_value"]),
    ("order_reviews", "order_reviews_dataset.csv",
     ["review_id", "order_id", "review_score", "review_comment_title",
      "review_comment_message", "review_creation_date",
      "review_answer_timestamp"]),
    ("geolocation", "geolocation_dataset.csv",
     ["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng",
      "geolocation_city", "geolocation_state"]),
]


def resolve_csv(directory: Path, filename: str) -> Path:
    """Accept an exact filename or a single dataset-prefixed export."""
    exact = directory / filename
    if exact.is_file():
        return exact
    matches = [p for p in directory.glob(f"*_{filename}") if p.is_file()]
    if len(matches) != 1:
        sys.exit(f"Expected one file ending in {filename} in {directory}, found {len(matches)}")
    return matches[0]


def main() -> None:
    files = {name: resolve_csv(DATA_DIR, name) for _, name, _ in TABLES}

    with psycopg.connect(DSN) as conn:
        with conn.cursor() as cur:
            all_tables = ", ".join(t for t, _, _ in TABLES)
            cur.execute(f"TRUNCATE {all_tables} CASCADE")

            for table, filename, cols in TABLES:
                copy_sql = (
                    f"COPY {table} ({', '.join(cols)}) FROM STDIN "
                    "WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"
                )
                with cur.copy(copy_sql) as copy, open(files[filename], "rb") as f:
                    while chunk := f.read(1 << 20):
                        copy.write(chunk)
                cur.execute(f"SELECT count(*) FROM {table}")
                print(f"{table:32s} {cur.fetchone()[0]:>10,d} rows")

        conn.commit()
        conn.autocommit = True
        conn.execute("ANALYZE")

    print("Done.")


if __name__ == "__main__":
    main()