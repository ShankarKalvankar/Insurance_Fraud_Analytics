"""DuckDB (analytics over the dataset) and SQLite (app state)."""

from functools import lru_cache

import duckdb
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .config import get_settings


def duck(read_only: bool = True, path=None) -> duckdb.DuckDBPyConnection:
    p = path or get_settings().duckdb_path
    con = duckdb.connect(str(p), read_only=read_only)
    con.execute("SET TimeZone='UTC'")
    return con


@lru_cache
def _engine(path: str) -> Engine:
    from .models_sql import Base

    s = get_settings()
    s.var_dir.mkdir(parents=True, exist_ok=True)
    eng = create_engine(f"sqlite:///{path}", future=True, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    return eng


def sqlite_engine() -> Engine:
    return _engine(str(get_settings().sqlite_path))


def sqlite_session() -> Session:
    return Session(sqlite_engine(), expire_on_commit=False)
