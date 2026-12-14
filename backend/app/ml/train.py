"""Train and compare: rules, logistic regression, random forest, XGBoost (+calibration), Isolation Forest, hybrid.

Protocol (all on silver.health_claims_history unless noted):
  * time split: train = claim_month < 2025-01-01, validate = the rest
  * 5-fold stratified CV on the TRAIN period only (the validation period stays untouched)
  * the CV out-of-fold scores are used to fit the calibrator, pick thresholds, and define the ML percentile scale
  * XGBoost n_estimators is chosen once by early stopping on the last 6 train months
  * holdout: the 9,347 health claims in silver.claims (all after the history period), labels from the answer key
"""

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.config import get_settings
from app.ml import evaluate as E
from app.ml import features as F
from app.ml import rules as R

SPLIT_DATE = pd.Timestamp("2025-01-01")
ES_DATE = pd.Timestamp("2024-07-01")  # inside train: early-stopping window starts here
HYBRID_WEIGHTS = [0.0, 0.25, 0.5, 0.7, 0.85, 1.0]


class Calibrator:
    """Maps a raw model score to a probability. Platt (sigmoid) or isotonic."""

    def __init__(self, method="sigmoid"):
        self.method = method

    @staticmethod
    def _logit(p):
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return np.log(p / (1 - p)).reshape(-1, 1)

    def fit(self, raw, y):
        if self.method == "isotonic":
            self.m = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(raw, y)
        else:
            self.m = LogisticRegression(alpha=1e-4).fit(self._logit(raw), y)
        return self

    def predict(self, raw):
        raw = np.asarray(raw, float)
        return (
            self.m.predict(raw) if self.method == "isotonic" else self.m.predict_proba(self._logit(raw))[:, 1]
        )


def make_lr():
    cat = ["hospital_code", "procedure_code_enc"]
    pre = lambda cols: ColumnTransformer(
        [
            ("oh", OneHotEncoder(handle_unknown="ignore"), cat),
            (
                "num",
                make_pipeline(SimpleImputer(strategy="median"), StandardScaler()),
                [c for c in cols if c not in cat],
            ),
        ]
    )
    return lambda cols: make_pipeline(
        pre(cols), LogisticRegression(class_weight="balanced", max_iter=3000, alpha=2.0)
    )


def make_rf(seed):
    return make_pipeline(
        SimpleImputer(strategy="median"),
        RandomForestClassifier(
            n_estimators=300,
            min_samples_leaf=20,
            class_weight="balanced_subsample",
            n_jobs=2,
            random_state=seed,
        ),
    )


def make_xgb(y, seed, n_estimators):
    spw = float((~y).sum() / max(1, y.sum()))
    return xgb.XGBClassifier(
        n_estimators=n_estimators,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        min_child_weight=5,
        scale_pos_weight=spw,
        eval_metric="aucpr",
        tree_method="hist",
        n_jobs=2,
        random_state=seed,
    )


def make_iso(seed):
    return make_pipeline(
        SimpleImputer(strategy="median"), IsolationForest(n_estimators=200, random_state=seed, n_jobs=2)
    )


def iso_score(model, X):
    return -model.score_samples(X)  # higher = more anomalous


def pick_n_estimators(X, y, dates, seed) -> int:
    a, b = (dates < ES_DATE).to_numpy(), (dates >= ES_DATE).to_numpy()
    m = make_xgb(y[a], seed, 600)
    m.set_params(early_stopping_rounds=40)
    m.fit(X[a], y[a], eval_set=[(X[b], y[b])], verbose=False)
    return int(max(60, m.best_iteration + 1))


def fit_all(Xtr, ytr, n_est, seed, lr_factory, with_iso=True):
    ms = {
        "logreg": lr_factory(list(Xtr.columns)).fit(Xtr, ytr),
        "random_forest": make_rf(seed).fit(Xtr, ytr),
        "xgboost": make_xgb(ytr, seed, n_est).fit(Xtr, ytr),
    }
    if with_iso:
        ms["isolation_forest"] = make_iso(seed).fit(Xtr)
    return ms


