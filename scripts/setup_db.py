#!/usr/bin/env python3
"""Create the 'ecommerce' database and run sql/01_*.sql and sql/02_*.sql.

Works with any local Postgres (no Docker, no psql needed).

Usage:
    python scripts/setup_db.py

Connection comes from ADMIN_DATABASE_URL, a superuser connection to the
default 'postgres' database, for example:
    postgresql://postgres:YOUR_PASSWORD@localhost:5432/postgres
"""
import os
import sys
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

ADMIN_DSN = os.environ.get(
    "ADMIN_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/postgres"
)
DB_NAME = "ecommerce"
SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
SCRIPTS = ["01_schema.sql", "02_views_and_readonly_role.sql"]


def main() -> None:
    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,)
        ).fetchone()
        if exists:
            sys.exit(
                f"Database '{DB_NAME}' already exists. Drop it first to start over:\n"
                f"  DROP DATABASE {DB_NAME};"
            )
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DB_NAME)))
        print(f"Created database '{DB_NAME}'")

    target_dsn = make_conninfo(ADMIN_DSN, dbname=DB_NAME)
    with psycopg.connect(target_dsn, autocommit=True) as conn:
        for name in SCRIPTS:
            conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))
            print(f"Ran {name}")

    print("Setup complete. Next: python scripts/load_data.py")


if __name__ == "__main__":
    main()