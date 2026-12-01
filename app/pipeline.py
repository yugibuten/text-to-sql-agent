"""Stage 1 pipeline: question -> Gemini -> validator -> read-only execution.

Linear on purpose. The repair loop (LangGraph) is the next stage.
"""
import time
from dataclasses import dataclass, field

import psycopg

from .catalog import Catalog, load_catalog
from .config import Settings, settings as default_settings
from .executor import Executor
from .llm import GeminiClient, extract_sql
from .prompts import DECLINE_PREFIX, SYSTEM_PROMPT, build_user_prompt
from .validator import SQLValidator

# status values: ok | declined | invalid_sql | execution_error | llm_error


@dataclass
class AgentResult:
    question: str
    status: str
    sql: str | None = None
    raw_output: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    message: str | None = None  # decline reason, validation error, or DB error
    timings_ms: dict[str, int] = field(default_factory=dict)


class TextToSQLAgent:
    def __init__(self, catalog: Catalog, llm: GeminiClient, validator: SQLValidator,
                 executor: Executor):
        self.catalog = catalog
        self.llm = llm
        self.validator = validator
        self.executor = executor
        self._schema_prompt = catalog.to_prompt()

    @classmethod
    def from_settings(cls, s: Settings = default_settings) -> "TextToSQLAgent":
        with psycopg.connect(s.agent_db_url) as conn:
            catalog = load_catalog(conn, s.schema_name)
        llm = GeminiClient(s.gemini_api_key, s.gemini_model, s.cache_path, s.gemini_fallback_models)
        validator = SQLValidator(catalog.allowed(), s.schema_name, s.max_rows)
        executor = Executor(s.agent_db_url, s.max_rows)
        return cls(catalog, llm, validator, executor)

    def ask(self, question: str) -> AgentResult:
        result = AgentResult(question=question, status="ok")
        t0 = time.perf_counter()

        # 1. generate
        try:
            raw = self.llm.generate(SYSTEM_PROMPT, build_user_prompt(self._schema_prompt, question))
        except Exception as e:
            result.status, result.message = "llm_error", f"{type(e).__name__}: {e}"
            return result
        result.timings_ms["generate"] = _ms(t0)
        result.raw_output = raw
        sql = extract_sql(raw)

        # model-level decline (a dedicated intent guard is a later stage)
        if sql.upper().startswith(DECLINE_PREFIX):
            result.status = "declined"
            result.message = sql[len(DECLINE_PREFIX):].strip()
            return result

        # 2. validate
        t1 = time.perf_counter()
        check = self.validator.validate(sql)
        result.timings_ms["validate"] = _ms(t1)
        if not check.ok:
            result.status, result.sql, result.message = "invalid_sql", sql, check.error
            return result
        result.sql = check.sql

        # 3. execute
        t2 = time.perf_counter()
        run = self.executor.run(check.sql)
        result.timings_ms["execute"] = _ms(t2)
        if not run.ok:
            result.status, result.message = "execution_error", run.error
            return result

        result.columns, result.rows, result.truncated = run.columns, run.rows, run.truncated
        return result


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)