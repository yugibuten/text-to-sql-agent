#!/usr/bin/env python3
"""Ask the Stage 1 agent a question from the terminal.

Usage:
    python scripts/ask.py "How many orders were delivered?"
    python scripts/ask.py            # interactive mode (empty line to quit)
    python scripts/ask.py --schema   # print the schema prompt sent to the model
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.pipeline import AgentResult, TextToSQLAgent  # noqa: E402

MAX_PRINT_ROWS = 20


def show(r: AgentResult) -> None:
    print(f"\nstatus : {r.status}")
    if r.sql:
        print(f"sql    :\n{r.sql}")
    if r.message:
        print(f"note   : {r.message}")
    if r.status == "ok":
        widths = [
            max(len(str(c)), *(len(_fmt(row[i])) for row in r.rows[:MAX_PRINT_ROWS]), 1)
            for i, c in enumerate(r.columns)
        ]
        print("\n" + " | ".join(str(c).ljust(w) for c, w in zip(r.columns, widths)))
        print("-+-".join("-" * w for w in widths))
        for row in r.rows[:MAX_PRINT_ROWS]:
            print(" | ".join(_fmt(v).ljust(w) for v, w in zip(row, widths)))
        extra = len(r.rows) - MAX_PRINT_ROWS
        if extra > 0:
            print(f"... {extra} more rows")
        if r.truncated:
            print("(result truncated at the row cap)")
    print(f"timings: {r.timings_ms}\n")


def _fmt(value) -> str:
    return "NULL" if value is None else str(value)


def main() -> None:
    agent = TextToSQLAgent.from_settings()
    args = sys.argv[1:]
    if args == ["--schema"]:
        print(agent.catalog.to_prompt())
        return
    if args:
        show(agent.ask(" ".join(args)))
        return
    while True:
        question = input("question> ").strip()
        if not question:
            break
        show(agent.ask(question))


if __name__ == "__main__":
    main()