from functools import lru_cache

from sqlalchemy import Engine, create_engine

from yrc.core.config import get_settings

SCHEMA_REVISION = "0003"


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=15000"},
        hide_parameters=True,
    )
