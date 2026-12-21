#!/usr/bin/env python3
"""Run the eval set through the agent and score it.

Usage:
    python evals/run_evals.py --label baseline
    python evals/run_evals.py --ids e01,m02        # only some questions
    python evals/run_evals.py --sleep 4            # pause between questions (rate limits)
    python evals/run_evals.py --all                # include questions with verified: false

Each run is saved to evals/results/ and compared with the previous run, so every
change you make to the agent shows up as fixed / regressed questions.
"""

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.context import EXAMPLES
from app.eval_file import check_questions, load_question_file  # noqa: E402
from app.executor import Executor  # noqa: E402
from app.pipeline import TextToSQLAgent  # noqa: E402
from app.prompts import REPAIR, SYSTEM_PROMPT  # noqa: E402
from app.scoring import score_question, summarize  # noqa: E402

QUESTIONS_PATH = ROOT / "evals" / "questions.yaml"
RESULTS_DIR = ROOT / "evals" / "results"


class RecordingExecutor:
    """Wraps the agent's executor and records every SQL string it is asked to run."""

    def __init__(self, inner: Executor):
        self.inner = inner
        self.calls: list[str] = []

    def run(self, sql: str):
        self.calls.append(sql)
        return self.inner.run(sql)


def load_questions(only_ids: set[str] | None, include_unverified: bool) -> list[dict]:
    questions = load_question_file(QUESTIONS_PATH)
    problems = check_questions(questions)
    if problems:
        sys.exit("Fix questions.yaml first:\n  - " + "\n  - ".join(problems))
    skipped = [
        q["id"] for q in questions if not q.get("verified") and not include_unverified
    ]
    if skipped:
        print(
            f"Skipping unverified questions: {', '.join(skipped)} (use --all to include)"
        )
    questions = [q for q in questions if q.get("verified") or include_unverified]
    if only_ids:
        questions = [q for q in questions if q["id"] in only_ids]
    return questions


def latest_previous_run() -> dict | None:
    files = sorted(RESULTS_DIR.glob("run-*.json"))
    return json.loads(files[-1].read_text(encoding="utf-8")) if files else None


