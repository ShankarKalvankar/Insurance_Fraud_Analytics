import json

import numpy as np
import pytest
import xgboost as xgb

from app.config import get_settings
from app.ml import evaluate as E
from app.ml import explain as X
from app.ml import features as F
from app.ml import train as T


@pytest.fixture(scope="module")
def small(con):
    ref = F.Reference(con)
    h = F.history_frame(con).sample(6000, random_state=1).reset_index(drop=True)
    return F.build_features(h, ref), h.label.to_numpy(bool), h


def test_training_smoke_and_determinism(small):
    X_, y, _ = small
    m1 = T.make_xgb(y, 42, 30).fit(X_, y)
    m2 = T.make_xgb(y, 42, 30).fit(X_, y)
    p1, p2 = m1.predict_proba(X_)[:, 1], m2.predict_proba(X_)[:, 1]
    assert np.allclose(p1, p2) and p1.min() >= 0 and p1.max() <= 1
    from sklearn.metrics import roc_auc_score

    assert roc_auc_score(y, p1) > 0.6  # learns something on its own training data


def test_all_models_fit_and_score(small):
    X_, y, _ = small
    ms = T.fit_all(X_, y, 20, 42, T.make_lr())
    sc = T.raw_scores(ms, X_)
    assert set(sc) == {"logreg", "random_forest", "xgboost_raw", "isolation_forest"}
    assert all(len(v) == len(X_) and np.isfinite(v).all() for v in sc.values())


@pytest.mark.parametrize("method", ["sigmoid", "isotonic"])
def test_calibrator_outputs_probabilities_and_is_monotone(method):
    rng = np.random.default_rng(0)
    raw = rng.random(2000)
    y = rng.random(2000) < raw * 0.3
    p = T.Calibrator(method).fit(raw, y).predict(np.linspace(0, 1, 50))
    assert (p >= 0).all() and (p <= 1).all() and (np.diff(p) >= -1e-9).all()


def test_choose_threshold_uses_cost_tradeoff():
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0], bool)
    s = np.array([0.9, 0.8, 0.7, 0.3, 0.2, 0.1, 0.1, 0.1, 0.05, 0.0])
    amt = np.full(10, 100_000.0)
    cheap = E.choose_threshold(
        y, s, amt, cost_inv=1, loss_frac=0.5
    )  # investigating is cheap -> flag generously
    dear = E.choose_threshold(
        y, s, amt, cost_inv=1e6, loss_frac=0.5
    )  # investigating is dear -> flag (almost) nothing
    assert cheap <= dear


def test_metrics_shape_and_values():
    y = np.array([1, 0, 0, 1, 0, 0, 0, 0, 0, 0], bool)
    s = np.array([0.9, 0.8, 0.1, 0.7, 0.2, 0.1, 0.1, 0.1, 0.05, 0])
    m = E.metrics(y, s, 0.5)
    assert (
        m["confusion"] == {"tp": 2, "fp": 1, "fn": 0, "tn": 7}
        and m["precision"] == 2 / 3
        and m["recall"] == 1.0
    )
    assert m["recall_at_top5pct"] == 0.5 and 0 <= m["roc_auc"] <= 1 and m["flagged"] == 3


def test_explanations_sum_to_model_margin_and_have_text(small):
    X_, y, _ = small
    model = T.make_xgb(y, 42, 30).fit(X_, y)
    b = model.get_booster()
    rows = X_.head(20)
    c = X.contributions(b, rows)
    margin = b.predict(xgb.DMatrix(rows, feature_names=list(rows.columns)), output_margin=True)
    assert np.allclose(c.sum(axis=1), margin, atol=1e-4)  # contributions + bias == raw score
    reasons = X.top_reasons(c, rows, k=3)
    assert len(reasons) == 20 and all(len(r) == 3 for r in reasons)
    assert all(abs(r[0]["contribution"]) >= abs(r[1]["contribution"]) for r in reasons)
    assert "x the procedure norm: " in X.reason_text("amount_to_norm_ratio", 2.66, 1.71) and X.reason_text(
        "amount_to_norm_ratio", 2.66, 1.71
    ).endswith("+1.71")


def test_hybrid_score_blend_and_percentile():
    ref = np.sort(np.array([0.01, 0.02, 0.05, 0.1]))
    assert list(T.ml_percentile(np.array([0.0, 0.05, 1.0]), ref)) == [0.0, 75.0, 100.0]
    assert T.hybrid_score(np.array([100.0]), np.array([0]), 0.7)[0] == 70.0
    assert T.hybrid_score(np.array([100.0]), np.array([100]), 0.0)[0] == 100.0


artifacts = get_settings().artifacts_dir
needs_artifacts = pytest.mark.skipif(
    not (artifacts / "metrics.json").exists(), reason="run `make train` first"
)


