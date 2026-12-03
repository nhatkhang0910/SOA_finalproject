import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def pg_url(value):
    url = make_url(value)
    if url.get_backend_name() not in {"postgres", "postgresql"}:
        raise ValueError("PostgreSQL is required")
    return url.set(drivername="postgresql+psycopg")


def open_engine(value):
    return create_engine(pg_url(value), hide_parameters=True, pool_pre_ping=True,
                         pool_size=2, max_overflow=0, pool_timeout=5,
                         connect_args={"connect_timeout": 5, "prepare_threshold": None})


def migration_url():
    return os.environ.get("DATABASE_URL_UNPOOLED") or os.environ["DATABASE_URL"]
