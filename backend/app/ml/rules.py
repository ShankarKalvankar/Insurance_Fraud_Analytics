"""Rule score recomputed from config.fraud_scoring_rules (not hardcoded), matching gold.fraud_scores."""

import numpy as np
import pandas as pd

FACTORS = ["AMOUNT_VS_NORM", "EARLY_TENURE", "WATCHLIST_HOSPITAL", "CLAIM_FREQUENCY", "LATE_SUBMISSION"]


def load_rules(con) -> pd.DataFrame:
    r = con.execute("select * from config.fraud_scoring_rules where is_active").df()
    return r.set_index("rule_id")


def load_bands(con) -> pd.DataFrame:
    return con.execute("select * from config.fraud_score_bands order by min_score").df()


def rule_factor_points(df: pd.DataFrame, rules: pd.DataFrame) -> pd.DataFrame:
    """Points per factor. Needs: amount_to_norm_ratio, policy_tenure_days, is_watchlist_hospital,
    claims_in_180d (INCLUDING this claim), submission_lag_days."""
    p = pd.DataFrame(index=df.index)
    amt = np.zeros(len(df))
    for rid in ("FR-AMT-1", "FR-AMT-2", "FR-AMT-3"):  # the highest threshold met wins
        if rid in rules.index:
            amt = np.where(
                df.amount_to_norm_ratio >= rules.loc[rid, "threshold"], rules.loc[rid, "points"], amt
            )
    p["AMOUNT_VS_NORM"] = amt
    p["EARLY_TENURE"] = np.where(
        df.policy_tenure_days < rules.loc["FR-TEN", "threshold"], rules.loc["FR-TEN", "points"], 0
    )
    p["WATCHLIST_HOSPITAL"] = np.where(
        df.is_watchlist_hospital.astype(bool), rules.loc["FR-HOSP", "points"], 0
    )
    p["CLAIM_FREQUENCY"] = np.where(
        df.claims_in_180d >= rules.loc["FR-FREQ", "threshold"], rules.loc["FR-FREQ", "points"], 0
    )
    p["LATE_SUBMISSION"] = np.where(
        df.submission_lag_days > rules.loc["FR-LATE", "threshold"], rules.loc["FR-LATE", "points"], 0
    )
    return p.astype(int)


def rule_score(df: pd.DataFrame, rules: pd.DataFrame) -> pd.Series:
    return rule_factor_points(df, rules).sum(axis=1).clip(upper=100).rename("rule_score")


def rule_band(score: pd.Series, bands: pd.DataFrame) -> pd.Series:
    out = pd.Series("Low", index=score.index)
    for _, b in bands.iterrows():
        out[(score >= b.min_score) & (score <= b.max_score)] = b.band
    return out
