"""Database access: a read-only psycopg3 connection pool and the single query path.

Every query funnels through here. Connections open read-only with a statement timeout
and session timezone = APP_TZ, so timestamptz values come back as Bangkok-aware datetimes.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from . import guard
from .config import get_settings

settings = get_settings()

_pool: ConnectionPool | None = None


def _conninfo() -> str:
    s = settings
    return (
        f"host={s.db_host} port={s.db_port} dbname={s.db_name} "
        f"user={s.db_user} password={s.db_password}"
    )


def _options() -> str:
    s = settings
    return (
        f"-c default_transaction_read_only=on "
        f"-c statement_timeout={s.stmt_timeout_ms} "
        f"-c idle_in_transaction_session_timeout={s.stmt_timeout_ms * 4} "
        f"-c timezone={s.app_tz}"
    )


def get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            _conninfo(),
            kwargs={"options": _options(), "row_factory": dict_row},
            min_size=1,
            max_size=settings.db_pool_max,
            open=True,
        )
    return _pool


def _serialize_value(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    return v


def _serialize_row(row: dict) -> dict:
    return {k: _serialize_value(v) for k, v in row.items()}


def run_raw(sql: str, params=None, *, binary: bool = False, timeout_ms: int | None = None) -> list[dict]:
    """Run a query inside a read-only transaction.

    `params` is passed through as-is: None means send the SQL verbatim (so literal '%' in
    raw run_sql queries isn't treated as a placeholder); a dict triggers named-parameter binding.
    `binary=True` fetches results in binary (much faster/smaller for float8[] embeddings).
    `timeout_ms` overrides statement_timeout for this transaction (heavier analytic reads).
    """
    pool = get_pool()
    with pool.connection() as conn:
        with conn.transaction():
            if timeout_ms is not None:
                conn.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
            cur = conn.execute(sql, params, binary=binary)
            rows = cur.fetchall()
    return [_serialize_row(r) for r in rows]


def guarded_query(sql: str, params=None, max_rows: int | None = None) -> list[dict]:
    """Validate a raw user query, wrap it with a row cap, and run it read-only."""
    final = guard.validate_and_wrap(sql, max_rows or settings.max_rows)
    return run_raw(final, params)


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None
