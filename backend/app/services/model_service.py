import json

import numpy as np

from ..config import get_settings
from ..ml import evaluate as E
from .claims_service import rows, scored_cte

SCORES = {"hybrid": "hybrid_score", "ml_prob": "ml_prob", "rule_score": "rule_score"}


COMPARE_KEYS = ("roc_auc", "pr_auc", "precision", "recall", "recall_at_top5pct", "flagged", "total_cost")


def compare_main_vs_extended(m: dict) -> dict:
    """Main scorer (XGBoost, extended features) vs the baseline (XGBoost, base features) on the same holdout.

    Thresholds and cut-offs were chosen on validation data; the holdout is only used to report.
    """
    h = m["holdout_live_health"]
    base, main = h["xgboost"], h["xgboost_extended"]
    pick = lambda d: {k: d[k] for k in COMPARE_KEYS}
    wins = {
        k: ("main" if main[k] > base[k] else "baseline") for k in ("pr_auc", "recall_at_top5pct", "roc_auc")
    }
    return {
        "dataset": "holdout: 9,347 health claims in silver.claims (labels: answer key, evaluation only)",
        "main_extended_xgboost": pick(main),
        "baseline_base_xgboost": pick(base),
        "main_hybrid": pick(h["hybrid_extended"]),
        "baseline_hybrid": pick(h["hybrid"]),
        "winner": wins,
        "caveat": "Single holdout with 192 frauds: differences of a few points are within noise. "
        "The main model trains on a different (30k) history table than the baseline.",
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


def threshold_sweep(con, eff: dict, step: float = 0.5) -> dict:
    """Precision / recall / flagged count at every cut-off from 0 to 100 on the hybrid score (holdout health claims).

    One call feeds the Model monitor slider, so moving it needs no further requests. Labels: evaluation only.
    """
    cte, p = scored_cte(eff)
    r = rows(
        con,
        f"WITH {cte} SELECT claim_id, hybrid_score AS s, claim_amount FROM c WHERE hybrid_score IS NOT NULL",
        p,
    )
    labels = E.holdout_labels(con)
    y = np.array([bool(labels.get(x["claim_id"], False)) for x in r])
    s = np.array([x["s"] for x in r], float)
    amt = np.array([x["claim_amount"] for x in r], float)
    cfg = get_settings()
    points = []
    for t in np.arange(0, 100 + step, step):
        f = s >= t
        tp, fp = int((f & y).sum()), int((f & ~y).sum())
        points.append(
            {
                "t": round(float(t), 2),
                "flagged": int(f.sum()),
                "tp": tp,
                "fp": fp,
                "fn": int(y.sum()) - tp,
                "precision": tp / (tp + fp) if tp + fp else None,
                "recall": tp / max(1, int(y.sum())),
                "cost": float(cfg.cost_investigation * f.sum() + cfg.fraud_loss_fraction * amt[y & ~f].sum()),
            }
        )
    return {
        "dataset": "holdout: health claims in silver.claims (labels: answer key, evaluation only)",
        "n": len(y),
        "n_fraud": int(y.sum()),
        "cost_if_flag_nothing": float(cfg.fraud_loss_fraction * amt[y].sum()),
        "cost_investigation": cfg.cost_investigation,
        "high": eff["risk_high_hybrid"],
        "medium": eff["risk_medium_hybrid"],
        "ml_weight": eff["hybrid_ml_weight"],
        "points": points,
    }
