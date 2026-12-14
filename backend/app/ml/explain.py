"""Per-claim explanations from XGBoost pred_contribs (SHAP-style values in log-odds)."""

import numpy as np
import pandas as pd
import xgboost as xgb

from .features import HUMAN


def contributions(booster: xgb.Booster, X: pd.DataFrame) -> pd.DataFrame:
    """Signed contribution of each feature to the raw (log-odds) score. Rows sum to the margin (with bias)."""
    c = booster.predict(xgb.DMatrix(X, feature_names=list(X.columns)), pred_contribs=True)
    out = pd.DataFrame(c[:, :-1], columns=X.columns, index=X.index)
    out["_bias"] = c[:, -1]
    return out


def reason_text(feature: str, value: float, contrib: float) -> str:
    tpl = HUMAN.get(feature, feature)
    try:
        label = tpl.format(v=value)
    except (ValueError, KeyError):
        label = tpl
    return f"{label}: {contrib:+.2f}"


def top_reasons(contribs: pd.DataFrame, X: pd.DataFrame, k: int = 5) -> list[list[dict]]:
    """For each row, the k features with the largest |contribution| (signed), with readable text."""
    feats = [c for c in contribs.columns if c != "_bias"]
    C = contribs[feats].to_numpy()
    V = X[feats].to_numpy()
    res = []
    for i in range(len(C)):
        order = np.argsort(-np.abs(C[i]))[:k]
        res.append(
            [
                {
                    "feature": feats[j],
                    "value": None if np.isnan(V[i, j]) else float(V[i, j]),
                    "contribution": float(C[i, j]),
                    "text": reason_text(feats[j], V[i, j], C[i, j]),
                }
                for j in order
            ]
        )
    return res
