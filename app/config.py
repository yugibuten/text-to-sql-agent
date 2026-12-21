"""Central settings, read from environment variables (or a .env file)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    # Read-only role created by sql/02_views_and_readonly_role.sql
    agent_db_url: str = os.environ.get(
        "AGENT_DATABASE_URL",
        "postgresql://agent_readonly:change_me@localhost:5432/ecommerce",
    )
    gemini_api_key: str | None = os.environ.get("GEMINI_API_KEY")
    gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
    gemini_fallback_models: tuple[str, ...] = tuple(
        m.strip()
        for m in os.environ.get(
            "GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite"
        ).split(",")
        if m.strip()
    )
    schema_name: str = "analytics"
    max_rows: int = int(os.environ.get("MAX_ROWS", "1000"))
    max_repairs: int = int(os.getenv("MAX_REPAIRS", "2"))
    schema_top_k: int = int(os.getenv("SCHEMA_TOP_K", "0"))
    cache_path: Path | None = ROOT / ".cache" / "llm_cache.sqlite"

    def __post_init__(self):
        if (
            not 0 <= self.max_repairs <= 4
            or not 1 <= self.max_rows <= 5000
            or self.schema_top_k < 0
        ):
            raise ValueError(
                "Check MAX_REPAIRS (0–4), MAX_ROWS (1–5000) and SCHEMA_TOP_K (>=0)"
            )


settings = Settings()
