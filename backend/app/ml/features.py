"""One feature builder for history rows and live claims, so training and scoring match.

Canonical frame (what both loaders produce) -> build_features() -> model matrix.
Never reads eval.* (answer key).
"""

import os
import re

import numpy as np
import pandas as pd

BASE_FEATURES = [
    "hospital_tier",
    "age_years",
    "length_of_stay_days",
    "sum_insured",
    "policy_tenure_days",
    "prior_claims_180d",
    "submission_lag_days",
    "log_claim_amount",
    "amount_to_norm_ratio",
    "is_watchlist_hospital",
    "hospital_code",
    "procedure_code_enc",
    "claim_to_sum_insured",
    "los_vs_norm",
    "early_tenure",
    "late_submission",
    "frequent_claimant",
]
# severity_ratio was removed: the severity model was fit on non-fraud history that includes validation months (label leak)
EXT_FEATURES = ["is_ring_doctor", "duplicate_within_14d"]
CANON_COLS = [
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
HUMAN = {  # feature -> sentence template used by explain.py ({v} = raw value)
    "amount_to_norm_ratio": "Amount is {v:.2f}x the procedure norm",
    "log_claim_amount": "Claim amount level",
    "policy_tenure_days": "Policy age at admission is {v:.0f} days",
    "early_tenure": "Policy younger than 90 days at admission",
    "prior_claims_180d": "{v:.0f} earlier claim(s) on this policy in 180 days",
    "frequent_claimant": "Repeat claimant (2+ earlier claims in 180 days)",
    "submission_lag_days": "Submitted {v:.0f} days after discharge",
    "late_submission": "Submitted more than 60 days after discharge",
    "is_watchlist_hospital": "Hospital is on the fraud watchlist",
    "hospital_code": "Hospital identity",
    "hospital_tier": "Hospital tier {v:.0f}",
    "length_of_stay_days": "Length of stay {v:.0f} days",
    "los_vs_norm": "Length of stay is {v:.2f}x the procedure norm",
    "claim_to_sum_insured": "Claim is {v:.1%} of the sum insured",
    "sum_insured": "Sum insured {v:,.0f}",
    "age_years": "Patient age {v:.0f}",
    "procedure_code_enc": "Procedure type",
    "is_ring_doctor": "Treating doctor is in the high-risk doctor group",
    "duplicate_within_14d": "Same policy and procedure claimed within 14 days",
}

HUMAN_WHEN_NO = (
    {  # yes/no features: what the sentence must say when the value is 0 (the HUMAN text describes 1)
        "early_tenure": "Policy older than 90 days at admission",
        "frequent_claimant": "Not a repeat claimant (fewer than 2 earlier claims in 180 days)",
        "late_submission": "Submitted within 60 days of discharge",
        "is_watchlist_hospital": "Hospital is not on the fraud watchlist",
        "is_ring_doctor": "Treating doctor is not in the high-risk doctor group",
        "duplicate_within_14d": "No other claim on the same policy and procedure within 14 days",
    }
)


class Reference:
    """Reference data from ref.* and config.severity_model (loaded once)."""

    def __init__(self, con):
        self.hospitals = con.execute("select * from ref.hospitals").df().set_index("hospital_id")
        self.norms = (
            con.execute("select * from ref.procedure_norms order by procedure_code")
            .df()
            .set_index("procedure_code")
        )
        self.procedures = list(self.norms.index)
        sev = con.execute("select * from config.severity_model").df()
        self.sev = {
            (r.term_type, "" if pd.isna(r.term_value) else str(r.term_value)): r.coefficient
            for r in sev.itertuples()
        }


# ------------------------------------------------------------------ loaders (-> canonical frame)
def history_frame(con, extended: bool = False) -> pd.DataFrame:
    t = "silver.health_claims_history_extended" if extended else "silver.health_claims_history"
    extra = ", doctor_id, policy_number as policy_key, admission_date, region" if extended else ", region"
    df = con.execute(f"""
        select history_id as claim_id, claim_month as event_date, hospital_id, hospital_tier, procedure_code, age_years,
               length_of_stay_days, sum_insured, policy_tenure_days, prior_claims_180d, submission_lag_days,
               claim_amount, confirmed_fraud as label {extra}
        from {t}""").df()  # fraud_type is deliberately NOT selected
    df["event_date"] = pd.to_datetime(df["event_date"])
    return df


_LIVE_SQL = r"""
with src as (
  select claim_id, policy_number, hospital_id, treating_doctor, procedure_code, admission_date, discharge_date,
         submission_ts::TIMESTAMP as sub_ts, claim_amount, 'silver' as origin
  from silver.claims where lob = 'Health'
  union all
  select clm_no, policy_ref, hospital_code, treating_doctor, procedure_code, doa, dod, submitted_at::TIMESTAMP,
         cast(regexp_replace(claimed_amount, 'Rs\.|/-|,|\s', '', 'g') as double), 'live'
  from live.tpa_claims_raw
), cnt as (
  select *, count(*) over (partition by policy_number order by sub_ts
                           range between interval 180 days preceding and current row) as claims_in_180d
  from src
)
select c.claim_id, c.origin, c.policy_number as policy_key, c.treating_doctor, c.sub_ts::DATE as event_date,
       c.hospital_id, c.procedure_code, c.admission_date, c.claim_amount,
       date_diff('day', c.admission_date, c.discharge_date) as length_of_stay_days,
       date_diff('day', c.discharge_date, c.sub_ts::DATE) as submission_lag_days,
       date_diff('day', p.first_inception_date, c.admission_date) as policy_tenure_days,
       floor(date_diff('day', cu.date_of_birth, c.admission_date) / 365.25)::INT as age_years,
       p.sum_insured, p.region as policy_region, c.claims_in_180d - 1 as prior_claims_180d, c.claims_in_180d
from cnt c join silver.policies p on p.policy_number = c.policy_number
join silver.customers cu on cu.customer_id = p.customer_id
"""


def live_frame(con, origin: str = "silver") -> pd.DataFrame:
    """Health claims derived from silver.claims (origin='silver') or the 24 raw live arrivals ('live')."""
    con.execute("SET TimeZone='UTC'")
    df = con.execute(_LIVE_SQL).df()
    df["event_date"] = pd.to_datetime(df["event_date"])
    df["admission_date"] = pd.to_datetime(df["admission_date"])
    df["doctor_id"] = df["treating_doctor"].map(doctor_id_from_name)
    # Computed over silver AND live claims together, so a live arrival sees earlier warehouse claims on its policy
    # (history computes it over the whole table the same way).
    df["dup14"] = duplicate_within_14d(df)
    return df[df.origin == origin].drop(columns="origin").reset_index(drop=True)


_LIVE_CACHE: dict = {}


def live_arrivals(con) -> pd.DataFrame:
    """The 24 live arrivals as a canonical frame, cached per database file version (it is a pure function of the
    warehouse, and building it costs ~70 ms, which the claim detail page would otherwise pay three times per request).
    The cache key includes the file's modification time, so a re-ingest is picked up. Treat the result as read-only.
    """
    path = con.execute("select path from duckdb_databases() where path is not null limit 1").fetchone()[0]
    key = (path, os.stat(path).st_mtime_ns)
    if key not in _LIVE_CACHE:
        _LIVE_CACHE.clear()
        _LIVE_CACHE[key] = live_frame(con, "live")
    return _LIVE_CACHE[key]


def doctor_id_from_name(name) -> str | None:
    """'Dr. Demo Physician 05-06' -> 'DR-H05-06' (same id style as the history extended table)."""
    m = re.search(r"(\d{2})-(\d{2})\s*$", str(name))
    return f"DR-H{m.group(1)}-{m.group(2)}" if m else None


# ------------------------------------------------------------------ extended-feature helpers
def fit_ring_doctors(train: pd.DataFrame, min_claims: int = 30, lift: float = 3.0) -> list[str]:
    """Doctors whose fraud rate in the TRAINING period is >= lift x the base rate (data-driven, no peeking)."""
    base = train["label"].mean()
    g = train.groupby("doctor_id")["label"].agg(["size", "mean"])
    return sorted(g[(g["size"] >= min_claims) & (g["mean"] >= lift * base)].index)


def duplicate_within_14d(df: pd.DataFrame) -> pd.Series:
    """1 if another claim with the same policy and procedure was admitted in the 14 days up to this admission."""
    d = df[["policy_key", "procedure_code", "admission_date"]].copy()
    d["i"] = np.arange(len(d))
    m = d.merge(d, on=["policy_key", "procedure_code"], suffixes=("", "_o"))
    gap = (m["admission_date"] - m["admission_date_o"]).dt.days
    hit = m[(m["i"] != m["i_o"]) & (gap >= 0) & (gap <= 14)]["i"].unique()
    out = np.zeros(len(d), dtype=int)
    out[hit] = 1
    return pd.Series(out, index=df.index)


def severity_estimate(df: pd.DataFrame, ref: Reference, region: pd.Series) -> pd.Series:
    c = ref.sev
    lin = (
        c[("intercept", "")]
        + df.procedure_code.map(lambda p: c.get(("procedure", p), 0.0))
        + df.hospital_tier.map(lambda t: c.get(("hospital_tier", str(int(t))), 0.0))
        + region.map(lambda r: c.get(("region", r), 0.0))
        + c[("age", "")] * df.age_years
        + c[("log_los", "")] * np.log(df.length_of_stay_days.clip(lower=1))
    )
    return np.exp(lin) * c[("smearing", "")]


# ------------------------------------------------------------------ the single feature builder
def build_features(
    df: pd.DataFrame, ref: Reference, extended: bool = False, ring_doctors: list[str] | None = None
) -> pd.DataFrame:
    d = df.copy()
    if "hospital_tier" not in d:
        d["hospital_tier"] = d.hospital_id.map(ref.hospitals.hospital_tier)
    norm = d.procedure_code.map(ref.norms.norm_amount)
    f = pd.DataFrame(index=d.index)
    f["hospital_tier"] = d.hospital_tier.astype(float)
    f["age_years"] = d.age_years.astype(float)
    f["length_of_stay_days"] = d.length_of_stay_days.astype(float)
    f["sum_insured"] = d.sum_insured.astype(float)
    f["policy_tenure_days"] = d.policy_tenure_days.astype(float)
    f["prior_claims_180d"] = d.prior_claims_180d.astype(float)
    f["submission_lag_days"] = d.submission_lag_days.astype(float)
    f["log_claim_amount"] = np.log(d.claim_amount.astype(float))
    f["amount_to_norm_ratio"] = d.claim_amount / norm
    f["is_watchlist_hospital"] = d.hospital_id.map(ref.hospitals.fraud_watchlist).fillna(False).astype(int)
    f["hospital_code"] = d.hospital_id.str.extract(r"(\d+)")[0].astype(float).fillna(-1)
    f["procedure_code_enc"] = (
        d.procedure_code.map({p: i for i, p in enumerate(ref.procedures)}).fillna(-1).astype(float)
    )
    f["claim_to_sum_insured"] = d.claim_amount / d.sum_insured
    f["los_vs_norm"] = d.length_of_stay_days / d.procedure_code.map(ref.norms.typical_los_days)
    f["early_tenure"] = (d.policy_tenure_days < 90).astype(int)
    f["late_submission"] = (d.submission_lag_days > 60).astype(int)
    f["frequent_claimant"] = (d.prior_claims_180d >= 2).astype(int)
    cols = list(BASE_FEATURES)
    if extended:
        f["is_ring_doctor"] = d.doctor_id.isin(ring_doctors or []).astype(int)
        f["duplicate_within_14d"] = d["dup14"] if "dup14" in d else duplicate_within_14d(d)
        cols += EXT_FEATURES
    return f[cols].astype(float)


def rule_inputs(df: pd.DataFrame, ref: Reference) -> pd.DataFrame:
    """The columns rules.py needs, from a canonical frame."""
    return pd.DataFrame(
        {
            "amount_to_norm_ratio": df.claim_amount / df.procedure_code.map(ref.norms.norm_amount),
            "policy_tenure_days": df.policy_tenure_days,
            "is_watchlist_hospital": df.hospital_id.map(ref.hospitals.fraud_watchlist).fillna(False),
            "claims_in_180d": df.prior_claims_180d + 1,  # the rule counts this claim too
            "submission_lag_days": df.submission_lag_days,
        },
        index=df.index,
    )
