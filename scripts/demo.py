"""Show the agent workflow offline or use --live for Gemini and PostgreSQL."""

import argparse
import sqlite3
import sys
from pathlib import Path
from dataclasses import replace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.catalog import Catalog, Column
from app.executor import ExecutionResult
from app.pipeline import TextToSQLAgent
from app.validator import SQLValidator
from scripts.ask import show, show_rows
from app.context import Conversation
from app.config import settings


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


def display_step(node, result, update):
    print(f"\n{len(result.trace):02}  {node.upper()}", flush=True)
    if node == "intent" and result.intent == "query":
        print("Schema  ·  " + ", ".join(result.context_tables))
        for definition in result.definitions:
            print(definition)
        print("Requesting SQL from Gemini…", flush=True)
    elif update.get("candidate"):
        print(update["candidate"])
    elif node == "validate" and update["route"] == "execute":
        print("Approved  ·  " + ", ".join(result.tables))
        print("Running on read-only PostgreSQL…", flush=True)
    elif node == "guard":
        print(
            "Requesting corrected SQL…"
            if update["route"] == "repair"
            else "Repair limit reached.",
            flush=True,
        )
    elif node == "execute" and result.status == "ok":
        print(result.answer)
        show_rows(result)
        for note in result.notes:
            print(note)
    elif result.message:
        print(result.message)


def live():
    agent = TextToSQLAgent.from_settings(replace(settings, cache_path=None))
    chat = Conversation(agent)
    print("Text-to-SQL Agent  /  Gemini + PostgreSQL  /  cache off")
    print("Type a question, /reset for a new chat or /quit to exit.")
    try:
        while True:
            question = input("\nAsk > ").strip()
            if not question or question == "/quit":
                break
            if question == "/reset":
                chat.history.clear()
                continue
            if len(question) > 2000:
                print("Use at most 2000 characters.")
                continue
            result = chat.ask(question, on_step=display_step)
            print(
                f"\n{result.provider_calls} provider calls  ·  {result.repairs} repairs  ·  {sum(result.timings_ms.values())} ms"
            )
    except (KeyboardInterrupt, EOFError):
        print()
    finally:
        agent.llm.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--live",
        action="store_true",
        help="Interactive Gemini and PostgreSQL workflow (uses API quota)",
    )
    modes.add_argument(
        "--step", action="store_true", help="Pause at each question and before repair"
    )
    args = parser.parse_args()
    if args.live:
        return live()
    step = args.step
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
