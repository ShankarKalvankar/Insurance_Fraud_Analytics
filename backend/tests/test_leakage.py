"""The answer key is for evaluation only. These tests fail if it leaks into features or training."""

from pathlib import Path

from app.ml import features as F

ML = Path(__file__).resolve().parents[1] / "app" / "ml"


def answer_key_columns(con):
    cols = set()
    for t in ("claim_fraud_labels", "ocr_ground_truth", "scenario_tags"):
        cols |= {r[0] for r in con.execute(f"describe eval.{t}").fetchall()}
    return cols - {"claim_id"}  # claim_id is only a join key


def test_no_feature_name_appears_in_answer_key(con):
    ak = answer_key_columns(con)
    assert {"is_fraud", "fraud_type", "hard_negative_type", "document_tamper"} <= ak
    assert not (set(F.BASE_FEATURES + F.EXT_FEATURES) & ak)
    assert not (set(F.CANON_COLS) & ak)


def test_only_evaluate_module_reads_the_answer_key():
    for p in ML.glob("*.py"):
        src = p.read_text()
        if p.name == "evaluate.py":
            assert "eval.claim_fraud_labels" in src
        else:
            assert (
                "answer_key" not in src
                and "eval.claim" not in src
                and "eval.ocr" not in src
                and "eval.scenario" not in src
            ), p.name


def test_extended_history_excludes_fraud_type_and_label_is_not_a_feature(con):
    h = F.history_frame(con, extended=True)
    assert "fraud_type" not in h.columns
    assert "label" not in F.BASE_FEATURES + F.EXT_FEATURES and "confirmed_fraud" not in F.BASE_FEATURES


def test_features_do_not_see_the_label(con):
    ref = F.Reference(con)
    h = F.history_frame(con).head(300)
    a = F.build_features(h, ref)
    b = F.build_features(h.assign(label=~h.label), ref)  # flip every label -> features must not change
    assert a.equals(b)


def test_duplicate_feature_only_looks_backwards_in_time(con):
    """Deleting every later claim must not change a claim's duplicate flag (no peeking at the future)."""
    h = F.history_frame(con, extended=True).sort_values("admission_date").reset_index(drop=True)
    full = F.duplicate_within_14d(h)
    cutoff = h.admission_date.quantile(0.6)
    part = h[h.admission_date <= cutoff]
    assert (F.duplicate_within_14d(part).to_numpy() == full[part.index].to_numpy()).all()
    assert full.sum() > 50  # the check is not vacuous


def test_ring_doctors_come_from_the_train_period_only(con):
    import joblib

    from app.config import get_settings
    from app.ml.train import SPLIT_DATE

    h = F.history_frame(con, extended=True)
    train = h[h.event_date < SPLIT_DATE]
    saved = joblib.load(get_settings().artifacts_dir / "bundle.joblib")["ring_doctors"]
    assert saved == F.fit_ring_doctors(train)
    assert train.event_date.max() < SPLIT_DATE


def test_model_learns_nothing_from_shuffled_labels(con):
    """If a feature leaked the label through some side channel, shuffling the labels would not destroy the validation score."""
    import numpy as np
    from sklearn.metrics import roc_auc_score

    from app.ml.train import SPLIT_DATE, make_xgb

    ref = F.Reference(con)
    h = F.history_frame(con, extended=True)
    tr, va = (h.event_date < SPLIT_DATE).to_numpy(), (h.event_date >= SPLIT_DATE).to_numpy()
    ring = F.fit_ring_doctors(h[tr])
    X = F.build_features(h, ref, extended=True, ring_doctors=ring)
    y = h.label.to_numpy(bool)
    real = make_xgb(y[tr], 7, 60).fit(X[tr], y[tr])
    auc_real = roc_auc_score(y[va], real.predict_proba(X[va])[:, 1])
    rng = np.random.default_rng(7)
    shuffled = rng.permutation(y[tr])
    fake = make_xgb(shuffled, 7, 60).fit(X[tr], shuffled)
    auc_fake = roc_auc_score(y[va], fake.predict_proba(X[va])[:, 1])
    assert auc_real > 0.7 and abs(auc_fake - 0.5) < 0.07, (auc_real, auc_fake)
