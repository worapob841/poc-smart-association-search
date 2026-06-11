"""Read-only SQL guard (pure functions, no DB access).

Layer B of the defense-in-depth: validate a raw user query is a single read-only
SELECT/WITH, then wrap it to force a row cap. Layer A (the server-side read-only
transaction) is the real guarantee; this layer gives clearer errors and blocks
data-modifying CTEs (e.g. `WITH x AS (...) DELETE ...`) early.
"""

from __future__ import annotations

import re

_ALLOWED_START = re.compile(r"^\s*\(*\s*(select|with)\b", re.IGNORECASE)

_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|merge|"
    r"call|do|vacuum|analyze|reindex|refresh|lock|set|reset|begin|commit|rollback|"
    r"savepoint|pg_read_file|pg_ls_dir|lo_import|lo_export|dblink|pg_sleep)\b",
    re.IGNORECASE,
)

# Single-quoted string literals (handles '' escapes) — stripped before keyword scan
# so that e.g. WHERE action = 'DELETE' is not flagged as a DELETE statement.
_STRING_LITERAL = re.compile(r"'(?:[^']|'')*'")


class GuardError(ValueError):
    """Raised when a query is not an allowed read-only statement."""


def validate_and_wrap(sql: str, max_rows: int) -> str:
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        raise GuardError("Empty query.")
    if ";" in stripped:
        raise GuardError("Only a single statement is allowed (no ';').")
    if "--" in stripped or "/*" in stripped:
        raise GuardError("SQL comments are not allowed.")
    if not _ALLOWED_START.match(stripped):
        raise GuardError("Only read-only SELECT/WITH queries are allowed.")

    scan_target = _STRING_LITERAL.sub("''", stripped)
    m = _FORBIDDEN.search(scan_target)
    if m:
        raise GuardError(f"Disallowed keyword in query: '{m.group(1).upper()}'.")

    return f"SELECT * FROM (\n{stripped}\n) AS _capped LIMIT {int(max_rows)}"
