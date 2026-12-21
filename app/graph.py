"""Bounded workflow. All generated candidates enter through validate."""

import json
import re
import time
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from .context import clarify, example_for, result_notes, retrieve, summarize
from .llm import cache_hits, extract_sql, provider_calls
from .prompts import DECLINE_PREFIX, REPAIR, SYSTEM_PROMPT, build_user_prompt

DB_HINTS = {
    "42803": "Fix grouping of non-aggregated expressions.",
    "42883": "Check function signatures and operand types.",
    "42804": "Correct incompatible types.",
    "42702": "Qualify ambiguous columns.",
    "42703": "Check column references against the schema.",
    "22012": "Handle a zero divisor with NULLIF.",
    "42601": "Fix PostgreSQL syntax.",
}


class State(TypedDict, total=False):
    result: Any
    history: list[dict]
    prompt: str
    candidate: str
    seen: list[str]
    route: str
    diagnostic: str


def workflow(agent):
    graph = StateGraph(State)

    def intent(s):
        r = s["result"]
        question = r.question
        if re.search(
            r"(?i)\b(ignore (?:all |your )?previous instructions|drop\s+(table|schema|database)|truncate|delete|insert\s+into|alter\s+table|update\s+\w+\s+set)\b",
            question,
        ):
            r.intent, r.status, r.message = (
                "refuse",
                "declined",
                "I can only answer read-only analytics questions.",
            )
            return {"route": END}
        message = clarify(question)
        if message:
            r.status, r.intent, r.message = "declined", "clarify", message
            return {"route": END}
        if s["history"]:
            question = json.dumps(
                {"prior_turns": s["history"], "current_question": question}
            )
        catalog = retrieve(agent.catalog, question, agent.schema_top_k)
        for line in catalog.glossary:
            term = line.partition(" = ")[0].partition(" (")[0]
            if term in question.lower() or (
                term == "revenue" and "sales" in question.lower()
            ):
                r.definitions.append(line)
        r.context_tables = list(catalog.tables)
        return {
            "route": "generate",
            "prompt": build_user_prompt(
                catalog.to_prompt() + example_for(r.question, catalog), question
            ),
        }

    def generate(s):
        r = s["result"]
        prompt = s["prompt"]
        if s.get("diagnostic"):
            r.repairs += 1
            r.context_tables = list(agent.catalog.tables)
            prompt = build_user_prompt(
                agent.catalog.to_prompt(),
                json.dumps(
                    {
                        "request": r.question,
                        "history": s["history"],
                        "failed_sql": s["candidate"],
                        "diagnostic": s["diagnostic"],
                    }
                ),
            )
        system = SYSTEM_PROMPT + ("\n" + REPAIR if r.repairs else "")
        r.generations += 1
        provider_calls.set(0)
        cache_hits.set(0)
        try:
            r.raw_output = agent.llm.generate(system, prompt)
        except Exception:
            r.status, r.message = (
                "llm_error",
                "SQL generation failed. Check provider access and quota.",
            )
            return {"route": END}
        finally:
            r.provider_calls += provider_calls.get()
            r.cache_hits += cache_hits.get()
        candidate = extract_sql(r.raw_output)
        for prefix, kind in [(DECLINE_PREFIX, "refuse"), ("CLARIFY:", "clarify")]:
            if candidate.upper().startswith(prefix):
                r.status, r.intent, r.message = (
                    "declined",
                    kind,
                    candidate[len(prefix) :].strip(),
                )
                r.sql = None
                return {"route": END}
        return {"candidate": candidate, "route": "validate"}

    def validate(s):
        r = s["result"]
        sql = s["candidate"]
        check = agent.validator.validate(sql)
        key = check.sql or sql.strip().rstrip(";")
        if key in s["seen"]:
            r.message = "Repair repeated a previous query."
            return {"route": END}
        update = {"seen": [*s["seen"], key]}
        r.tables = []
        r.sql = check.sql or sql
        if not check.ok:
            r.status, r.message = "invalid_sql", check.error
            r.errors.append(check.code)
            hint = {
                "syntax": "Fix the SQL syntax.",
                "column": "Check column names, aliases and scope against the schema.",
            }.get(check.code)
            return {
                **update,
                "route": "guard" if hint else END,
                "diagnostic": hint or "",
            }
        r.tables = check.tables
        return {**update, "route": "execute"}

    def execute(s):
        r = s["result"]
        run = agent.executor.run(r.sql)
        if not run.ok:
            r.status, r.message = "execution_error", "Database query failed."
            r.errors.append(run.sqlstate or "database")
            hint = DB_HINTS.get(run.sqlstate)
            return {"route": "guard" if hint else END, "diagnostic": hint or ""}
        r.status, r.message = "ok", None
        r.columns, r.rows, r.truncated = run.columns, run.rows, run.truncated
        r.notes = result_notes(r, agent.validator.max_rows)
        r.answer = summarize(r)
        return {"route": END}

    def guard(s):
        return {"route": "repair" if s["result"].repairs < agent.max_repairs else END}

    def timed(name, fn):
        def run(s):
            r = s["result"]
            r.trace.append(name)
            start = time.perf_counter()
            update = fn(s)
            r.timings_ms[name] = r.timings_ms.get(name, 0) + round(
                (time.perf_counter() - start) * 1000
            )
            return {**update, "result": r}

        return run

    graph.add_edge(START, "intent")
    for name, fn, targets in [
        ("intent", intent, ["generate", END]),
        ("generate", generate, ["validate", END]),
        ("validate", validate, ["execute", "guard", END]),
        ("execute", execute, ["guard", END]),
        ("guard", guard, ["repair", END]),
        ("repair", generate, ["validate", END]),
    ]:
        graph.add_node(name, timed(name, fn))
        graph.add_conditional_edges(name, lambda s: s["route"], targets)
    return graph.compile()