def pct(rate) -> str:
    return "n/a" if rate is None else f"{rate * 100:.0f}%"


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    ap.add_argument(
        "--label", default="", help="short name for this run, e.g. baseline"
    )
    ap.add_argument("--ids", default="", help="comma-separated question ids")
    ap.add_argument(
        "--sleep", type=float, default=0.0, help="seconds to wait between questions"
    )
    ap.add_argument("--all", action="store_true", help="include unverified questions")
    args = ap.parse_args()

    only = {i.strip() for i in args.ids.split(",") if i.strip()} or None
    questions = load_questions(only, args.all)
    if not questions:
        sys.exit("No questions to run.")

    agent = TextToSQLAgent.from_settings()
    recorder = RecordingExecutor(agent.executor)
    agent.executor = recorder
    gold_executor = Executor(settings.agent_db_url, settings.max_rows)
    fingerprint = hashlib.sha256(
        (
            SYSTEM_PROMPT
            + REPAIR
            + str([(q, sql) for q, _, sql in EXAMPLES])
            + str(settings.schema_top_k)
            + agent.catalog.to_prompt()
        ).encode()
    ).hexdigest()[:8]

    print(
        f"\nRunning {len(questions)} questions | model={agent.llm.model} | prompt={fingerprint}\n"
    )
    results: list[dict] = []
    for q in questions:
        recorder.calls.clear()
        start = time.perf_counter()
        res = agent.ask(q["question"])
        elapsed = round((time.perf_counter() - start) * 1000)
        executed = list(recorder.calls)
        gold = gold_executor.run(q["gold_sql"]) if q.get("gold_sql") else None
        alts = [gold_executor.run(sql) for sql in q.get("gold_sql_alternatives", [])]
        verdict = score_question(q, res, gold, executed, alts)

        results.append(
            {
                "id": q["id"],
                "category": q["category"],
                "difficulty": q["difficulty"],
                "expected": q["expected_behavior"],
                "question": q["question"],
                "passed": verdict.passed,
                "errored": verdict.errored,
                "reason": verdict.reason,
                "status": res.status,
                "agent_sql": res.sql,
                "agent_message": res.message,
                "agent_rows_preview": [[str(v) for v in row] for row in res.rows[:5]],
                "gold_rows_preview": [
                    [str(v) for v in row] for row in (gold.rows[:5] if gold else [])
                ],
                "latency_ms": elapsed,
                "repairs": res.repairs,
                "generations": res.generations,
                "provider_calls": res.provider_calls,
                "cache_hits": res.cache_hits,
                "errors": res.errors,
                "trace": res.trace,
            }
        )
        mark = "ERROR" if verdict.errored else ("PASS " if verdict.passed else "FAIL ")
        print(f"{mark} {q['id']:<4} {q['category']:<13} {verdict.reason[:78]}")
        if args.sleep:
            time.sleep(args.sleep)

    summary = summarize(results)
    complete = [r for r in results if not r["errored"]]
    repaired = [r for r in complete if r["repairs"]]
    summary.update(
        first_pass_accuracy=sum(r["passed"] and not r["repairs"] for r in complete)
        / len(complete)
        if complete
        else None,
        repair_success_rate=sum(r["passed"] for r in repaired) / len(repaired)
        if repaired
        else None,
        repaired_cases=len(repaired),
        provider_calls=sum(r["provider_calls"] for r in results),
        cache_hits=sum(r["cache_hits"] for r in results),
        mean_generations=sum(r["generations"] for r in results) / len(results),
        mean_latency_ms=sum(r["latency_ms"] for r in results) / len(results),
    )
    print(
        f"First pass {pct(summary['first_pass_accuracy'])} | Repair success {pct(summary['repair_success_rate'])} | Provider calls {summary['provider_calls']}"
    )
    previous = latest_previous_run()

    print("\n" + "=" * 60)
    print(
        f"Accuracy           : {summary['passed']}/{summary['completed']} ({pct(summary['accuracy'])})"
    )
    print(
        f"Execution accuracy : {pct(summary['execution_accuracy'])}  (questions with a gold answer)"
    )
    print(f"Median latency     : {summary['p50_latency_ms']} ms")
    if summary["errored"]:
        print(
            f"WARNING: {summary['errored']} question(s) could not be scored (LLM outage or bad gold SQL). "
            "Re-run; answered questions come from the cache."
        )
    for title, key in (
        ("By category", "by_category"),
        ("By difficulty", "by_difficulty"),
        ("By expected behavior", "by_behavior"),
    ):
        print(f"\n{title}")
        for name, s in summary[key].items():
            print(f"  {name:<14} {s['passed']}/{s['total']}  {pct(s['rate'])}")

    if previous:
        before = {r["id"]: r for r in previous["results"] if not r["errored"]}
        fixed = [
            r["id"]
            for r in results
            if r["passed"] and r["id"] in before and not before[r["id"]]["passed"]
        ]
        broke = [
            r["id"]
            for r in results
            if not r["errored"]
            and not r["passed"]
            and r["id"] in before
            and before[r["id"]]["passed"]
        ]
        summary["regressions"] = broke
        prev_acc = previous["summary"]["accuracy"]
        print(
            f"\nvs previous run ({previous.get('label') or previous['timestamp']}): "
            f"{pct(prev_acc)} -> {pct(summary['accuracy'])}"
        )
        print(f"  fixed    : {', '.join(fixed) or '-'}")
        print(f"  regressed: {', '.join(broke) or '-'}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    name = f"run-{stamp}" + (f"-{args.label}" if args.label else "") + ".json"
    (RESULTS_DIR / name).write_text(
        json.dumps(
            {
                "timestamp": stamp,
                "label": args.label,
                "model": agent.llm.model,
                "prompt_fingerprint": fingerprint,
                "summary": summary,
                "results": results,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nSaved evals/results/{name}\n")


if __name__ == "__main__":
    main()
