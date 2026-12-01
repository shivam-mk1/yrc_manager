from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url

from yrc.core.config import get_settings

SCHEMA_REVISION = "0015"


@lru_cache
def get_engine() -> Engine:
    url = make_url(get_settings().database_url)
    # Preserve trusted URL session options (e.g. an isolated staging search_path).
    options = str(url.query.get("options", "")) + " -c statement_timeout=15000"
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={"connect_timeout": 5, "options": options},
        hide_parameters=True,
    )
