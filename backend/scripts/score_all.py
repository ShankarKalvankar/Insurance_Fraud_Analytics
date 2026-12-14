"""Score every health claim (9,347 in silver + the 24 live arrivals) and write the results.

Writes: DuckDB scores.claim_scores, DuckDB gold.model_scores_writeback, and var/model_scores_writeback.csv.
Data/ is read-only, so the writeback CSV goes to var/ (not Data/csv/gold/).   Usage: python backend/scripts/score_all.py
"""

import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings
from app.ml import features as F
from app.ml.scoring import Scorer
from app.services.claims_service import build_claims_list

WRITER = "scripts/score_all.py"


def score_all(db_path=None, out_csv=None, verbose=True) -> pd.DataFrame:
    s = get_settings()
    db_path = db_path or s.duckdb_path
    out_csv = out_csv or (s.var_dir / "model_scores_writeback.csv")
    con = duckdb.connect(str(db_path))
    sc = Scorer(con)
    parts = []
    for origin in ("silver", "live"):
        canon = F.live_frame(con, origin)
        r = sc.score(canon)
        r.insert(1, "origin", origin)
        parts.append(r)
        if verbose:
            print(f"scored {len(r):,} {origin} claims")
    res = pd.concat(parts, ignore_index=True)
    now = datetime.now(UTC).replace(tzinfo=None)
    res["scored_at"] = now
    thr = sc.bundle["thresholds"]

    con.execute("DROP TABLE IF EXISTS scores.claim_scores")
    con.execute("CREATE TABLE scores.claim_scores AS SELECT * FROM res")
    wb = []
    for name, col, t in (
        ("xgboost_extended_calibrated", "ml_prob", thr["xgboost"]),
        ("hybrid", "hybrid_score", thr["hybrid"]),
    ):
        w = pd.DataFrame(
            {
                "claim_id": res.claim_id,
                "model_name": name,
                "model_version": sc.version,
                "score": res[col],
                "label": ["flagged" if v >= t else "not_flagged" for v in res[col]],
                "scored_at": now,
                "written_by": WRITER,
            }
        )
        wb.append(w)
    wb = pd.concat(wb, ignore_index=True)
    wb.insert(0, "writeback_id", [f"WB-{i + 1:06d}" for i in range(len(wb))])
    n_list = build_claims_list(con)
    con.execute("DELETE FROM gold.model_scores_writeback")
    con.execute("INSERT INTO gold.model_scores_writeback SELECT * FROM wb")
    con.close()
    Path(out_csv).parent.mkdir(parents=True, exist_ok=True)
    wb.to_csv(out_csv, index=False)
    if verbose:
        print(f"wrote {len(wb):,} writeback rows -> DuckDB gold.model_scores_writeback and {out_csv}")
        print(f"built scores.claims_list ({n_list:,} claims) for the API")
        print(f"flagged by hybrid (thr {thr['hybrid']:.2f}): {int(res.flagged.sum()):,} of {len(res):,}")
    return res


if __name__ == "__main__":
    score_all()
