"""Single-process service with short-lived, isolated conversations."""

import logging
import os
import secrets
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from .context import Conversation
from .pipeline import TextToSQLAgent


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    session: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")


class Answer(BaseModel):
    session: str
    status: Literal["ok", "declined", "invalid_sql", "execution_error", "llm_error"]
    intent: Literal["query", "clarify", "refuse"]
    question: str
    answer: str | None
    message: str | None
    sql: str | None
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    tables: list[str]
    context_tables: list[str]
    timings_ms: dict[str, int]
    notes: list[str]
    definitions: list[str]
    trace: list[str]
    errors: list[str]
    generations: int
    repairs: int
    provider_calls: int
    cache_hits: int


def create_app(agent=None):
    @asynccontextmanager
    async def lifespan(app):
        app.state.agent = agent or TextToSQLAgent.from_settings()
        try:
            yield
        finally:
            if agent is None:
                app.state.agent.llm.close()

    app = FastAPI(title="Text-to-SQL Agent", lifespan=lifespan)
    sessions = {}
    mutex = Lock()
    slots = BoundedSemaphore(4)
    key = os.getenv("ANALYST_API_KEY", "")

    def authorize(x_api_key: str = Header(default="")):
        if key and not secrets.compare_digest(key.encode(), x_api_key.encode()):
            raise HTTPException(401, "Invalid API key")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.get("/health")
    def health():
        return {"status": "ok", "auth_required": bool(key)}

    @app.post("/v1/ask", dependencies=[Depends(authorize)])
    def ask(query: Query) -> Answer:
        sid = query.session or secrets.token_hex(16)
        if not slots.acquire(False):
            raise HTTPException(429, "Service busy")
        try:
            with mutex:
                now = time.monotonic()
                for token, (_, lock, last) in list(sessions.items()):
                    if now - last > 1800 and not lock.locked():
                        del sessions[token]
                if query.session and sid not in sessions:
                    raise HTTPException(
                        404, "Session expired. Start a new conversation."
                    )
                if sid not in sessions:
                    if len(sessions) >= 256:
                        raise HTTPException(429, "Conversation limit reached")
                    sessions[sid] = (Conversation(app.state.agent), Lock(), now)
                chat, lock, _ = sessions[sid]
                if not lock.acquire(False):
                    raise HTTPException(
                        409, "Conversation already processing a question"
                    )
            try:
                result = chat.ask(query.question)
                data = asdict(result)
                data.pop("raw_output")
                if result.status != "ok":
                    data["sql"] = None
                if result.status == "invalid_sql":
                    data["message"] = "The query failed validation."
                logging.getLogger("uvicorn.error").info(
                    "status=%s repairs=%d timings_ms=%s",
                    result.status,
                    result.repairs,
                    result.timings_ms,
                )
                return {"session": sid, **data}
            finally:
                with mutex:
                    sessions[sid] = (chat, lock, time.monotonic())
                    lock.release()
        finally:
            slots.release()

    return app


app = create_app()
