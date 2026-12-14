import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture(scope="session")
def db_path(tmp_path_factory):
    from ingest import ingest

    p = tmp_path_factory.mktemp("db") / "test.duckdb"
    ingest(db_path=p, verbose=False)
    return p


@pytest.fixture(scope="session")
def con(db_path):
    c = duckdb.connect(str(db_path), read_only=True)
    yield c
    c.close()
