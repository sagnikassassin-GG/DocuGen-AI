from functools import lru_cache

from sqlalchemy import create_engine

from backend.config import settings


@lru_cache
def engine(worker: bool = False):
    config = settings()
    url = config.worker_database_url if worker else config.database_url
    return create_engine(
        url.get_secret_value(),
        hide_parameters=True,
        pool_pre_ping=True,
        pool_timeout=3,
        connect_args={"connect_timeout": 2, "options": "-c statement_timeout=3000"},
    )
