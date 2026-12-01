#!/usr/bin/env python3
"""Run the gold SQL of eval questions and print the results, so you can verify them.

Usage:
    python evals/show_gold.py --unverified          # only questions with verified: false
    python evals/show_gold.py --ids h05,h06 --sql   # specific questions, show the SQL too
    python evals/show_gold.py --rows 20             # print more rows per question

Runs as the agent_readonly role, exactly like the eval runner does.
For questions with gold_sql_alternatives it also checks that each alternative
returns the same result as the main gold query.
"""
import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.eval_file import check_questions, load_question_file  # noqa: E402
from app.executor import Executor  # noqa: E402
from app.scoring import rows_match  # noqa: E402

QUESTIONS_PATH = ROOT / "evals" / "questions.yaml"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--ids", default="", help="comma-separated question ids")
    ap.add_argument("--unverified", action="store_true", help="only questions not yet verified")
    ap.add_argument("--rows", type=int, default=10, help="rows to print per question")
    ap.add_argument("--sql", action="store_true", help="also print the gold SQL")
    args = ap.parse_args()

    questions = load_question_file(QUESTIONS_PATH)
    problems = check_questions(questions)
    if problems:
        print("PROBLEMS IN questions.yaml:")
        for p in problems:
            print("  -", p)
        print()

    only = {i.strip() for i in args.ids.split(",") if i.strip()}
    chosen = [q for q in questions if q.get("gold_sql")]
    if only:
        chosen = [q for q in chosen if q["id"] in only]
    if args.unverified:
        chosen = [q for q in chosen if not q.get("verified")]

    executor = Executor(settings.agent_db_url, settings.max_rows)
    for q in chosen:
        print("=" * 72)
        print(f"{q['id']}  [{q['difficulty']}/{q['category']}]  verified={q.get('verified', False)}")
        print(f"Q: {q['question']}")
        if args.sql:
            print(q["gold_sql"].rstrip())
        res = executor.run(q["gold_sql"])
        if not res.ok:
            print(f"  ERROR: {res.error}\n")
            continue
        print(f"  {len(res.rows)} row(s){'  (TRUNCATED at row cap)' if res.truncated else ''}")
        print("  " + " | ".join(res.columns))
        for row in res.rows[: args.rows]:
            print("  " + " | ".join("NULL" if v is None else str(v) for v in row))
        if len(res.rows) > args.rows:
            print(f"  ... {len(res.rows) - args.rows} more")
        if not res.rows:
            print("  (empty result: is that the expected answer?)")

        for i, alt_sql in enumerate(q.get("gold_sql_alternatives", []), start=1):
            alt = executor.run(alt_sql)
            if not alt.ok:
                print(f"  ALT {i}: ERROR {alt.error}")
                continue
            same, why = rows_match(res.rows, alt.rows, bool(q.get("order_matters")))
            print(f"  ALT {i}: {'returns the same data' if same else 'DIFFERENT -> ' + why}"
                  "  (formats such as date vs 'YYYY-MM' will show as different here)")
        print()

    print(f"Checked {len(chosen)} question(s).")


if __name__ == "__main__":
    main()