def raw_scores(models, X):
    s = {
        "logreg": models["logreg"].predict_proba(X)[:, 1],
        "random_forest": models["random_forest"].predict_proba(X)[:, 1],
        "xgboost_raw": models["xgboost"].predict_proba(X)[:, 1],
    }
    if "isolation_forest" in models:
        s["isolation_forest"] = iso_score(models["isolation_forest"], X)
    return s


def ml_percentile(prob, ref_sorted):
    return np.searchsorted(ref_sorted, prob, side="right") / len(ref_sorted) * 100.0


def hybrid_score(ml_pct, rule, w):
    return w * np.asarray(ml_pct) + (1 - w) * np.asarray(rule, float)


def run_training(con=None, seed=None, quiet=False) -> dict:
    s = get_settings()
    seed = s.random_seed if seed is None else seed
    log = (lambda *a: None) if quiet else print
    import duckdb

    con = con or duckdb.connect(str(s.duckdb_path), read_only=True)
    ref = F.Reference(con)
    rules = R.load_rules(con)
    cost_kw = {"cost_inv": s.cost_investigation, "loss_frac": s.fraud_loss_fraction}

    # ------------------------------------------------------------ data
    hist = F.history_frame(con)
    X = F.build_features(hist, ref)
    y = hist["label"].to_numpy(bool)
    amt = hist["claim_amount"].to_numpy()
    rule = R.rule_score(F.rule_inputs(hist, ref), rules).to_numpy()
    tr, va = (hist.event_date < SPLIT_DATE).to_numpy(), (hist.event_date >= SPLIT_DATE).to_numpy()
    Xtr, ytr, Xva, yva = X[tr], y[tr], X[va], y[va]
    log(
        f"history: {len(hist):,} rows | train {tr.sum():,} ({ytr.sum()} fraud) | validation {va.sum():,} ({yva.sum()} fraud)"
    )

    n_est = pick_n_estimators(X, y, hist.event_date, seed)
    log(f"xgboost n_estimators (early stopping on 2024-07..2024-12): {n_est}")
    lr_factory = make_lr()

    # ------------------------------------------------------------ 5-fold CV on the train period (OOF scores)
    skf = StratifiedKFold(5, shuffle=True, random_state=seed)
    oof = {k: np.zeros(len(Xtr)) for k in ["logreg", "random_forest", "xgboost_raw", "isolation_forest"]}
    folds = []
    Xtr_r, ytr_r = Xtr.reset_index(drop=True), ytr
    for i, (a, b) in enumerate(skf.split(Xtr_r, ytr_r)):
        ms = fit_all(Xtr_r.iloc[a], ytr_r[a], n_est, seed, lr_factory)
        sc = raw_scores(ms, Xtr_r.iloc[b])
        for k, arr in oof.items():
            arr[b] = sc[k]
        rec = {"fold": i + 1}
        for k, v in {**sc, "rules": rule[tr][b]}.items():
            rec[f"{k}_roc"], rec[f"{k}_pr"] = roc_auc_score(ytr_r[b], v), average_precision_score(ytr_r[b], v)
        folds.append(rec)
        log(f"  CV fold {i + 1}/5 done")
    cv = {}
    for k in ["rules", "logreg", "random_forest", "xgboost_raw", "isolation_forest"]:
        r_, p_ = [f[f"{k}_roc"] for f in folds], [f[f"{k}_pr"] for f in folds]
        cv["xgboost" if k == "xgboost_raw" else k] = {
            "roc_auc_mean": float(np.mean(r_)),
            "roc_auc_std": float(np.std(r_)),
            "pr_auc_mean": float(np.mean(p_)),
            "pr_auc_std": float(np.std(p_)),
        }

    # ------------------------------------------------------------ calibration, ML percentile scale, thresholds (from OOF)
    cal = Calibrator(s.calibration_method).fit(oof["xgboost_raw"], ytr)
    oof_cal = cal.predict(oof["xgboost_raw"])
    ref_sorted = np.sort(oof_cal)
    oof_pct = ml_percentile(oof_cal, ref_sorted)
    w = s.hybrid_ml_weight
    thr = {
        "rules": E.choose_threshold(ytr, rule[tr], amt[tr], **cost_kw),
        "logreg": E.choose_threshold(ytr, oof["logreg"], amt[tr], **cost_kw),
        "random_forest": E.choose_threshold(ytr, oof["random_forest"], amt[tr], **cost_kw),
        "xgboost": E.choose_threshold(ytr, oof_cal, amt[tr], **cost_kw),
        "hybrid": E.choose_threshold(ytr, hybrid_score(oof_pct, rule[tr], w), amt[tr], **cost_kw),
        "isolation_forest": E.choose_threshold(ytr, oof["isolation_forest"], amt[tr], **cost_kw),
    }
    log("thresholds (cost-based, from train OOF):", {k: round(v, 4) for k, v in thr.items()})

    # ------------------------------------------------------------ final fit on the whole train period -> time-split validation
    final = fit_all(Xtr, ytr, n_est, seed, lr_factory)
    sv = raw_scores(final, Xva)
    xgb_cal_va = cal.predict(sv["xgboost_raw"])
    pct_va = ml_percentile(xgb_cal_va, ref_sorted)
    scores_va = {
        "rules": rule[va],
        "logreg": sv["logreg"],
        "random_forest": sv["random_forest"],
        "xgboost": xgb_cal_va,
        "hybrid": hybrid_score(pct_va, rule[va], w),
        "isolation_forest": sv["isolation_forest"],
    }
    val = {k: E.metrics(yva, v, thr[k], amt[va], curves=True, **cost_kw) for k, v in scores_va.items()}
    weight_effect_val = {
        str(wt): _short(E.metrics(yva, hybrid_score(pct_va, rule[va], wt), thr["hybrid"], amt[va], **cost_kw))
        for wt in HYBRID_WEIGHTS
    }

    # ------------------------------------------------------------ holdout: live health claims, labels from the answer key
    live = F.live_frame(con, "silver")
    labels = E.holdout_labels(con)
    yl = labels.reindex(live.claim_id).to_numpy(bool)
    Xl = F.build_features(live, ref)
    rule_l = R.rule_score(F.rule_inputs(live, ref), rules).to_numpy()
    sl = raw_scores(final, Xl)
    xgb_cal_l = cal.predict(sl["xgboost_raw"])
    pct_l = ml_percentile(xgb_cal_l, ref_sorted)
    scores_l = {
        "rules": rule_l,
        "logreg": sl["logreg"],
        "random_forest": sl["random_forest"],
        "xgboost": xgb_cal_l,
        "hybrid": hybrid_score(pct_l, rule_l, w),
        "isolation_forest": sl["isolation_forest"],
    }
    amt_l = live.claim_amount.to_numpy()
    hold = {k: E.metrics(yl, v, thr[k], amt_l, curves=True, **cost_kw) for k, v in scores_l.items()}
    weight_effect_hold = {
        str(wt): _short(E.metrics(yl, hybrid_score(pct_l, rule_l, wt), thr["hybrid"], amt_l, **cost_kw))
        for wt in HYBRID_WEIGHTS
    }

    # ------------------------------------------------------------ optional: XGBoost with extended features (30k extended set)
    ext, ext_art = _extended(
        con, ref, live, yl, amt_l, seed, n_est, cal_method=s.calibration_method, cost_kw=cost_kw
    )

    # ------------------------------------------------------------ feature importance + artifacts
    gain = final["xgboost"].get_booster().get_score(importance_type="gain")
    importance = sorted(({"feature": k, "gain": float(v)} for k, v in gain.items()), key=lambda d: -d["gain"])
    sig = json.dumps(
        {
            "features": F.BASE_FEATURES,
            "n_est": n_est,
            "seed": seed,
            "n_train": int(tr.sum()),
            "cal": s.calibration_method,
        },
        sort_keys=True,
    )
    version = f"xgb-{datetime.now(UTC):%Y%m%d}-{hashlib.sha1(sig.encode()).hexdigest()[:8]}"
    out = {
        "model_version": version,
        "seed": seed,
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": {
            "hybrid_ml_weight": w,
            "cost_investigation": s.cost_investigation,
            "fraud_loss_fraction": s.fraud_loss_fraction,
            "calibration": s.calibration_method,
            "xgb_n_estimators": n_est,
        },
        "split": {
            "train_rows": int(tr.sum()),
            "train_fraud": int(ytr.sum()),
            "val_rows": int(va.sum()),
            "val_fraud": int(yva.sum()),
            "split_date": str(SPLIT_DATE.date()),
        },
        "thresholds": thr,
        "cv_train_period": cv,
        "validation_time_split": val,
        "hybrid_weight_effect_validation": weight_effect_val,
        "holdout_live_health": hold,
        "hybrid_weight_effect_holdout": weight_effect_hold,
        "extended_model": ext,
        "feature_importance": importance,
        "features": F.BASE_FEATURES,
    }
    ad = s.artifacts_dir
    ad.mkdir(parents=True, exist_ok=True)
    final["xgboost"].get_booster().save_model(str(ad / "xgb_model.json"))
    joblib.dump(
        {
            "calibrator": cal,
            "ml_reference_sorted": ref_sorted,
            "thresholds": thr,
            "version": version,
            "features": F.BASE_FEATURES,
            "hybrid_ml_weight": w,
            "logreg": final["logreg"],
            "random_forest": final["random_forest"],
            "isolation_forest": final["isolation_forest"],
        },
        ad / "bundle.joblib",
    )
    ext_art["model"].get_booster().save_model(str(ad / "xgb_extended.json"))
    joblib.dump({k: v for k, v in ext_art.items() if k != "model"}, ad / "bundle_extended.joblib")
    (ad / "metrics.json").write_text(json.dumps(out, indent=1))
    log(f"saved artifacts to {ad} (version {version})")
    return out


