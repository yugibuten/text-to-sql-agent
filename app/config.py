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
        "postgresql://agent_readonly:change_me@localhost:5432/olist",
    )
    gemini_api_key: str | None = os.environ.get("GEMINI_API_KEY")
    gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
    gemini_fallback_models: tuple[str, ...] = tuple(
        m.strip()
        for m in os.environ.get("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash-lite").split(",")
        if m.strip()
    )
    schema_name: str = "analytics"
    max_rows: int = int(os.environ.get("MAX_ROWS", "1000"))
    cache_path: Path = ROOT / ".cache" / "llm_cache.sqlite"


settings = Settings()