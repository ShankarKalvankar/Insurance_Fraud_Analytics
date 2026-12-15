"""Metrics, threshold selection, and the holdout labels.

This is the ONLY module allowed to read the answer key (eval.claim_fraud_labels). Features and training never do.
"""

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score, roc_curve


def choose_threshold(y, score, amount, cost_inv: float, loss_frac: float) -> float:
    """Pick the score threshold with the lowest total cost.
    cost = cost_inv * (claims flagged) + loss_frac * (claim amount of frauds NOT flagged)."""
    y, score, amount = np.asarray(y, bool), np.asarray(score, float), np.asarray(amount, float)
    cands = np.unique(np.quantile(score, np.linspace(0.5, 1.0, 400)))
    best_t, best_c = float(cands[-1]), np.inf
    for t in cands:
        flagged = score >= t
        cost = cost_inv * flagged.sum() + loss_frac * amount[y & ~flagged].sum()
        if cost < best_c or (cost == best_c and t > best_t):
            best_t, best_c = float(t), cost
    return best_t


def f_beta_threshold(y, score, beta: float = 2.0) -> float:
    """Threshold that maximises F-beta (beta=2 weights recall twice as much as precision)."""
    y, score = np.asarray(y, bool), np.asarray(score, float)
    best_t, best_f = float(score.max()), -1.0
    for t in np.unique(np.quantile(score, np.linspace(0.5, 1.0, 400))):
        flagged = score >= t
        tp = (flagged & y).sum()
        p, r = tp / max(1, flagged.sum()), tp / max(1, y.sum())
        f = (1 + beta**2) * p * r / max(1e-12, beta**2 * p + r)
        if f > best_f:
            best_t, best_f = float(t), float(f)
    return best_t


def recall_target_threshold(y, score, target: float) -> float:
    """Highest threshold whose flagged set still catches at least `target` of the frauds (validation use only)."""
    y, score = np.asarray(y, bool), np.asarray(score, float)
    total = max(1, int(y.sum()))
    best = float(score.min())
    for t in np.unique(score)[::-1]:  # high to low: first one reaching the target is the highest
        if ((score >= t) & y).sum() / total >= target:
            best = float(t)
            break
    return best


def _thin(x, y, n=150):
    if len(x) <= n:
        return [[float(a), float(b)] for a, b in zip(x, y)]
    idx = np.unique(np.linspace(0, len(x) - 1, n).astype(int))
    return [[float(x[i]), float(y[i])] for i in idx]


def metrics(
    y, score, threshold: float, amount=None, cost_inv=None, loss_frac=None, curves: bool = False
) -> dict:
    y, score = np.asarray(y, bool), np.asarray(score, float)
    flagged = score >= threshold
    tp, fp = int((flagged & y).sum()), int((flagged & ~y).sum())
    fn, tn = int((~flagged & y).sum()), int((~flagged & ~y).sum())
    k = max(1, round(0.05 * len(y)))
    top = np.argsort(-score, kind="stable")[:k]
    out = {
        "n": len(y),
        "n_fraud": int(y.sum()),
        "base_rate": float(y.mean()),
        "roc_auc": float(roc_auc_score(y, score)),
        "pr_auc": float(average_precision_score(y, score)),
        "threshold": float(threshold),
        "flagged": int(flagged.sum()),
        "flagged_rate": float(flagged.mean()),
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / (tp + fn) if tp + fn else 0.0,
        "recall_at_top5pct": float(y[top].sum() / max(1, y.sum())),
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }
    if amount is not None and cost_inv is not None:
        amount = np.asarray(amount, float)
        out["total_cost"] = float(cost_inv * flagged.sum() + loss_frac * amount[y & ~flagged].sum())
        out["cost_if_flag_nothing"] = float(loss_frac * amount[y].sum())
    if curves:
        p, r, _ = precision_recall_curve(y, score)
        fpr, tpr, _ = roc_curve(y, score)
        out["pr_curve"] = _thin(r, p)
        out["roc_curve"] = _thin(fpr, tpr)
    return out


def holdout_labels(con) -> pd.Series:
    """claim_id -> is_fraud, for evaluating the live health claims. EVALUATION ONLY."""
    return (
        con.execute("select claim_id, is_fraud from eval.claim_fraud_labels")
        .df()
        .set_index("claim_id")["is_fraud"]
        .astype(bool)
    )
