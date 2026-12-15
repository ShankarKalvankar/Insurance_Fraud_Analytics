"""Train and compare: rules, logistic regression, random forest, XGBoost (+calibration), Isolation Forest, hybrid.

Protocol (all on silver.health_claims_history unless noted):
  * time split: train = claim_month < 2025-01-01, validate = the rest
  * 5-fold stratified CV on the TRAIN period only (the validation period stays untouched)
  * the CV out-of-fold scores (train period) fit the calibrator and define the ML percentile scale
  * XGBoost n_estimators is chosen once by early stopping on the last 6 train months
  * thresholds and band cut-offs are chosen on the VALIDATION period scores only (never on the holdout)
  * holdout: the 9,347 health claims in silver.claims (all after the history period), labels from the answer key,
    used only to report
  * MAIN model = XGBoost on the extended features (30k extended history); the base model and the others are baselines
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
HYBRID_WEIGHTS = [0.0, 0.25, 0.5, 0.7, 0.85, 1.0]  # baseline weight study (kept as it was)
MEDIUM_TARGET_RECALL = 0.60  # Medium cut-off: High + Medium together catch >= 60% of validation frauds
MAIN_WEIGHT_GRID = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]  # main model: weight chosen on VALIDATION only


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


def run_training(con=None, seed=None, quiet=False, save=True) -> dict:
    s = get_settings()
    seed = s.random_seed if seed is None else seed
    log = (lambda *a: None) if quiet else print
    import duckdb

    con = con or duckdb.connect(str(s.duckdb_path), read_only=True)
    ref = F.Reference(con)
    rules = R.load_rules(con)
    cost_kw = {"cost_inv": s.cost_investigation, "loss_frac": s.fraud_loss_fraction}
    w = s.hybrid_ml_weight

    # ------------------------------------------------------------ base history (baselines)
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
    log(f"base xgboost n_estimators (early stopping on 2024-07..2024-12): {n_est}")
    lr_factory = make_lr()

    # 5-fold CV on the train period (OOF scores)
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
        log(f"  base CV fold {i + 1}/5 done")
    cv = _cv_summary(folds, ["rules", "logreg", "random_forest", "xgboost_raw", "isolation_forest"])

    # calibration + ML percentile scale from OOF; final fit on the train period
    cal = Calibrator(s.calibration_method).fit(oof["xgboost_raw"], ytr)
    ref_sorted = np.sort(cal.predict(oof["xgboost_raw"]))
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
    # thresholds: cost-based, chosen on the VALIDATION scores only
    thr = {k: E.choose_threshold(yva, v, amt[va], **cost_kw) for k, v in scores_va.items()}
    val = {k: E.metrics(yva, v, thr[k], amt[va], curves=True, **cost_kw) for k, v in scores_va.items()}
    weight_effect_val = {
        str(wt): _short(E.metrics(yva, hybrid_score(pct_va, rule[va], wt), thr["hybrid"], amt[va], **cost_kw))
        for wt in HYBRID_WEIGHTS
    }

    # holdout (answer-key labels, report only)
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
    medium_base = min(E.f_beta_threshold(yva, scores_va["hybrid"], 2.0), thr["hybrid"] - 1.0)

    # ------------------------------------------------------------ MAIN model: XGBoost on the extended features
    ext = _extended(con, ref, rules, live, yl, amt_l, rule_l, seed, s, cost_kw)
    for sec, key in ((val, "validation"), (hold, "holdout")):
        sec["xgboost_extended"] = ext[key]["xgboost_extended"]
        sec["hybrid_extended"] = ext[key]["hybrid_extended"]
    cv["xgboost_extended"] = ext["cv"]
    thr_main = {
        "xgboost": ext["thr"]["xgboost"],
        "hybrid": ext["thr"]["hybrid"],
        "medium_hybrid": ext["medium_hybrid"],
        "rules": thr["rules"],
    }
    log("main (extended) thresholds from validation:", {k: round(float(v), 3) for k, v in thr_main.items()})
    log("base thresholds from validation:", {k: round(float(v), 3) for k, v in thr.items()})

    # ------------------------------------------------------------ importance + artifacts
    gain = ext["model"].get_booster().get_score(importance_type="gain")
    importance = sorted(({"feature": k, "gain": float(v)} for k, v in gain.items()), key=lambda d: -d["gain"])
    base_gain = final["xgboost"].get_booster().get_score(importance_type="gain")
    importance_base = sorted(
        ({"feature": k, "gain": float(v)} for k, v in base_gain.items()), key=lambda d: -d["gain"]
    )
    sig = json.dumps(
        {
            "features": ext["features"],
            "n_est": ext["n_est"],
            "seed": seed,
            "n_train": ext["n_train"],
            "cal": s.calibration_method,
        },
        sort_keys=True,
    )
    version = f"xgbx-{datetime.now(UTC):%Y%m%d}-{hashlib.sha1(sig.encode()).hexdigest()[:8]}"
    base_version = f"xgb-base-{datetime.now(UTC):%Y%m%d}"
    out = {
        "model_version": version,
        "main_model": "xgboost_extended",
        "baseline_model": "xgboost",
        "base_model_version": base_version,
        "seed": seed,
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "settings": {
            "hybrid_ml_weight": ext["weight"],
            "hybrid_ml_weight_base": w,
            "medium_target_recall": MEDIUM_TARGET_RECALL,
            "cost_investigation": s.cost_investigation,
            "fraud_loss_fraction": s.fraud_loss_fraction,
            "calibration": s.calibration_method,
            "xgb_n_estimators_base": n_est,
            "xgb_n_estimators_extended": ext["n_est"],
        },
        "split": {
            "train_rows": int(tr.sum()),
            "train_fraud": int(ytr.sum()),
            "val_rows": int(va.sum()),
            "val_fraud": int(yva.sum()),
            "split_date": str(SPLIT_DATE.date()),
            "extended_train_rows": ext["n_train"],
            "extended_val_rows": ext["n_val"],
        },
        "threshold_policy": "all thresholds and band cut-offs are chosen on the validation period scores only; "
        "metrics at those thresholds on validation are therefore optimistic, the holdout is the honest read",
        "thresholds": thr_main,
        "thresholds_base": {**thr, "medium_hybrid": medium_base},
        "cv_train_period": cv,
        "validation_time_split": val,
        "hybrid_weight_effect_validation": weight_effect_val,
        "holdout_live_health": hold,
        "hybrid_weight_effect_holdout": weight_effect_hold,
        "extended_model": {
            "note": "trained on health_claims_history_extended (30k rows); ring doctors learned from the train period only; "
            "severity_ratio removed (label leak)",
            "ring_doctors": ext["ring"],
            "hybrid_ml_weight": ext["weight"],
            "weight_grid": ext["weight_grid"],
            "weight_policy": "ML weight picked on validation PR-AUC (tie: top-5% recall) from a 0.5-1.0 grid; "
            "holdout columns are for reading only",
            "medium_policy": f"Medium = highest validation cut-off where High+Medium catch >= {MEDIUM_TARGET_RECALL:.0%} of frauds",
        },
        "feature_importance": importance,
        "feature_importance_base": importance_base,
        "features": ext["features"],
        "features_base": F.BASE_FEATURES,
    }
    if save:
        ad = s.artifacts_dir
        ad.mkdir(parents=True, exist_ok=True)
        for old in ("xgb_extended.json", "bundle_extended.joblib"):
            (ad / old).unlink(missing_ok=True)
        ext["model"].get_booster().save_model(str(ad / "xgb_model.json"))  # MAIN
        joblib.dump(
            {
                "calibrator": ext["cal"],
                "ml_reference_sorted": ext["ref_sorted"],
                "thresholds": thr_main,
                "version": version,
                "features": ext["features"],
                "ring_doctors": ext["ring"],
                "hybrid_ml_weight": ext["weight"],
            },
            ad / "bundle.joblib",
        )
        final["xgboost"].get_booster().save_model(str(ad / "xgb_base.json"))  # baselines
        joblib.dump(
            {
                "calibrator": cal,
                "ml_reference_sorted": ref_sorted,
                "thresholds": {**thr, "medium_hybrid": medium_base},
                "version": base_version,
                "features": F.BASE_FEATURES,
                "hybrid_ml_weight": w,
                "logreg": final["logreg"],
                "random_forest": final["random_forest"],
                "isolation_forest": final["isolation_forest"],
            },
            ad / "bundle_base.joblib",
        )
        (ad / "metrics.json").write_text(json.dumps(out, indent=1))
        log(f"saved artifacts to {ad} (main {version}, baseline {base_version})")
    return out


def _cv_summary(folds, names) -> dict:
    cv = {}
    for k in names:
        r_, p_ = [f[f"{k}_roc"] for f in folds], [f[f"{k}_pr"] for f in folds]
        cv["xgboost" if k == "xgboost_raw" else k] = {
            "roc_auc_mean": float(np.mean(r_)),
            "roc_auc_std": float(np.std(r_)),
            "pr_auc_mean": float(np.mean(p_)),
            "pr_auc_std": float(np.std(p_)),
        }
    return cv


def _short(m: dict) -> dict:
    return {k: m[k] for k in ("roc_auc", "pr_auc", "precision", "recall", "recall_at_top5pct", "flagged")}


def _extended(con, ref, rules, live, yl, amt_l, rule_l, seed, s, cost_kw) -> dict:
    """The main model: XGBoost on the 30k extended set (base features + ring doctor + duplicate within 14d).

    Same protocol as the base model: ring doctors from the train period only, n_estimators by early stopping on the
    last train months, calibration and percentile scale from train-period OOF, thresholds from the validation period.
    Nothing is tuned on the holdout.
    """
    h = F.history_frame(con, extended=True)
    tr, va = (h.event_date < SPLIT_DATE).to_numpy(), (h.event_date >= SPLIT_DATE).to_numpy()
    ring = F.fit_ring_doctors(h[tr])
    X = F.build_features(h, ref, extended=True, ring_doctors=ring)
    y = h["label"].to_numpy(bool)
    amt = h.claim_amount.to_numpy()
    rule = R.rule_score(F.rule_inputs(h, ref), rules).to_numpy()
    n_est = pick_n_estimators(X, y, h.event_date, seed)
    Xtr, ytr = X[tr].reset_index(drop=True), y[tr]

    skf = StratifiedKFold(5, shuffle=True, random_state=seed)
    oof, folds = np.zeros(len(Xtr)), []
    for a, b in skf.split(Xtr, ytr):
        oof[b] = make_xgb(ytr[a], seed, n_est).fit(Xtr.iloc[a], ytr[a]).predict_proba(Xtr.iloc[b])[:, 1]
        folds.append(
            {"x_roc": roc_auc_score(ytr[b], oof[b]), "x_pr": average_precision_score(ytr[b], oof[b])}
        )
    cv = {
        "roc_auc_mean": float(np.mean([f["x_roc"] for f in folds])),
        "roc_auc_std": float(np.std([f["x_roc"] for f in folds])),
        "pr_auc_mean": float(np.mean([f["x_pr"] for f in folds])),
        "pr_auc_std": float(np.std([f["x_pr"] for f in folds])),
    }
    cal = Calibrator(s.calibration_method).fit(oof, ytr)
    ref_sorted = np.sort(cal.predict(oof))
    model = make_xgb(ytr, seed, n_est).fit(Xtr, ytr)

    p_va = cal.predict(model.predict_proba(X[va])[:, 1])
    pct_va = ml_percentile(p_va, ref_sorted)
    Xl = F.build_features(live, ref, extended=True, ring_doctors=ring)
    p_l = cal.predict(model.predict_proba(Xl)[:, 1])
    pct_l = ml_percentile(p_l, ref_sorted)

    # ML-vs-rules weight: grid on VALIDATION data only. Best = highest validation PR-AUC (ties: top-5% recall).
    # The holdout columns are reported for the user to read; they play no part in the choice.
    grid = {}
    for wt in MAIN_WEIGHT_GRID:
        mv = E.metrics(y[va], hybrid_score(pct_va, rule[va], wt), 0.0)
        mh = E.metrics(yl, hybrid_score(pct_l, rule_l, wt), 0.0)
        grid[str(wt)] = {
            "validation": {k: mv[k] for k in ("roc_auc", "pr_auc", "recall_at_top5pct")},
            "holdout": {k: mh[k] for k in ("roc_auc", "pr_auc", "recall_at_top5pct")},
        }
    w = max(
        MAIN_WEIGHT_GRID,
        key=lambda wt: (
            round(grid[str(wt)]["validation"]["pr_auc"], 6),
            round(grid[str(wt)]["validation"]["recall_at_top5pct"], 6),
        ),
    )
    hyb_va = hybrid_score(pct_va, rule[va], w)
    hyb_l = hybrid_score(pct_l, rule_l, w)

    thr = {
        "xgboost": E.choose_threshold(y[va], p_va, amt[va], **cost_kw),
        "hybrid": E.choose_threshold(y[va], hyb_va, amt[va], **cost_kw),
    }
    # Medium band: the F2-optimal cut-off sits ABOVE the cost-optimal High cut-off here, so the old rule
    # min(F2, High - 1) collapsed Medium to a one-point sliver. A recall target gives a band with a stated meaning.
    medium = min(E.recall_target_threshold(y[va], hyb_va, MEDIUM_TARGET_RECALL), thr["hybrid"] - 1.0)
    m = lambda yy, sc, key, a: E.metrics(yy, sc, thr[key], a, curves=True, **cost_kw)
    return {
        "model": model,
        "cal": cal,
        "ref_sorted": ref_sorted,
        "ring": ring,
        "features": list(X.columns),
        "n_est": n_est,
        "n_train": int(tr.sum()),
        "n_val": int(va.sum()),
        "cv": cv,
        "weight": w,
        "weight_grid": grid,
        "thr": thr,
        "medium_hybrid": medium,
        "validation": {
            "xgboost_extended": m(y[va], p_va, "xgboost", amt[va]),
            "hybrid_extended": m(y[va], hyb_va, "hybrid", amt[va]),
        },
        "holdout": {
            "xgboost_extended": m(yl, p_l, "xgboost", amt_l),
            "hybrid_extended": m(yl, hyb_l, "hybrid", amt_l),
        },
    }


if __name__ == "__main__":
    run_training()
