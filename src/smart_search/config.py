"""Settings loaded from environment / .env. This is the only module that reads os.environ."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    db_pool_max: int
    max_rows: int
    stmt_timeout_ms: int
    app_tz: str
    similarity_threshold: float
    embedding_dim: int

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.app_tz)


def _env(key: str, default: str | None = None, required: bool = False) -> str | None:
    val = os.environ.get(key, default)
    if required and not val:
        raise RuntimeError(f"Missing required environment variable: {key}")
    return val


@lru_cache
def get_settings() -> Settings:
    s = Settings(
        db_host=_env("DB_HOST", "localhost"),
        db_port=int(_env("DB_PORT", "5432")),
        db_name=_env("DB_NAME", required=True),
        db_user=_env("DB_USER", required=True),
        db_password=_env("DB_PASSWORD", required=True),
        db_pool_max=int(_env("DB_POOL_MAX", "4")),
        max_rows=int(_env("MAX_ROWS", "200")),
        stmt_timeout_ms=int(_env("STATEMENT_TIMEOUT_MS", "5000")),
        app_tz=_env("APP_TZ", "Asia/Bangkok"),
        similarity_threshold=float(_env("SIMILARITY_THRESHOLD", "0.6")),
        embedding_dim=int(_env("EMBEDDING_DIM", "512")),
    )
    if s.max_rows <= 0:
        raise RuntimeError("MAX_ROWS must be > 0")
    ZoneInfo(s.app_tz)  # raises if the timezone is invalid
    return s
