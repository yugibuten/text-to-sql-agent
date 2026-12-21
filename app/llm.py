"""Thin Gemini wrapper: temperature 0, retry with backoff, model fallback, disk cache.

If the primary model is overloaded (503) or rate limited (429), the client waits and
retries, then falls through to the fallback models. The disk cache means re-running
your eval set does not spend free-tier quota on prompts you already sent.
Delete .cache/ to force fresh calls.
"""

import hashlib
import logging
import random
import re
import sqlite3
import threading
import time
from contextvars import ContextVar
from pathlib import Path

provider_calls = ContextVar("provider_calls", default=0)
cache_hits = ContextVar("cache_hits", default=0)
log = logging.getLogger(__name__)

_FENCE = re.compile(r"```(?:sql|postgresql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
RETRYABLE = (429, 500, 503, 504)


def extract_sql(text: str) -> str:
    """Strip markdown fences if the model added them."""
    text = (text or "").strip()
    match = _FENCE.search(text)
    return (match.group(1) if match else text).strip()


class GeminiClient:
    def __init__(
        self,
        api_key: str | None,
        model: str,
        cache_path: Path | None = None,
        fallback_models: tuple[str, ...] = (),
    ):
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Create a free key in Google AI Studio "
                "and put it in .env (see .env.example)."
            )
        from google import genai  # imported here so tests do not need the SDK

        self.client = genai.Client(api_key=api_key, http_options={"timeout": 20000})
        self.model = model
        self.models = [model, *[m for m in fallback_models if m and m != model]]
        self.last_model: str | None = None
        self._db = None
        if cache_path:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._lock = threading.Lock()
            self._db = sqlite3.connect(cache_path, check_same_thread=False)
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value TEXT)"
            )

    def generate(self, system: str, prompt: str, attempts_per_model: int = 3) -> str:
        key = hashlib.sha256(f"{self.model}\n{system}\n{prompt}".encode()).hexdigest()
        if self._db:
            with self._lock:
                row = self._db.execute(
                    "SELECT value FROM cache WHERE key = ?", (key,)
                ).fetchone()
            if row:
                cache_hits.set(cache_hits.get() + 1)
                return row[0]

        from google.genai import errors, types

        config = types.GenerateContentConfig(system_instruction=system, temperature=0.0)
        last_error: Exception | None = None

        for position, model in enumerate(self.models):
            delay = 2.0
            for attempt in range(1, attempts_per_model + 1):
                try:
                    provider_calls.set(provider_calls.get() + 1)
                    resp = self.client.models.generate_content(
                        model=model, contents=prompt, config=config
                    )
                except errors.APIError as e:
                    last_error = e
                    code = getattr(e, "code", None)
                    if code not in RETRYABLE:
                        if position == 0:
                            raise  # bad key / bad request / unknown primary model
                        log.warning(
                            "Fallback model %s failed (%s), skipping.", model, code
                        )
                        break
                    if attempt < attempts_per_model:
                        time.sleep(delay + random.random())
                        delay *= 2
                    continue

                text = resp.text or ""
                self.last_model = model
                if self._db and text:
                    with self._lock, self._db:
                        self._db.execute(
                            "INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, text)
                        )

                return text

            if position + 1 < len(self.models):
                log.warning(
                    "Model %s is busy, trying %s.", model, self.models[position + 1]
                )

        assert last_error is not None
        raise last_error

    def close(self):
        if self._db:
            self._db.close()
        self.client.close()
