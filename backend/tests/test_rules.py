import pandas as pd
import pytest

from app.ml import features as F
from app.ml import rules as R


@pytest.fixture(scope="module")
def live(con):
    return F.live_frame(con, "silver"), F.Reference(con), R.load_rules(con)


def test_rule_score_equals_gold_fraud_scores(con, live):
    df, ref, rules = live
    mine = pd.Series(R.rule_score(F.rule_inputs(df, ref), rules).to_numpy(), index=df.claim_id)
    gold = (
        con.execute("select claim_id, fraud_score from gold.fraud_scores")
        .df()
        .set_index("claim_id")
        .fraud_score
    )
    assert len(mine) == len(gold) == 9347
    assert (mine.reindex(gold.index) == gold).all()


def test_rule_factors_equal_gold_factor_points(con, live):
    df, ref, rules = live
    pts = R.rule_factor_points(F.rule_inputs(df, ref), rules)
    pts.index = df.claim_id
    long = pts.reset_index().melt(id_vars="claim_id", var_name="factor", value_name="points")
    gold = con.execute("select claim_id, factor, points from gold.fraud_score_factors").df()
    m = gold.merge(long, on=["claim_id", "factor"], suffixes=("_gold", "_mine"))
    assert len(m) == len(gold) == 46735
    assert (m.points_gold == m.points_mine).all()


def test_bands_follow_config(con):
    bands = R.load_bands(con)
    b = R.rule_band(pd.Series([0, 39, 40, 64, 65, 100]), bands)
    assert list(b) == ["Low", "Low", "Medium", "Medium", "High", "High"]


def test_rules_read_from_config_not_hardcoded(con):
    rules = R.load_rules(con)
    ins = pd.DataFrame(
        {
            "amount_to_norm_ratio": [1.0, 1.5, 2.0, 3.0],
            "policy_tenure_days": [999] * 4,
            "is_watchlist_hospital": [False] * 4,
            "claims_in_180d": [1] * 4,
            "submission_lag_days": [1] * 4,
        }
    )
    assert list(R.rule_score(ins, rules)) == [0, 20, 35, 45]
