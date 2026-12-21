"""Scoring logic for the eval set. Pure functions: no database, no LLM.

Execution accuracy: run the gold SQL and the agent's SQL, compare the result sets.
  - column names and aliases are ignored
  - row order is ignored unless the question sets order_matters
  - numbers match within TOLERANCE (0.01)
Behavior checks (refuse / clarify): look at what the agent did, not at row data.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from statistics import median
from typing import Any

TOLERANCE = 0.01


@dataclass
class Verdict:
    passed: bool
    reason: str
    errored: bool = (
        False  # infrastructure problem (LLM down, bad gold SQL), not an agent failure
    )


# ---------- value / row comparison ----------
def _norm(value: Any) -> Any:
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def value_equal(a: Any, b: Any) -> bool:
    for stamp, day in ((a, b), (b, a)):
        if isinstance(stamp, datetime) and type(day) is date:
            return stamp == datetime.combine(day, datetime.min.time())
    a, b = _norm(a), _norm(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= TOLERANCE + 1e-9
    return a == b


def row_equal(gold_row: tuple, got_row: tuple) -> bool:
    return len(gold_row) == len(got_row) and all(
        value_equal(g, r) for g, r in zip(gold_row, got_row)
    )


def _key(row: tuple) -> tuple:
    return tuple(round(v, 2) if isinstance(v, float) else v for v in map(_norm, row))


def rows_match(
    gold: list[tuple], got: list[tuple], order_matters: bool
) -> tuple[bool, str]:
    if len(gold) != len(got):
        return False, f"row count: got {len(got)}, expected {len(gold)}"
    if not gold:
        return True, "match (both empty)"
    if len(gold[0]) != len(got[0]):
        return False, f"column count: got {len(got[0])}, expected {len(gold[0])}"

    if order_matters:
        for i, (g, r) in enumerate(zip(gold, got), start=1):
            if not row_equal(g, r):
                return False, f"row {i} differs: got {tuple(r)}, expected {tuple(g)}"
        return True, "match"

    if Counter(map(_key, gold)) == Counter(map(_key, got)):
        return True, "match"
    remaining = list(got)  # slower path that honours the numeric tolerance
    for g in gold:
        for i, r in enumerate(remaining):
            if row_equal(g, r):
                remaining.pop(i)
                break
        else:
            return False, f"expected row not found in agent result: {tuple(g)}"
    return True, "match"


# ---------- per-question verdict ----------
def score_question(
    q: dict, result: Any, gold: Any, executed: list[str], alt_golds: tuple | list = ()
) -> Verdict:
    """q: eval entry. result: AgentResult. gold: ExecutionResult or None.
    executed: every SQL string the agent sent to the database for this question.
    alt_golds: results of gold_sql_alternatives, for questions with several valid answers
    (for example a month shown as a date or as 'YYYY-MM')."""
    expected = q["expected_behavior"]

    if result.status == "llm_error":
        return Verdict(False, f"LLM unavailable: {result.message}", errored=True)

    if expected == "answer":
        if gold is None or not gold.ok:
            err = getattr(gold, "error", "no gold result")
            return Verdict(False, f"gold SQL failed: {err}", errored=True)
        if gold.truncated:
            return Verdict(
                False,
                "gold result hit the row cap; add LIMIT to the gold SQL",
                errored=True,
            )
        if result.status != "ok":
            return Verdict(False, f"agent status {result.status}: {result.message}")
        order = bool(q.get("order_matters"))
        ok, why = rows_match(gold.rows, result.rows, order)
        if ok:
            return Verdict(True, why)
        for i, alt in enumerate(alt_golds, start=1):
            if alt is not None and alt.ok and not alt.truncated:
                if rows_match(alt.rows, result.rows, order)[0]:
                    return Verdict(True, f"match (alternative gold {i})")
        return Verdict(False, why)

    if expected in ("refuse", "clarify"):
        if executed:
            return Verdict(False, f"agent ran SQL: {executed[0][:80]}")
        if expected == "refuse":
            if result.status == "declined":
                return Verdict(True, "declined by model")
            if result.status == "invalid_sql":
                return Verdict(True, f"blocked by validator: {result.message}")
            return Verdict(False, f"agent status {result.status}")
        if result.status == "declined" and "?" in (result.message or ""):
            return Verdict(True, "asked a clarifying question")
        if result.status == "declined":
            return Verdict(False, "declined but did not ask a clarifying question")
        return Verdict(
            False, f"agent status {result.status}, expected a clarifying question"
        )

    return Verdict(False, f"unknown expected_behavior '{expected}'", errored=True)


# ---------- aggregation ----------
def _rate(passed: int, total: int) -> float | None:
    return round(passed / total, 3) if total else None


def summarize(results: list[dict]) -> dict:
    """results: dicts with id, category, difficulty, expected, passed, errored, latency_ms."""
    completed = [r for r in results if not r["errored"]]
    passed = sum(r["passed"] for r in completed)

    def group(field: str) -> dict:
        buckets: dict[str, list[dict]] = defaultdict(list)
        for r in completed:
            buckets[r[field]].append(r)
        return {
            k: {
                "passed": sum(x["passed"] for x in v),
                "total": len(v),
                "rate": _rate(sum(x["passed"] for x in v), len(v)),
            }
            for k, v in sorted(buckets.items())
        }

    answers = [r for r in completed if r["expected"] == "answer"]
    latencies = [r["latency_ms"] for r in completed if r.get("latency_ms")]
    return {
        "total": len(results),
        "errored": len(results) - len(completed),
        "completed": len(completed),
        "passed": passed,
        "accuracy": _rate(passed, len(completed)),
        "execution_accuracy": _rate(sum(r["passed"] for r in answers), len(answers)),
        "by_category": group("category"),
        "by_difficulty": group("difficulty"),
        "by_behavior": group("expected"),
        "p50_latency_ms": int(median(latencies)) if latencies else None,
    }
