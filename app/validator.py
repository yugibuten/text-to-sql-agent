"""Deterministic SQL validation. Nothing here depends on the LLM behaving.

Checks, in order:
  1. exactly one statement that parses as PostgreSQL
  2. the statement is a read-only query (SELECT / WITH ... SELECT / UNION)
  3. no write, DDL, SELECT INTO or locking nodes anywhere in the tree
  4. every table is an allowed view in the analytics schema (CTE names are fine)
  5. no dangerous or system functions (pg_*, dblink, lo_*, ...)
  6. every column exists (sqlglot qualify, fail closed)
  7. a row limit is enforced (added if missing, capped if too large)
"""

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError
from sqlglot.optimizer.qualify import qualify

DIALECT = "postgres"

BLOCKED_FUNCTIONS = {
    "dblink",
    "dblink_exec",
    "set_config",
    "current_setting",
    "txid_current",
    "lo_import",
    "lo_export",
    "lo_get",
    "lo_put",
    "version",
    "query_to_xml",
    "table_to_xml",
    "xpath",
    "pg_sleep",
}

_FORBIDDEN_NODE_NAMES = [
    "Insert",
    "Update",
    "Delete",
    "Merge",
    "Drop",
    "Create",
    "Alter",
    "AlterTable",
    "Command",
    "Copy",
    "Into",
    "Lock",
    "TruncateTable",
    "Grant",
    "Revoke",
    "Set",
    "Use",
    "Pragma",
    "Transaction",
    "Commit",
    "Rollback",
    "Analyze",
]
FORBIDDEN_NODES = tuple(
    getattr(exp, name) for name in _FORBIDDEN_NODE_NAMES if hasattr(exp, name)
)
_SET_OP = getattr(exp, "SetOperation", exp.Union)


@dataclass
class ValidationResult:
    ok: bool
    sql: str | None = None
    error: str | None = None
    code: str = "policy"
    tables: list[str] = field(default_factory=list)


class SQLValidator:
    def __init__(
        self,
        catalog: dict[str, set[str]],
        schema: str = "analytics",
        max_rows: int = 1000,
    ):
        self.catalog = {
            t.lower(): {c.lower() for c in cols} for t, cols in catalog.items()
        }
        self.schema = schema.lower()
        self.max_rows = max_rows
        self._sqlglot_schema = {
            self.schema: {
                t: {c: "text" for c in cols} for t, cols in self.catalog.items()
            }
        }

    def validate(self, sql: str) -> ValidationResult:
        sql = (sql or "").strip()
        if not sql:
            return self._fail("Empty SQL.")

        # 1. exactly one statement
        try:
            statements = [
                s for s in sqlglot.parse(sql, dialect=DIALECT) if s is not None
            ]
        except ParseError as e:
            return self._fail(f"SQL does not parse: {_first_line(e)}", "syntax")
        except Exception as e:  # tokenizer errors etc.
            return self._fail(f"SQL could not be read: {_first_line(e)}")
        if len(statements) != 1:
            return self._fail("Exactly one SQL statement is allowed.")
        tree = statements[0]

        # 2. read-only query type
        if not isinstance(tree, (exp.Select, _SET_OP)):
            return self._fail("Only SELECT queries are allowed.")

        # 3. no write / DDL / locking nodes anywhere
        bad = tree.find(*FORBIDDEN_NODES) if FORBIDDEN_NODES else None
        if bad is not None:
            return self._fail(f"Forbidden operation: {type(bad).__name__.upper()}.")

        # 4. tables
        cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
        tables_used: list[str] = []
        for table in tree.find_all(exp.Table):
            name = (table.name or "").lower()
            db = (table.db or "").lower()
            if not name:
                return self._fail("Table-valued functions are not allowed.")
            if table.args.get("catalog"):
                return self._fail("Cross-database references are not allowed.")
            if not db and name in cte_names:
                continue
            if db and db != self.schema:
                return self._fail(f"Schema '{db}' is not allowed. Use {self.schema}.")
            if name not in self.catalog:
                return self._fail(
                    f"Unknown table '{name}'. Allowed: {', '.join(sorted(self.catalog))}."
                )
            if name not in tables_used:
                tables_used.append(name)

        # 5. functions
        for func in tree.find_all(exp.Anonymous):
            fname = (func.name or "").lower()
            if fname in BLOCKED_FUNCTIONS or fname.startswith(("pg_", "lo_")):
                return self._fail(f"Function '{fname}' is not allowed.")

        # 6. columns (fail closed)
        try:
            qualify(
                tree.copy(),
                dialect=DIALECT,
                db=self.schema,
                schema=self._sqlglot_schema,
                validate_qualify_columns=True,
            )
        except Exception as e:
            return self._fail(f"Column check failed: {_first_line(e)}", "column")

        # 7. row limit
        tree = self._enforce_limit(tree)
        return ValidationResult(
            ok=True, code="ok", sql=tree.sql(dialect=DIALECT), tables=tables_used
        )

    def _enforce_limit(self, tree: exp.Expression) -> exp.Expression:
        if isinstance(tree, exp.Select):
            limit = tree.args.get("limit")
            if limit is None:
                return tree.limit(self.max_rows)
            value = limit.expression
            if (
                not isinstance(value, exp.Literal)
                or not value.is_int
                or len(value.this) > 9
                or int(value.this) > self.max_rows
            ):
                return tree.limit(self.max_rows)
            return tree
        # UNION / INTERSECT / EXCEPT: wrap so the cap applies to the whole result
        return exp.select("*").from_(tree.subquery("_q")).limit(self.max_rows)

    @staticmethod
    def _fail(message: str, code: str = "policy") -> ValidationResult:
        return ValidationResult(ok=False, error=message, code=code)


def _first_line(e: Exception) -> str:
    text = str(e).strip().splitlines()
    return text[0] if text else type(e).__name__