def _short(m: dict) -> dict:
    return {k: m[k] for k in ("roc_auc", "pr_auc", "precision", "recall", "recall_at_top5pct", "flagged")}


def _extended(con, ref, live, yl, amt_l, seed, n_est, cal_method, cost_kw):
    """Second model: XGBoost on the 30k extended set (adds ring doctor and duplicate within 14d; severity_ratio was dropped for a label leak).

    Same protocol and hyper-parameters as the base model; nothing is tuned on the holdout.
    Returns (metrics dict, artifacts to save).
    """
    h = F.history_frame(con, extended=True)
    tr, va = (h.event_date < SPLIT_DATE).to_numpy(), (h.event_date >= SPLIT_DATE).to_numpy()
    ring = F.fit_ring_doctors(h[tr])
    X = F.build_features(h, ref, extended=True, ring_doctors=ring)
    y = h["label"].to_numpy(bool)
    amt = h.claim_amount.to_numpy()
    Xtr, ytr = X[tr].reset_index(drop=True), y[tr]
    skf = StratifiedKFold(5, shuffle=True, random_state=seed)
    oof = np.zeros(len(Xtr))
    for a, b in skf.split(Xtr, ytr):
        oof[b] = make_xgb(ytr[a], seed, n_est).fit(Xtr.iloc[a], ytr[a]).predict_proba(Xtr.iloc[b])[:, 1]
    cal = Calibrator(cal_method).fit(oof, ytr)
    thr = E.choose_threshold(ytr, cal.predict(oof), amt[tr], **cost_kw)
    m = make_xgb(ytr, seed, n_est).fit(Xtr, ytr)
    p_va = cal.predict(m.predict_proba(X[va])[:, 1])
    Xl = F.build_features(live, ref, extended=True, ring_doctors=ring)
    p_l = cal.predict(m.predict_proba(Xl)[:, 1])
    metrics = {
        "note": "trained on health_claims_history_extended (30k rows); ring doctors learned from the train period only",
        "ring_doctors": ring,
        "threshold": thr,
        "validation_time_split": E.metrics(y[va], p_va, thr, amt[va], **cost_kw),
        "holdout_live_health": E.metrics(yl, p_l, thr, amt_l, **cost_kw),
    }
    art = {
        "model": m,
        "calibrator": cal,
        "threshold": thr,
        "ring_doctors": ring,
        "features": list(X.columns),
    }
    return metrics, art


if __name__ == "__main__":
    run_training()
