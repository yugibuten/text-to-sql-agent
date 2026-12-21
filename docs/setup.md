# Local setup and API

Run the Python environment commands in the [README](../README.md) first.

## Run with real data

1. Start with a fresh local database using `docker compose up -d --wait db`. On first initialization Compose applies the scripts in [sql](../sql). If you already have a populated database, skip initialization and loading. Keep your existing `AGENT_DATABASE_URL`. Fresh installations default to `ecommerce`. For an existing Compose volume, set `POSTGRES_DB` in `.env` to the original database name.
2. Place all nine CSV files in `data/`. See [the loader](../scripts/load_data.py) for filenames. **Loading replaces all rows in the target tables.** Only run `python scripts/load_data.py data` against a dedicated instance. The loader reads `DATABASE_URL` from the shell.
3. For a new checkout, copy `.env.example` to `.env` and set `GEMINI_API_KEY`. Use the supplied read-only role for `AGENT_DATABASE_URL`. Keep credentials out of Git.
4. Start either interface from the project root.

```sh
python scripts/ask.py
# Or serve the browser client and API
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
```

Open [the chat](http://127.0.0.1:8000) or [OpenAPI docs](http://127.0.0.1:8000/docs). To run the API in Compose with the bundled database, use `docker compose --profile web up --build`.

Try “Who are our best customers?”, then “Rank the top five by revenue in 2017”, then “Only those in São Paulo”. Use `/reset` in the CLI or **New chat** in the browser to start over.

## API

```sh
curl -s http://127.0.0.1:8000/v1/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"Which states had the most delivered orders in 2017?"}'
```

Send the returned `session` with a follow-up question. If `ANALYST_API_KEY` is set, include `X-API-Key`. Inspect `status`, `intent`, `sql`, `columns`, `rows`, `notes`, `definitions` and `trace`. Model and SQL failures appear in the response status field. HTTP errors cover authentication, invalid requests, expired sessions and capacity. `GET /health` reports process liveness.

## Operating limits

- Local development defaults include known database passwords and optional API authentication. Keep ports local. Rotate credentials, add TLS, identity-based access and rate limits before exposing the service.
- The model receives questions, selected schema metadata, examples, categorical samples and bounded conversation context. The local SQLite cache stores generated model text. Result summaries run locally.
- Sessions are in memory in one worker. Restarting the process clears them. The model can still generate valid SQL for the wrong metric. Inspect the definitions and query for consequential decisions.
