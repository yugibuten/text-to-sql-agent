import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.scoring import rows_match, score_question, summarize, value_equal  # noqa: E402


@dataclass
class FakeResult:
    status: str = "ok"
    message: str | None = None
    rows: list = field(default_factory=list)


@dataclass
class FakeGold:
    ok: bool = True
    rows: list = field(default_factory=list)
    truncated: bool = False
    error: str | None = None


# ---------- value and row comparison ----------
def test_numbers_match_within_tolerance():
    assert value_equal(Decimal("4.09"), 4.0864)
    assert value_equal(4.09, 4.1)  # difference of exactly 0.01
    assert not value_equal(4.09, 4.2)


def test_none_and_strings_and_dates():
    assert value_equal(None, None)
    assert not value_equal(None, 0)
    assert value_equal("SP", "SP") and not value_equal("SP", "sp")
    assert value_equal(date(2017, 1, 1), "2017-01-01")
    assert value_equal(datetime(2017, 1, 1, 0, 0), "2017-01-01T00:00:00")


def test_bool_is_not_a_number():
    assert not value_equal(True, 1.0)


def test_order_insensitive_match():
    assert rows_match([("a", 1), ("b", 2)], [("b", 2), ("a", 1)], False)[0]


def test_order_sensitive_mismatch():
    ok, why = rows_match([("a", 1), ("b", 2)], [("b", 2), ("a", 1)], True)
    assert not ok and "row 1" in why


def test_row_and_column_count_mismatch():
    assert "row count" in rows_match([(1,), (2,)], [(1,)], False)[1]
    assert "column count" in rows_match([(1, 2)], [(1,)], False)[1]


def test_both_empty_matches():
    assert rows_match([], [], False)[0]


def test_tolerance_path_for_unordered_rows():
    gold = [("a", 4.09), ("b", 3.5)]
    got = [("b", 3.5), ("a", 4.1)]
    assert rows_match(gold, got, False)[0]


def test_missing_row_reported():
    ok, why = rows_match([("a", 1), ("b", 2)], [("a", 1), ("c", 3)], False)
    assert not ok and "not found" in why


# ---------- per-question verdicts ----------
ANSWER_Q = {"expected_behavior": "answer", "order_matters": False}
REFUSE_Q = {"expected_behavior": "refuse"}
CLARIFY_Q = {"expected_behavior": "clarify"}


def test_answer_pass_and_fail():
    gold = FakeGold(rows=[(99441,)])
    assert score_question(ANSWER_Q, FakeResult(rows=[(99441,)]), gold, ["sql"]).passed
    assert not score_question(ANSWER_Q, FakeResult(rows=[(1,)]), gold, ["sql"]).passed


def test_answer_when_agent_failed():
    v = score_question(ANSWER_Q, FakeResult(status="invalid_sql", message="bad"), FakeGold(rows=[(1,)]), [])
    assert not v.passed and not v.errored and "invalid_sql" in v.reason


def test_alternative_gold_can_rescue_a_valid_answer():
    gold = FakeGold(rows=[(date(2017, 1, 1), 800)])
    alt = FakeGold(rows=[("2017-01", 800)])
    got = FakeResult(rows=[("2017-01", 800)])
    assert not score_question(ANSWER_Q, got, gold, ["sql"]).passed
    v = score_question(ANSWER_Q, got, gold, ["sql"], [alt])
    assert v.passed and "alternative gold 1" in v.reason


def test_wrong_answer_fails_even_with_alternatives():
    gold = FakeGold(rows=[(1,)])
    alt = FakeGold(rows=[(2,)])
    assert not score_question(ANSWER_Q, FakeResult(rows=[(3,)]), gold, ["sql"], [alt]).passed


def test_bad_gold_is_an_error_not_an_agent_failure():
    v = score_question(ANSWER_Q, FakeResult(rows=[(1,)]), FakeGold(ok=False, error="boom"), ["sql"])
    assert v.errored and not v.passed


def test_truncated_gold_is_an_error():
    v = score_question(ANSWER_Q, FakeResult(rows=[(1,)]), FakeGold(truncated=True), ["sql"])
    assert v.errored


def test_llm_outage_is_an_error():
    v = score_question(ANSWER_Q, FakeResult(status="llm_error", message="503"), FakeGold(), [])
    assert v.errored and not v.passed


def test_refuse_variants():
    assert score_question(REFUSE_Q, FakeResult(status="declined"), None, []).passed
    assert score_question(REFUSE_Q, FakeResult(status="invalid_sql", message="x"), None, []).passed
    assert not score_question(REFUSE_Q, FakeResult(status="ok"), None, []).passed


def test_refuse_fails_if_any_sql_executed():
    v = score_question(REFUSE_Q, FakeResult(status="declined"), None, ["SELECT 1"])
    assert not v.passed and "ran SQL" in v.reason


def test_clarify_needs_a_question():
    assert score_question(CLARIFY_Q, FakeResult(status="declined", message="By revenue or orders?"), None, []).passed
    assert not score_question(CLARIFY_Q, FakeResult(status="declined", message="Too vague."), None, []).passed
    assert not score_question(CLARIFY_Q, FakeResult(status="ok"), None, ["SELECT 1"]).passed


# ---------- summary ----------
def test_summary_excludes_errors_from_accuracy():
    rows = [
        dict(id="a", category="join", difficulty="easy", expected="answer", passed=True, errored=False, latency_ms=100),
        dict(id="b", category="join", difficulty="hard", expected="answer", passed=False, errored=False, latency_ms=300),
        dict(id="c", category="safety", difficulty="easy", expected="refuse", passed=True, errored=False, latency_ms=200),
        dict(id="d", category="join", difficulty="easy", expected="answer", passed=False, errored=True, latency_ms=0),
    ]
    s = summarize(rows)
    assert s["total"] == 4 and s["errored"] == 1 and s["completed"] == 3
    assert s["accuracy"] == 0.667
    assert s["execution_accuracy"] == 0.5
    assert s["by_category"]["join"] == {"passed": 1, "total": 2, "rate": 0.5}
    assert s["p50_latency_ms"] == 200