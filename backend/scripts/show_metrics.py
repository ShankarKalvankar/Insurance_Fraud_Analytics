"""Print the metrics tables from metrics.json as markdown.  Usage: python backend/scripts/show_metrics.py"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings

NAMES = {
    "rules": "Rules (recomputed)",
    "logreg": "Logistic regression",
    "random_forest": "Random forest",
    "xgboost": "XGBoost base features (baseline)",
    "hybrid": "Hybrid, base XGBoost (baseline)",
    "xgboost_extended": "XGBoost extended features (MAIN)",
    "hybrid_extended": "Hybrid, extended XGBoost (MAIN)",
    "isolation_forest": "Isolation Forest (unsupervised)",
}


def table(title, sec):
    print(f"\n**{title}**\n")
    print(
        "| Model | ROC-AUC | PR-AUC | Threshold | Flagged | Precision | Recall | Recall@top5% | TP | FP | FN |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    rows = [(NAMES[k], sec[k]) for k in NAMES]
    for n, d in rows:
        c = d["confusion"]
        print(
            f"| {n} | {d['roc_auc']:.3f} | {d['pr_auc']:.3f} | {d['threshold']:.3g} | {d['flagged']} | {d['precision']:.3f} | {d['recall']:.3f} | "
            f"{d['recall_at_top5pct']:.3f} | {c['tp']} | {c['fp']} | {c['fn']} |"
        )


def main():
    m = json.loads((get_settings().artifacts_dir / "metrics.json").read_text())
    sp = m["split"]
    print(
        f"model {m['model_version']} | seed {m['seed']} | train {sp['train_rows']:,} rows ({sp['train_fraud']} fraud) < {sp['split_date']} | "
        f"validation {sp['val_rows']:,} rows ({sp['val_fraud']} fraud)"
    )
    print(f"settings: {m['settings']}")
    e = m["extended_model"]
    print(f"thresholds (main, from validation): {m['thresholds']}")
    table(
        "Time-split validation (claim_month >= 2025-01-01; thresholds chosen here, so threshold columns are optimistic)",
        m["validation_time_split"],
    )
    table("Holdout: 9,347 live health claims scored against the answer key", m["holdout_live_health"])
    print(
        "\n**5-fold stratified CV on the train period (mean +/- std)**\n\n| Model | ROC-AUC | PR-AUC |\n|---|---|---|"
    )
    for k, v in m["cv_train_period"].items():
        print(
            f"| {NAMES.get(k, k)} | {v['roc_auc_mean']:.3f} +/- {v['roc_auc_std']:.3f} | {v['pr_auc_mean']:.3f} +/- {v['pr_auc_std']:.3f} |"
        )
    print(
        "\n**Hybrid weight (ML share) effect, MAIN model, ranking quality only** (threshold fixed, so flagged counts are not comparable)\n"
    )
    print(
        "| ML weight | val ROC | val PR | val R@5% | holdout ROC | holdout PR | holdout R@5% |\n|---|---|---|---|---|---|---|"
    )
    for w, v in e["hybrid_weight_effect_validation"].items():
        h = e["hybrid_weight_effect_holdout"][w]
        print(
            f"| {w} | {v['roc_auc']:.3f} | {v['pr_auc']:.3f} | {v['recall_at_top5pct']:.3f} | {h['roc_auc']:.3f} | {h['pr_auc']:.3f} | {h['recall_at_top5pct']:.3f} |"
        )
    print(
        "\n**Top features of the main model (gain)**: "
        + ", ".join(f"{f['feature']} ({f['gain']:.0f})" for f in m["feature_importance"][:8])
    )
    print(f"\nHigh-risk doctors learned from the train period: {', '.join(e['ring_doctors'])}")


if __name__ == "__main__":
    main()
