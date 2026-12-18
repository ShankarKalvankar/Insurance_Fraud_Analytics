"""DuckDB (analytics over the dataset) and SQLite (app state)."""

from functools import lru_cache

import duckdb
from sqlalchemy import create_engine, inspect, text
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
    add_missing_columns(eng, Base.metadata)
    return eng


def add_missing_columns(eng: Engine, metadata) -> list[str]:
    """create_all() makes missing tables but never changes an existing one. Add new nullable columns to old tables
    (e.g. report_handoffs.channel) so an existing var/app_state.sqlite keeps working. Returns what was added.
    """
    added = []
    insp = inspect(eng)
    with eng.begin() as c:
        for table in metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {col["name"] for col in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                if not col.nullable:
                    raise RuntimeError(f"{table.name}.{col.name} is new and NOT NULL: add it by hand")
                ctype = col.type.compile(dialect=eng.dialect)
                c.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ctype}'))
                added.append(f"{table.name}.{col.name}")
    return added


def sqlite_engine() -> Engine:
    return _engine(str(get_settings().sqlite_path))


def sqlite_session() -> Session:
    return Session(sqlite_engine(), expire_on_commit=False)
