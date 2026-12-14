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