@needs_artifacts
def test_metrics_json_has_all_models_and_sections():
    m = json.loads((artifacts / "metrics.json").read_text())
    for sec in ("validation_time_split", "holdout_live_health"):
        assert {"rules", "logreg", "random_forest", "xgboost", "hybrid", "isolation_forest"} <= set(m[sec])
    assert {"rules", "logreg", "random_forest", "xgboost"} <= set(m["cv_train_period"])
    assert (
        m["split"]["split_date"] == "2025-01-01"
        and m["split"]["train_rows"] + m["split"]["val_rows"] == 33000
    )


@needs_artifacts
def test_scorer_on_live_arrivals(con):
    from app.ml.scoring import Scorer

    r = Scorer(con).score(F.live_frame(con, "live")).set_index("claim_id")
    assert len(r) == 24 and r.ml_prob.between(0, 1).all()
    x = r.loc["DEMO-CLM-011549"]
    assert x.rule_score == 60  # 2.66x norm (+35) and watchlist hospital H05 (+25)
    top = [t["feature"] for t in json.loads(x.shap_reasons)]
    assert "is_watchlist_hospital" in top or "amount_to_norm_ratio" in top


def test_main_model_is_extended_and_cutoffs_come_from_validation():
    m = json.loads((artifacts / "metrics.json").read_text())
    assert m["main_model"] == "xgboost_extended" and m["baseline_model"] == "xgboost"
    for sec in ("validation_time_split", "holdout_live_health"):
        assert {"xgboost", "hybrid", "xgboost_extended", "hybrid_extended"} <= set(m[sec])
    t = m["thresholds"]
    assert t["medium_hybrid"] < t["hybrid"]
    # the thresholds are the ones the validation metrics were computed at (chosen there, never on the holdout)
    assert m["validation_time_split"]["hybrid_extended"]["threshold"] == t["hybrid"]
    assert m["holdout_live_health"]["hybrid_extended"]["threshold"] == t["hybrid"]
    assert "severity_ratio" not in m["features"] and "is_ring_doctor" in m["features"]
    assert "validation period" in m["threshold_policy"]


def test_scorer_uses_extended_features_for_live_claims(con):
    from app.ml import features as F
    from app.ml.scoring import Scorer

    r = Scorer(con).score(F.live_frame(con, "live")).set_index("claim_id")
    assert len(r) == 24 and r.ml_prob.between(0, 1).all()
    reasons = {x["feature"] for rs in r.shap_reasons for x in json.loads(rs)}
    assert reasons  # explanations come from the main model's features


def test_ml_weight_is_chosen_on_validation_and_grid_is_complete():
    m = json.loads((artifacts / "metrics.json").read_text())
    e = m["extended_model"]
    grid = e["weight_grid"]
    assert sorted(float(k) for k in grid) == [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
    best = max(
        grid,
        key=lambda k: (
            round(grid[k]["validation"]["pr_auc"], 6),
            round(grid[k]["validation"]["recall_at_top5pct"], 6),
        ),
    )
    assert float(best) == e["hybrid_ml_weight"] == m["settings"]["hybrid_ml_weight"]
    import joblib

    assert joblib.load(artifacts / "bundle.joblib")["hybrid_ml_weight"] == e["hybrid_ml_weight"]


def test_medium_band_is_wide_enough_and_defined_by_a_validation_recall_target():
    m = json.loads((artifacts / "metrics.json").read_text())
    t = m["thresholds"]
    assert t["hybrid"] - t["medium_hybrid"] >= 3  # not a one-point sliver
    assert (
        m["settings"]["medium_target_recall"] == 0.6 and "validation" in m["extended_model"]["medium_policy"]
    )


def test_recall_target_threshold():
    y = np.array([1, 0, 1, 0, 1, 0, 0, 0], bool)
    s = np.array([9, 8, 7, 6, 5, 4, 3, 2], float)
    assert (
        E.recall_target_threshold(y, s, 0.6) == 7.0
    )  # 2 of 3 frauds (67%) is the first level that reaches 60%
    assert E.recall_target_threshold(y, s, 1.0) == 5.0


def test_yes_no_drivers_at_zero_are_worded_as_the_negative():
    from app.ml.explain import driver_label

    assert driver_label("is_ring_doctor", 0.0) == "Treating doctor is not in the high-risk doctor group"
    assert driver_label("is_ring_doctor", 1.0) == "Treating doctor is in the high-risk doctor group"
    assert driver_label("duplicate_within_14d", 0.0).startswith("No other claim")
    assert driver_label("is_watchlist_hospital", 0.0) == "Hospital is not on the fraud watchlist"
    assert driver_label("amount_to_norm_ratio", 0.6) == "Amount is 0.60x the procedure norm"
    assert driver_label("amount_to_norm_ratio", None) == "Amount to norm ratio"
