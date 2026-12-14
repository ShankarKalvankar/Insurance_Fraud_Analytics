"""Score claims with the saved artifacts (shared by scripts/score_all.py and, later, the API and agent)."""

import json

import joblib
import pandas as pd
import xgboost as xgb

from ..config import get_settings
from . import explain as X
from . import features as F
from . import rules as R
from .train import hybrid_score, iso_score, ml_percentile


class Scorer:
    def __init__(self, con):
        a = get_settings().artifacts_dir
        self.bundle = joblib.load(a / "bundle.joblib")
        self.booster = xgb.Booster()
        self.booster.load_model(str(a / "xgb_model.json"))
        self.ref, self.con = F.Reference(con), con
        self.rules = R.load_rules(con)
        self.version = self.bundle["version"]

    def score(self, canon: pd.DataFrame, reasons_k: int = 5) -> pd.DataFrame:
        b = self.bundle
        Xf = F.build_features(canon, self.ref)
        raw = self.booster.predict(xgb.DMatrix(Xf, feature_names=list(Xf.columns)))
        prob = b["calibrator"].predict(raw)
        pct = ml_percentile(prob, b["ml_reference_sorted"])
        rule = R.rule_score(F.rule_inputs(canon, self.ref), self.rules).to_numpy()
        hyb = hybrid_score(pct, rule, b["hybrid_ml_weight"])
        iso = iso_score(b["isolation_forest"], Xf)
        reasons = X.top_reasons(X.contributions(self.booster, Xf), Xf, k=reasons_k)
        return pd.DataFrame(
            {
                "claim_id": canon.claim_id.to_numpy(),
                "rule_score": rule,
                "ml_prob": prob,
                "ml_percentile": pct,
                "hybrid_score": hyb,
                "isolation_score": iso,
                "flagged": hyb >= b["thresholds"]["hybrid"],
                "model_version": self.version,
                "shap_reasons": [json.dumps(r) for r in reasons],
            }
        )
