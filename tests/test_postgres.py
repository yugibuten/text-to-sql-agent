"""Opt-in checks. Real PostgreSQL, no Gemini calls or writes."""

import os
from unittest.mock import Mock

import psycopg
import pytest

from app.catalog import load_catalog
from app.config import settings
from app.executor import Executor
from app.pipeline import TextToSQLAgent
from app.validator import SQLValidator

pytestmark = pytest.mark.skipif(
    os.getenv("TEST_POSTGRES") != "1", reason="set TEST_POSTGRES=1 for PostgreSQL integration tests"
)


def test_postgres_repair(monkeypatch):
    with psycopg.connect(settings.agent_db_url, connect_timeout=5) as conn:
        assert conn.execute("SHOW transaction_read_only").fetchone() == ("on",)
        assert conn.execute("SELECT current_user").fetchone() == ("agent_readonly",)
        expected = conn.execute("SELECT count(*) FROM analytics.orders").fetchone()
    llm = Mock()
    llm.generate.side_effect = [
        "SELECT 1/0",
        "SELECT count(*) AS orders FROM analytics.orders",
    ]
    from app.context import EXAMPLES

    monkeypatch.setattr("app.pipeline.GeminiClient", lambda *args: llm)
    agent = TextToSQLAgent.from_settings()
    for _, _, sql in EXAMPLES:
        check = agent.validator.validate(sql)
        assert check.ok and agent.executor.run(check.sql).ok
    result = agent.ask("How many orders?")
    assert (
        result.rows == [expected] and result.errors == ["22012"] and result.repairs == 1
    )


def test_saved_successes_against_reference_queries():
    """Check compatibility of saved successes without claiming fresh model accuracy."""
    import json
    from pathlib import Path

    from app.eval_file import load_question_file
    from app.scoring import score_question

    root = Path(__file__).resolve().parents[1] / "evals"
    questions = {q["id"]: q for q in load_question_file(root / "questions.yaml")}
    report = json.loads(
        (root / "results/run-20261201-115155-glossary-fix.json").read_text()
    )
    with psycopg.connect(settings.agent_db_url) as conn:
        catalog = load_catalog(conn)
    ex = Executor(settings.agent_db_url)
    llm = Mock()
    agent = TextToSQLAgent(
        catalog, llm, SQLValidator(catalog.allowed()), ex, max_repairs=0
    )
    checked = 0
    for row in report["results"]:
        if row["expected"] != "answer" or not row["passed"]:
            continue
        q = questions[row["id"]]
        llm.generate.return_value = row["agent_sql"]
        r = agent.ask(q["question"])
        verdict = score_question(
            q,
            r,
            ex.run(q["gold_sql"]),
            [r.sql],
            [ex.run(sql) for sql in q.get("gold_sql_alternatives", [])],
        )
        assert verdict.passed, (q["id"], verdict.reason)
        checked += 1
    assert checked >= 20
