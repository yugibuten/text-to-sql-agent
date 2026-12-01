"""Schema catalog: live column list + descriptions + sample values.

Stage 1 gives the model the WHOLE curated schema (7 small views). A retrieval
step that selects only relevant tables is a later stage, added when the schema
is big enough for it to matter (e.g. the Spider benchmark).
"""
from dataclasses import dataclass, field
from pathlib import Path

import psycopg
import yaml

SEMANTICS_PATH = Path(__file__).resolve().parent / "semantics.yaml"
MAX_SAMPLE_VALUES = 80


@dataclass
class Column:
    name: str
    type: str
    description: str = ""
    samples: list[str] = field(default_factory=list)


@dataclass
class Catalog:
    schema: str
    tables: dict[str, list[Column]]
    glossary: list[str]
    notes: list[str]

    def allowed(self) -> dict[str, set[str]]:
        """{table: {column, ...}} used by the SQL validator."""
        return {t: {c.name for c in cols} for t, cols in self.tables.items()}

    def to_prompt(self) -> str:
        lines: list[str] = []
        for table, cols in self.tables.items():
            lines.append(f"TABLE {self.schema}.{table}")
            for c in cols:
                text = f"  - {c.name} ({c.type})"
                if c.description:
                    text += f": {c.description}"
                if c.samples:
                    text += f" Values: {', '.join(c.samples)}."
                lines.append(text)
            lines.append("")
        lines.append("BUSINESS DEFINITIONS")
        lines += [f"  - {g}" for g in self.glossary]
        lines.append("")
        lines.append("NOTES")
        lines += [f"  - {n}" for n in self.notes]
        return "\n".join(lines)


def load_catalog(conn: psycopg.Connection, schema: str = "analytics") -> Catalog:
    semantics = yaml.safe_load(SEMANTICS_PATH.read_text(encoding="utf-8"))
    descriptions: dict[str, str] = semantics.get("columns", {})
    categorical: set[str] = set(semantics.get("categorical", []))

    rows = conn.execute(
        """
        SELECT table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = %s
        ORDER BY table_name, ordinal_position
        """,
        (schema,),
    ).fetchall()
    if not rows:
        raise RuntimeError(
            f"No columns found in schema '{schema}'. "
            "Did sql/02_views_and_readonly_role.sql run, and can this role see the views?"
        )

    tables: dict[str, list[Column]] = {}
    for table, column, dtype in rows:
        key = f"{table}.{column}"
        col = Column(name=column, type=dtype, description=descriptions.get(key, ""))
        if key in categorical:
            values = conn.execute(
                f'SELECT DISTINCT "{column}" FROM {schema}."{table}" '
                f'WHERE "{column}" IS NOT NULL ORDER BY 1 LIMIT {MAX_SAMPLE_VALUES}'
            ).fetchall()
            col.samples = [str(v[0]) for v in values]
        tables.setdefault(table, []).append(col)

    return Catalog(
        schema=schema,
        tables=tables,
        glossary=semantics.get("glossary", []),
        notes=semantics.get("notes", []),
    )