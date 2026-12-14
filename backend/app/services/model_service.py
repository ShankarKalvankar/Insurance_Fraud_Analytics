import json

import numpy as np

from ..config import get_settings
from ..ml import evaluate as E
from .claims_service import rows, scored_cte

SCORES = {"hybrid": "hybrid_score", "ml_prob": "ml_prob", "rule_score": "rule_score"}


COMPARE_KEYS = ("roc_auc", "pr_auc", "precision", "recall", "recall_at_top5pct", "flagged", "total_cost")


def compare_main_vs_extended(m: dict) -> dict:
    """Main scorer (base XGBoost) vs the second model (extended features) on the same holdout.

    The holdout is only used to report; neither model was tuned on it. The decision to switch stays with the user.
    """
    base, ext = m["holdout_live_health"]["xgboost"], m["extended_model"]["holdout_live_health"]
    pick = lambda d: {k: d[k] for k in COMPARE_KEYS}
    wins = {k: ("extended" if ext[k] > base[k] else "base") for k in ("pr_auc", "recall_at_top5pct")}
    return {
        "dataset": "holdout: 9,347 health claims in silver.claims (labels: answer key, evaluation only)",
        "main_base_xgboost": pick(base),
        "second_extended_xgboost": pick(ext),
        "hybrid_reference": pick(m["holdout_live_health"]["hybrid"]),
        "winner": wins,
        "caveat": "Single holdout with 192 frauds: differences of a few points are within noise. "
        "The extended model also trains on a different (30k) history table.",
    }


def load_metrics(curves: bool = False) -> dict | None:
    p = get_settings().artifacts_dir / "metrics.json"
    if not p.exists():
        return None
    m = json.loads(p.read_text())
    m["comparison"] = compare_main_vs_extended(m)
    if not curves:
        for sec in ("validation_time_split", "holdout_live_health"):
            for d in m[sec].values():
                d.pop("pr_curve", None)
                d.pop("roc_curve", None)
    return m


def threshold_report(con, eff: dict, score: str, value: float) -> dict:
    """Precision/recall/flagged count on the holdout (9,347 health claims) at a chosen threshold. Labels: evaluation only."""
    col = SCORES[score]
    cte, p = scored_cte(eff)
    r = rows(con, f"WITH {cte} SELECT claim_id, {col} AS s, claim_amount FROM c WHERE {col} IS NOT NULL", p)
    labels = E.holdout_labels(con)
    y = np.array([bool(labels.get(x["claim_id"], False)) for x in r])
    s = np.array([x["s"] for x in r], float)
    amt = np.array([x["claim_amount"] for x in r], float)
    cfg = get_settings()
    m = E.metrics(y, s, value, amt, cfg.cost_investigation, cfg.fraud_loss_fraction)
    keep = (
        "n",
        "n_fraud",
        "threshold",
        "flagged",
        "flagged_rate",
        "precision",
        "recall",
        "confusion",
        "total_cost",
        "cost_if_flag_nothing",
    )
    return {"score": score, "dataset": "holdout: health claims in silver.claims", **{k: m[k] for k in keep}}
