import numpy as np
import pandas as pd
import pytest

from app.ml import features as F


@pytest.fixture(scope="module")
def ref(con):
    return F.Reference(con)


def test_history_and_live_give_identical_feature_columns(con, ref):
    h = F.build_features(F.history_frame(con), ref)
    l = F.build_features(F.live_frame(con, "silver"), ref)
    assert list(h.columns) == list(l.columns) == F.BASE_FEATURES
    assert (h.dtypes == l.dtypes).all()


def test_same_row_same_features_through_history_or_live_path(con, ref):
    live = F.live_frame(con, "silver").head(50)
    as_history = live[
        [
            "claim_id",
            "event_date",
            "hospital_id",
            "procedure_code",
            "age_years",
            "length_of_stay_days",
            "sum_insured",
            "policy_tenure_days",
            "prior_claims_180d",
            "submission_lag_days",
            "claim_amount",
        ]
    ].copy()
    as_history["hospital_tier"] = as_history.hospital_id.map(
        ref.hospitals.hospital_tier
    )  # history rows carry the tier
    pd.testing.assert_frame_equal(F.build_features(live, ref), F.build_features(as_history, ref))


def test_feature_values(ref):
    d = pd.DataFrame(
        {
            "claim_id": ["x"],
            "hospital_id": ["H05"],
            "procedure_code": ["PROC-CARD-PTCA1"],
            "age_years": [60],
            "length_of_stay_days": [4],
            "sum_insured": [1_000_000.0],
            "policy_tenure_days": [30],
            "prior_claims_180d": [2],
            "submission_lag_days": [70],
            "claim_amount": [640_000.0],
        }
    )
    f = F.build_features(d, ref).iloc[0]
    assert f.amount_to_norm_ratio == 2.0 and f.is_watchlist_hospital == 1 and f.hospital_code == 5
    assert f.early_tenure == 1 and f.late_submission == 1 and f.frequent_claimant == 1
    assert f.claim_to_sum_insured == 0.64 and f.los_vs_norm == 1.0


def test_live_arrival_amount_parsing_and_example_claim(con, ref):
    lv = F.live_frame(con, "live").set_index("claim_id")
    assert len(lv) == 24
    c = lv.loc["DEMO-CLM-011549"]  # raw text was "Rs. 8,50,200/-"
    assert c.claim_amount == 850200.0 and c.hospital_id == "H05"
    assert round(c.claim_amount / ref.norms.norm_amount[c.procedure_code], 2) == 2.66


def test_silver_frame_has_one_row_per_health_claim(con):
    s = F.live_frame(con, "silver")
    assert len(s) == 9347 and s.claim_id.is_unique
    assert (
        s[["claim_amount", "length_of_stay_days", "policy_tenure_days", "prior_claims_180d"]]
        .notna()
        .all()
        .all()
    )


def test_duplicate_within_14d():
    d = pd.DataFrame(
        {
            "policy_key": ["a", "a", "a", "b"],
            "procedure_code": ["P", "P", "P", "P"],
            "admission_date": pd.to_datetime(["2025-01-01", "2025-01-10", "2025-03-01", "2025-01-05"]),
        }
    )
    assert list(F.duplicate_within_14d(d)) == [
        0,
        1,
        0,
        0,
    ]  # only the second claim has an earlier twin within 14 days


def test_doctor_id_from_name():
    assert F.doctor_id_from_name("Dr. Demo Physician 05-06") == "DR-H05-06"
    assert F.doctor_id_from_name(None) is None


def test_ring_doctors_fit_on_train_only_and_extended_features(con, ref):
    h = F.history_frame(con, extended=True)
    train = h[h.event_date < "2025-01-01"]
    ring = F.fit_ring_doctors(train)
    assert ring and all(r.startswith("DR-H0") for r in ring)
    X = F.build_features(h.head(500), ref, extended=True, ring_doctors=ring)
    assert list(X.columns) == F.BASE_FEATURES + F.EXT_FEATURES
    assert not np.isinf(X.to_numpy()).any()


# ---------------------------------------------------------------- main (extended) model: live claims
def test_extended_features_for_live_claims_same_as_history(con):
    """The 24 live claims get the same extended feature columns as history, with no gaps."""
    ref = F.Reference(con)
    ring = F.fit_ring_doctors(F.history_frame(con, extended=True).query("event_date < '2025-01-01'"))
    hist = F.build_features(
        F.history_frame(con, extended=True).head(200), ref, extended=True, ring_doctors=ring
    )
    live = F.build_features(F.live_frame(con, "live"), ref, extended=True, ring_doctors=ring)
    assert list(live.columns) == list(hist.columns) == F.BASE_FEATURES + F.EXT_FEATURES
    assert len(live) == 24 and not live.isna().any().any()
    assert F.live_frame(con, "live").doctor_id.notna().all()  # every live doctor maps to a history-style id


def test_duplicate_flag_for_live_sees_warehouse_claims():
    """History computes duplicate_within_14d over the whole table; a live claim must see earlier warehouse claims too."""
    d = pd.DataFrame(
        {
            "policy_key": ["P1", "P1"],
            "procedure_code": ["X", "X"],
            "admission_date": pd.to_datetime(["2026-05-01", "2026-05-10"]),
        }
    )
    assert list(F.duplicate_within_14d(d)) == [0, 1]
    assert list(F.duplicate_within_14d(d.iloc[[1]].reset_index(drop=True))) == [0]  # alone it would miss it


def test_live_frame_computes_duplicates_over_warehouse_and_live(con):
    lf, sf = F.live_frame(con, "live"), F.live_frame(con, "silver")
    assert "dup14" in lf and "dup14" in sf and set(lf.dup14) <= {0, 1}
    ref = F.Reference(con)
    X = F.build_features(sf.head(100), ref, extended=True, ring_doctors=[])
    assert (X.duplicate_within_14d.to_numpy() == sf.head(100).dup14.to_numpy()).all()


def test_live_arrivals_cache_matches_a_fresh_build_and_is_reused(con):
    a = F.live_arrivals(con)
    assert F.live_arrivals(con) is a  # reused (the claim detail page asks three times per request)
    fresh = F.live_frame(con, "live")
    assert a.reset_index(drop=True).equals(fresh.reset_index(drop=True)) and len(a) == 24
