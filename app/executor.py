"""Runs validated SQL on the read-only role. Last line of defence, not the first."""
from dataclasses import dataclass, field

import psycopg


@dataclass
class ExecutionResult:
    ok: bool
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    error: str | None = None


class Executor:
    def __init__(self, dsn: str, max_rows: int = 1000):
        self.dsn = dsn
        self.max_rows = max_rows

    def run(self, sql: str) -> ExecutionResult:
        try:
            with psycopg.connect(self.dsn) as conn:
                conn.read_only = True  # on top of the role's own read-only default
                with conn.cursor() as cur:
                    cur.execute(sql)
                    fetched = cur.fetchmany(self.max_rows + 1)
                    columns = [d.name for d in cur.description or []]
        except psycopg.Error as e:
            message = (str(e).strip().splitlines() or [type(e).__name__])[0]
            return ExecutionResult(ok=False, error=message)

        truncated = len(fetched) > self.max_rows
        return ExecutionResult(
            ok=True, columns=columns, rows=fetched[: self.max_rows], truncated=truncated
        )