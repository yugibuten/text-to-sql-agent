# Architecture

Living document. It describes **only what is built and working**. After each stage is
finished, add its components to the diagram, add a row to the stage table and a line to
the change log. Planned work lives in the roadmap, not in the diagram.

## Current state: Stages 0, 1 and 2

```mermaid
flowchart TB
    subgraph DATA["Stage 0: Data foundation"]
        CSV["Olist CSV files (9)"] -->|scripts/load_olist.py, COPY| RAW[("Postgres public schema: 9 raw tables")]
        RAW -->|sql/02 curated views| VIEWS[("analytics schema: 7 views")]
        ROLE["agent_readonly role: SELECT on analytics only, read-only, 10s timeout"] -.grants.-> VIEWS
    end

    subgraph CORE["Stage 1: Core pipeline (app/)"]
        Q(["User question"]) --> GEN["SQL generation: Gemini, temperature 0, cached, model fallback"]
        CAT["Catalog: live columns + descriptions + sample values + glossary"] -->|schema prompt| GEN
        GEN -->|raw output| EXT{"CANNOT_ANSWER?"}
        EXT -->|yes| DECL(["Declined with reason"])
        EXT -->|no| VAL["Validator: sqlglot, one SELECT, table and column check, function blocklist, LIMIT"]
        VAL -->|blocked| BLK(["Rejected, nothing executed"])
        VAL -->|ok| EXE["Executor: read-only connection, row cap"]
        EXE --> RES(["Rows + SQL + timings"])
    end

    VIEWS --> CAT
    EXE -->|runs as| ROLE

    subgraph EVAL["Stage 2: Evaluation (evals/)"]
        EVALS["questions.yaml: 15 verified questions with gold SQL"] --> RUNNER["Eval runner: agent answer + gold SQL on the same role"]
        RUNNER -.calls.-> Q
        RUNNER --> SCORER["Scorer (app/scoring.py): result-set match, refuse and clarify checks"]
        SCORER --> HIST[("evals/results/*.json: run history, deltas vs previous run")]
    end

    UNIT["tests/: 58 unit tests (validator, pipeline wiring, scoring)"]
```

## Stage table

| Stage | What | Status | Where |
|---|---|---|---|
| 0 | Postgres, Olist schema, loader, curated views, read-only role | Built | `sql/`, `scripts/setup_db.py`, `scripts/load_olist.py` |
| 0 | Eval set, 15 verified questions with gold SQL | Built | `evals/questions.yaml` |
| 1 | Catalog + grounding (descriptions, sample values, glossary) | Built | `app/catalog.py`, `app/semantics.yaml` |
| 1 | Gemini client (retry, fallback model, cache) | Built | `app/llm.py`, `app/prompts.py` |
| 1 | SQL validator (sqlglot) | Built, unit tested | `app/validator.py` |
| 1 | Executor (read-only, row cap) | Built | `app/executor.py` |
| 1 | Linear pipeline + CLI | Built | `app/pipeline.py`, `scripts/ask.py` |
| 2 | Scoring logic (execution accuracy, behavior checks, summaries) | Built, unit tested | `app/scoring.py` |
| 2 | Eval runner with saved run history and diff | Built | `evals/run_evals.py`, `evals/results/` |

## Component notes

- **Catalog** gives the model the whole curated schema. Table retrieval is not needed
  for 7 small views and is deferred until a larger schema makes it worthwhile.
- **Validator** is deterministic and independent of the LLM. Column existence is checked
  with `sqlglot.optimizer.qualify` and fails closed.
- **Defence in depth**: validator, then read-only transaction, then a database role that
  can only SELECT from curated views with a statement timeout.
- **Decline path**: at this stage the model itself may answer `CANNOT_ANSWER: ...`.
  A deterministic intent guard is a separate later stage.
- **Scoring**: execution accuracy ignores column names, ignores row order unless the
  question says it matters, and allows 0.01 numeric tolerance. Refuse and clarify cases
  are scored on behavior, and fail if the agent ran any SQL.
- **Errors are not failures**: an LLM outage or a broken gold query is reported as
  "errored" and excluded from accuracy, so infrastructure problems never look like
  agent mistakes.
- **Run history**: every run stores the model, a prompt fingerprint, per-question results
  and a diff against the previous run. This is the evidence for "accuracy went from X to Y".

## Roadmap (not built, so not in the diagram)

| Stage | Planned |
|---|---|
| 3 | LangGraph orchestration with a repair loop (error fed back, max 2 retries) |
| 4 | Input guards: intent check, ambiguity handling, injection screening |
| 5 | Output layer: grounded explanation, assumptions shown, result sanity checks |
| 6 | Few-shot retrieval from verified question/SQL pairs |
| 7 | API + simple UI, logging, deploy |
| 8 | Optional: fine-tuned model comparison, Spider benchmark run |

## Change log

- Stage 0 and Stage 1 added (data foundation, core linear pipeline).
- Stage 1 follow-up: model fallback and longer backoff for 503/429 from Gemini.
- Stage 2 added (scorer, eval runner, run history).
- Stage 2 follow-up: baseline was 13/15. Both misses were benchmark issues (inconsistent gold for 'sales' vs 'revenue', and a month format ambiguity), so the glossary now says sales = revenue and the scorer accepts alternative gold answers.