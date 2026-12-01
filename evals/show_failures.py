#!/usr/bin/env python3
"""Print the failed questions of an eval run in detail.

Usage:
    python evals/show_failures.py                 # latest run
    python evals/show_failures.py path/to/run.json
"""
import json
import sys
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def rows_text(rows: list[list[str]]) -> str:
    return "\n".join("    " + " | ".join(r) for r in rows) if rows else "    (none)"


def main() -> None:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        files = sorted(RESULTS_DIR.glob("run-*.json"))
        if not files:
            sys.exit("No results found in evals/results/. Run evals/run_evals.py first.")
        path = files[-1]

    data = json.loads(path.read_text(encoding="utf-8"))
    s = data["summary"]
    print(f"Run: {path.name}")
    print(f"Model: {data['model']}   Accuracy: {s['passed']}/{s['completed']}\n")

    failed = [r for r in data["results"] if not r["passed"]]
    if not failed:
        print("No failures.")
        return

    for r in failed:
        kind = "ERROR (not scored)" if r["errored"] else "FAIL"
        print("=" * 72)
        print(f"{r['id']}  [{r['difficulty']}/{r['category']}]  {kind}")
        print(f"Question : {r['question']}")
        print(f"Why      : {r['reason']}")
        print(f"Status   : {r['status']}")
        if r.get("agent_message"):
            print(f"Message  : {r['agent_message']}")
        if r.get("agent_sql"):
            print(f"Agent SQL:\n    {r['agent_sql']}")
        print("Agent rows (first 5):")
        print(rows_text(r.get("agent_rows_preview", [])))
        print("Expected rows (first 5):")
        print(rows_text(r.get("gold_rows_preview", [])))
        print()
    print(f"{len(failed)} failed question(s).")


if __name__ == "__main__":
    main()