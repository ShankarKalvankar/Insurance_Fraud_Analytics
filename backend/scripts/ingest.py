"""Load the dataset CSVs into DuckDB (var/fraud.duckdb). Idempotent: rebuilds the file each run.

Schemas: silver, gold, ref, config, pipeline (from csv/<folder>), live (bronze_live_arrivals, raw),
eval (answer_key - evaluation only, never used for features), meta (ingest log).
Data/ is only read, never written.
"""

import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings

FOLDER_TO_SCHEMA = {
    "silver": "silver",
    "gold": "gold",
    "ref": "ref",
    "config": "config",
    "pipeline": "pipeline",
    "bronze_live_arrivals": "live",
    "answer_key": "eval",
}
# columns that look numeric but are identifiers (keep leading zeros) -> VARCHAR
ID_LIKE = ("phone", "pincode", "pan_token", "tpa_policy_ref_raw", "mobile")


def _load(con, schema: str, table: str, path: Path) -> int:
    src = f"read_csv('{path}', header=true, sample_size=-1)"
    cols = con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()
    types = {c[0]: "VARCHAR" for c in cols if any(k in c[0].lower() for k in ID_LIKE)}
    opt = f", types={types}" if types else ""
    con.execute(
        f"CREATE TABLE {schema}.{table} AS SELECT * FROM read_csv('{path}', header=true, sample_size=-1{opt})"
    )
    # 't'/'f' flags -> BOOLEAN
    for name, typ, *_ in con.execute(f"DESCRIBE {schema}.{table}").fetchall():
        if typ != "VARCHAR":
            continue
        vals = {
            r[0]
            for r in con.execute(
                f'SELECT DISTINCT "{name}" FROM {schema}.{table} WHERE "{name}" IS NOT NULL'
            ).fetchall()
        }
        if vals and vals <= {"t", "f"}:
            con.execute(f'ALTER TABLE {schema}.{table} ALTER "{name}" TYPE BOOLEAN USING ("{name}" = \'t\')')
    return con.execute(f"SELECT count(*) FROM {schema}.{table}").fetchone()[0]


def ingest(data_dir: Path | None = None, db_path: Path | None = None, verbose: bool = True) -> dict:
    s = get_settings()
    csv_dir = (Path(data_dir) / "csv") if data_dir else s.csv_dir
    db_path = Path(db_path) if db_path else s.duckdb_path
    if not csv_dir.is_dir():
        raise SystemExit(f"csv folder not found: {csv_dir} (check DATA_DIR)")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = duckdb.connect(str(tmp))
    for sch in [*FOLDER_TO_SCHEMA.values(), "meta", "scores"]:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {sch}")
    con.execute(
        "CREATE TABLE meta.ingest_log(schema_name VARCHAR, table_name VARCHAR, rows BIGINT, source VARCHAR, ingested_at TIMESTAMP)"
    )
    counts = {}
    for folder, schema in FOLDER_TO_SCHEMA.items():
        for f in sorted((csv_dir / folder).glob("*.csv")):
            t0 = time.time()
            n = _load(con, schema, f.stem, f)
            counts[f"{schema}.{f.stem}"] = n
            con.execute(
                "INSERT INTO meta.ingest_log VALUES (?,?,?,?,?)",
                [
                    schema,
                    f.stem,
                    n,
                    str(f.relative_to(csv_dir.parent)),
                    datetime.now(UTC).replace(tzinfo=None),
                ],
            )
            if verbose:
                print(f"  {schema}.{f.stem:34s}{n:>8,}  ({time.time() - t0:.1f}s)")
    f = csv_dir / "data_dictionary.csv"
    counts["meta.data_dictionary"] = _load(con, "meta", "data_dictionary", f)
    # helpful indexes for the API phase
    for stmt in [
        "CREATE INDEX IF NOT EXISTS ix_claims_id ON silver.claims(claim_id)",
        "CREATE INDEX IF NOT EXISTS ix_claims_policy ON silver.claims(policy_number)",
        "CREATE INDEX IF NOT EXISTS ix_events_claim ON silver.claim_events(claim_id)",
        "CREATE INDEX IF NOT EXISTS ix_docs_claim ON silver.claim_documents(claim_id)",
    ]:
        con.execute(stmt)
    con.close()
    tmp.replace(db_path)  # atomic swap
    if verbose:
        print(f"wrote {db_path}")
    return counts


if __name__ == "__main__":
    ingest()
