"""Public facade for CLI, API and evaluation."""

from dataclasses import dataclass, field

import psycopg

from .catalog import Catalog, load_catalog
from .config import Settings
from .config import settings as default_settings
from .executor import Executor
from .graph import workflow
from .llm import GeminiClient
from .validator import SQLValidator

# status values: ok | declined | invalid_sql | execution_error | llm_error


@dataclass
class AgentResult:
    question: str
    status: str
    intent: str = "query"
    answer: str | None = None
    generations: int = 0
    repairs: int = 0
    provider_calls: int = 0
    cache_hits: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    definitions: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    context_tables: list[str] = field(default_factory=list)
    sql: str | None = None
    raw_output: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    message: str | None = None  # decline reason, validation error, or DB error
    timings_ms: dict[str, int] = field(default_factory=dict)


class TextToSQLAgent:
    def __init__(
        self,
        catalog: Catalog,
        llm: GeminiClient,
        validator: SQLValidator,
        executor: Executor,
        max_repairs=2,
        schema_top_k=0,
    ):
        self.catalog = catalog
        self.llm = llm
        self.validator = validator
        self.executor = executor
        self.max_repairs = max_repairs
        self.schema_top_k = schema_top_k
        self.graph = workflow(self)

    @classmethod
    def from_settings(cls, s: Settings = default_settings) -> "TextToSQLAgent":
        with psycopg.connect(s.agent_db_url, connect_timeout=5) as conn:
            role, readonly = conn.execute(
                "SELECT current_user, current_setting('transaction_read_only')"
            ).fetchone()
            if role != "agent_readonly" or readonly != "on":
                raise RuntimeError(
                    "Configure AGENT_DATABASE_URL with the read-only Olist role."
                )
            catalog = load_catalog(conn, s.schema_name)
        llm = GeminiClient(
            s.gemini_api_key, s.gemini_model, s.cache_path, s.gemini_fallback_models
        )
        validator = SQLValidator(catalog.allowed(), s.schema_name, s.max_rows)
        executor = Executor(s.agent_db_url, s.max_rows)
        return cls(catalog, llm, validator, executor, s.max_repairs, s.schema_top_k)

    def ask(self, question: str, *, history=None, on_step=None) -> AgentResult:
        if not question.strip() or len(question) > 2000:
            raise ValueError("Provide a question of 1–2000 characters.")
        initial = {
            "result": AgentResult(question, "ok"),
            "history": history or [],
            "seen": [],
        }
        config = {"recursion_limit": 32}
        if on_step is None:
            return self.graph.invoke(initial, config=config)["result"]
        for event in self.graph.stream(initial, config=config, stream_mode="updates"):
            for node, update in event.items():
                result = update["result"]
                on_step(node, result, update)
        return result
