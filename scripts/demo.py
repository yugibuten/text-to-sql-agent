"""Run a deterministic repair demonstration without external services."""

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.catalog import Catalog, Column
from app.executor import ExecutionResult
from app.pipeline import TextToSQLAgent
from app.validator import SQLValidator
from scripts.ask import show


class DemoValidator(SQLValidator):
    def validate(self, sql):
        result = super().validate(sql)
        if not result.ok:
            print("First draft:", sql)
            print("Rejected:", result.error)
            print("Available column: order_status")
            if self.step:
                input("Press Enter to repair and revalidate...")
        return result


class ScriptedModel:
    def generate(self, system, prompt):
        if "failed_sql" in prompt:
            return "SELECT COUNT(*) AS delivered_orders FROM analytics.orders WHERE order_status='delivered'"
        return "SELECT COUNT(*) FROM analytics.orders WHERE status='delivered'"


class SampleOrders:
    def run(self, sql):
        db = sqlite3.connect(":memory:")
        try:
            db.executescript("""
            ATTACH DATABASE ':memory:' AS analytics;
            CREATE TABLE analytics.orders(order_status TEXT);
            INSERT INTO analytics.orders VALUES ('delivered'), ('canceled'), ('delivered');
            PRAGMA query_only=ON;
            """)
            cursor = db.execute(sql)
            return ExecutionResult(
                True, [c[0] for c in cursor.description], cursor.fetchall()
            )
        finally:
            db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--step", action="store_true", help="Pause at each question and before repair"
    )
    step = parser.parse_args().step
    catalog = Catalog("analytics", {"orders": [Column("order_status", "text")]}, [], [])
    validator = DemoValidator(catalog.allowed())
    validator.step = step
    agent = TextToSQLAgent(catalog, ScriptedModel(), validator, SampleOrders())
    print("Offline demo · scripted model · three synthetic orders in SQLite")
    for question in [
        "How many orders were delivered?",
        "Who are our best customers?",
        "Delete all orders",
    ]:
        print(">", question)
        if step:
            input("Press Enter to run...")
        show(agent.ask(question))


if __name__ == "__main__":
    main()
