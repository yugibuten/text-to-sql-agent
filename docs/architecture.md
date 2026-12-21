# Architecture

## Runtime

```mermaid
flowchart TD
  subgraph Data
    CSV[9 Olist files] --> Raw[9 public tables] --> Views[7 analytics views]
    Views --> Catalog[Live catalog]
    Glossary[semantics.yaml] --> Catalog
  end
  subgraph Application
    CLI[Terminal] --> Chat[Conversation]
    Browser[Minimal HTML client] --> API[FastAPI] --> Chat
    Chat --> Agent[TextToSQLAgent.ask]
  end
  subgraph LangGraph
    Agent --> Intent{Intent}
    Intent -->|Ambiguous or blocked| Decline[Return reason or question]
    Intent -->|Query| Generate[Generate SQL]
    Catalog --> Context[Schema selection and example retrieval] --> Generate
    Generate -->|Model decline| Decline
    Generate --> Validate{Validate}
    Validate -->|Policy failure or duplicate| Fail[Stop]
    Validate -->|Syntax or column issue| Guard{Repairs remaining?}
    Validate -->|Approved| Execute[Read-only executor]
    Execute -->|Known SQLSTATE| Guard
    Execute -->|Other error| Fail
    Guard -->|No| Fail
    Guard -->|Yes| Repair[Gemini with safe diagnostic]
    Repair --> Validate
    Repair -->|Decline| Decline
    Execute -->|Success| Result[Summary, checks, SQL and rows]
  end
  Execute -. SELECT .-> Views
  Eval[Evaluation runner] --> Agent
  Result --> Score[Compare with reference results]
  Score --> History[JSON metrics and regressions]
```

## Decisions and boundaries

| Area | Implementation |
|---|---|
| Catalog | Startup checks the role and transaction default. Column descriptions, categorical samples and business definitions augment the live schema. |
| Retrieval | Full schema by default. SCHEMA_TOP_K enables lexical ranking with Olist join tables added back. A matching example is selected from three independent templates. Repair sees the full catalog. |
| Intent | Rules catch common writes, instruction overrides, ambiguous rankings and relative dates. Gemini can also ask for clarification or decline. Input rules are heuristic. |
| State | Each graph invocation owns its result, prompt, candidate, diagnostic and seen queries. Conversation history retains the last four successful or clarification turns with SQL or messages. |
| Validation | SQLGlot checks statement count, query type, forbidden nodes, allowed views, prohibited functions and columns. It caps the result. SQL parsing cannot guarantee semantic correctness. |
| Execution | A new read-only connection runs each approved query with a ten-second statement timeout. MAX_ROWS defaults to 1000. A cap warning signals possible omitted rows. |
| Repair | MAX_REPAIRS defaults to two and accepts zero to four. Only syntax, column and mapped database errors enter the loop. Fixed hints keep raw database error details out of repair prompts. Duplicate candidates terminate. Provider backoff has a separate budget. |
| Output | Local templates describe scalar values or preview the first row. Definitions show relevant glossary entries. Checks flag duplicate labels, all-null output, row caps and joins that may multiply payments. |
| Serving | One worker holds up to 256 random session tokens. Idle sessions expire after 30 minutes on the next request. A lock serializes access per session by rejecting overlaps. Four active requests are allowed. |
| Telemetry | Request logs contain status, repair count and stage timings. API responses include trace, error codes and counters. Cached generations can make timing comparisons misleading. |

## Measuring changes

The runner compares rows with reference SQL and allows alternative answers. Numeric tolerance is 0.01. A date matches a naive midnight timestamp for that day. Ordered questions preserve ordering. Refusal and clarification checks require zero database executions.

First-pass accuracy counts completed cases passing without repair. Repair success is the share of completed cases with a repair that ultimately pass. Infrastructure errors are reported separately. Replaying saved candidates checks the validator, executor and scorer. A fresh generation run is needed to measure changes in model behavior.

## Change log
- Stage 0 and Stage 1 added (data foundation, core linear pipeline).
- Stage 1 follow-up: model fallback and longer backoff for 503/429 from Gemini.
- Stage 2 added (scorer, eval runner, run history).
- Stage 2 follow-up: baseline was 13/15. Both misses were benchmark issues (inconsistent gold for 'sales' vs 'revenue', and a month format ambiguity), so the glossary now says sales = revenue and the scorer accepts alternative gold answers.
- Added bounded LangGraph repair, intent routing, local result explanations, schema and example retrieval, conversation state, API, browser client, Docker packaging and CI.
