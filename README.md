# Text-to-SQL Agent

A conversational text-to-SQL agent for e-commerce analytics. Ask a question in plain English and inspect the answer, the PostgreSQL query and every step the agent took to produce it.

**[▶ Watch the live demo (3:21 · MOV)](docs/demo.mov)**

See the agent validate a query across three tables and rank the top five product categories by revenue in 2017.

[![Terminal showing SQL validation and the five highest-revenue product categories](docs/demo-preview.png)](docs/demo.mov)

## How it works

> **You** — Who are our best customers?<br>
> **Agent** — Should I rank customers by revenue or by number of orders?<br>
> **You** — Rank the top five by revenue in 2017.

The distinction matters. In this dataset, a customer can have a different ID for every order. The [business glossary](app/semantics.yaml) tells the agent to group people by `customer_unique_id` and calculate revenue from item prices, excluding freight and canceled or unavailable orders.

1. **Understand the question.** The CLI and FastAPI web app share a LangGraph workflow. The agent can ask for clarification, decline a request or use the last four turns to interpret a follow-up.
2. **Generate SQL.** Gemini receives the question, schema metadata from seven curated views, business definitions and a relevant SQL example when available.
3. **Check the query.** SQLGlot checks the statement, operations, functions, tables and columns. It also caps the number of rows.
4. **Execute and explain.** PostgreSQL runs the approved query under a read-only role with a ten-second statement timeout. Local code summarizes the rows and flags issues such as joins that could inflate totals.

## What happens when the SQL is wrong?

Suppose the model filters orders using `status`. The catalog only has `order_status`. Validation catches the mistake before execution. The agent sends the failed query, schema and a diagnostic back to Gemini, then validates the revision.

The same loop handles selected PostgreSQL errors. It allows two repairs by default and stops on repeated queries or policy violations. A successful query can still use the wrong business metric, so the interface shows the SQL, definitions and execution trace alongside the answer.

<img src="docs/architecture.png" width="660" alt="LangGraph routes a question through Gemini, SQLGlot and PostgreSQL. Recoverable errors return to validation after repair.">

[Detailed architecture](docs/architecture.md) · [Graph implementation](app/graph.py) · [SQL validator](app/validator.py)

## Run locally

With Python 3.13, try the offline demo first. It uses scripted model responses and three synthetic SQLite rows to demonstrate real validation, repair routing, clarification and refusal.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/demo.py --step
```

For live questions, follow the [PostgreSQL and Gemini setup](docs/setup.md). Run `python scripts/demo.py --live` to watch each stage as you ask questions (cache disabled, uses Gemini quota), `python scripts/ask.py` for the regular CLI or `python -m uvicorn app.api:app` for the [web app](http://127.0.0.1:8000).

## Evaluation

The [34-case benchmark](evals/questions.yaml) compares returned rows with reference SQL and checks whether the agent clarifies or refuses when appropriate. The [earlier glossary version](evals/results/run-20261201-115155-glossary-fix.json) passed 32 of 34 cases. That score predates LangGraph. A fresh live evaluation of this version is still pending.



```sh
python -m pytest -q
TEST_POSTGRES=1 python -m pytest -q       # Requires populated database
python evals/run_evals.py --label graph   # Uses Gemini quota on cache misses
```

## Demo Video
https://github.com/user-attachments/assets/2171da18-b4cc-4751-b30c-7d743d890fca


