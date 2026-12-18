"""Claims queue, claim detail and events. Reads DuckDB; scores come from scores.claim_scores (written by score_all)."""

import json
import math

from ..ml import features as F
from ..ml import rules as R

SORTABLE = {
    "claim_id",
    "submission_date",
    "claim_amount",
    "hybrid_score",
    "rule_score",
    "ml_prob",
    "claim_status",
    "hospital_id",
    "lob",
    "risk_band",
    "procedure_code",
    "alert_count",
    "claimant_name",
}


def rows(con, sql: str, params: list | None = None) -> list[dict]:
    cur = con.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def one(con, sql: str, params: list | None = None) -> dict | None:
    r = rows(con, sql, params)
    return r[0] if r else None


def build_claims_list(con) -> int:
    """Materialise the table behind the claims queue (call after scores.claim_scores exists)."""
    con.execute("DROP TABLE IF EXISTS scores.claims_list")
    con.execute("""
        CREATE TABLE scores.claims_list AS
        SELECT e.claim_id, e.lob, e.claim_status, e.submission_date, e.submission_month, e.claim_amount, e.approved_amount, e.paid_amount,
               e.policy_number, coalesce(c.tpa_claimant_name, e.policyholder_name) AS claimant_name, e.policyholder_name,
               e.hospital_id, e.hospital_name, e.hospital_on_watchlist, c.treating_doctor, e.procedure_code, e.procedure_desc,
               e.admission_date, e.discharge_date, e.fraud_score AS rule_score, e.fraud_band AS rule_band,
               s.ml_prob, s.ml_percentile, s.isolation_score, e.severity_estimate, e.severity_low_p10, e.severity_high_p90,
               coalesce(a.n, 0) AS alert_count, coalesce(a.n, 0) > 0 AS has_alert
        FROM gold.claims_enriched e
        JOIN silver.claims c USING (claim_id)
        LEFT JOIN scores.claim_scores s ON s.claim_id = e.claim_id AND s.origin = 'silver'
        LEFT JOIN (SELECT claim_id, count(*) AS n FROM gold.alert_events GROUP BY 1) a ON a.claim_id = e.claim_id
    """)
    return con.execute("select count(*) from scores.claims_list").fetchone()[0]


def scored_cte(eff: dict) -> tuple[str, list]:
    """CTE adding hybrid_score and risk_band from the current settings (so changing a setting needs no re-scoring)."""
    w = eff["hybrid_ml_weight"]
    sql = """b AS (SELECT cl.*, CASE WHEN ml_percentile IS NULL THEN NULL ELSE ? * ml_percentile + (1 - ?) * rule_score END AS hybrid_score
                   FROM scores.claims_list cl),
             c AS (SELECT b.*, CASE WHEN hybrid_score IS NULL THEN NULL WHEN hybrid_score >= ? THEN 'High'
                                     WHEN hybrid_score >= ? THEN 'Medium' ELSE 'Low' END AS risk_band FROM b)"""
    return sql, [w, w, eff["risk_high_hybrid"], eff["risk_medium_hybrid"]]


def list_claims(
    con,
    eff: dict,
    page=1,
    page_size=50,
    sort="submission_date",
    order="desc",
    risk_band=None,
    status=None,
    lob=None,
    hospital_id=None,
    procedure_code=None,
    date_from=None,
    date_to=None,
    q=None,
    has_alert=None,
) -> dict:
    if sort not in SORTABLE:
        raise ValueError(f"cannot sort by {sort}")
    cte, params = scored_cte(eff)
    where, wp = [], []

    def multi(col, val):
        vals = [v for v in str(val).split(",") if v]
        where.append(f"{col} IN ({','.join('?' * len(vals))})")
        wp.extend(vals)

    for col, val in (
        ("risk_band", risk_band),
        ("claim_status", status),
        ("lob", lob),
        ("hospital_id", hospital_id),
        ("procedure_code", procedure_code),
    ):
        if val:
            multi(col, val)
    if date_from:
        where.append("submission_date >= ?")
        wp.append(date_from)
    if date_to:
        where.append("submission_date <= ?")
        wp.append(date_to)
    if has_alert is not None:
        where.append("has_alert = ?")
        wp.append(has_alert)
    if q:
        where.append("(claim_id ILIKE ? OR policy_number ILIKE ? OR claimant_name ILIKE ?)")
        wp.extend([f"%{q}%"] * 3)
    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    direction = "DESC" if str(order).lower() == "desc" else "ASC"
    sql = f"""WITH {cte}
              SELECT *, count(*) OVER () AS _total FROM c {wsql}
              ORDER BY {sort} {direction} NULLS LAST, claim_id LIMIT ? OFFSET ?"""
    items = rows(con, sql, params + wp + [page_size, (page - 1) * page_size])
    total = items[0]["_total"] if items else 0
    for it in items:
        it.pop("_total", None)
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": math.ceil(total / page_size) if total else 0,
    }


# ------------------------------------------------------------------ detail
def _parse_live_claim(con, claim_id: str) -> dict | None:
    raw = one(con, "select * from live.tpa_claims_raw where clm_no = ?", [claim_id])
    if not raw:
        return None
    f = F.live_arrivals(con)
    d = f[f.claim_id == claim_id].iloc[0]
    return {
        "claim_id": claim_id,
        "policy_number": raw["policy_ref"],
        "source_system": "TPA_FEED",
        "lob": "Health",
        "tpa_name": raw["tpa_name"],
        "tpa_reference": raw["tpa_ref"],
        "tpa_claimant_name": raw["claimant_name"],
        "tpa_claimant_dob": raw["claimant_dob"],
        "hospital_id": raw["hospital_code"],
        "treating_doctor": raw["treating_doctor"],
        "procedure_code": raw["procedure_code"],
        "diagnosis_code": raw["diagnosis_code"],
        "admission_date": raw["doa"],
        "discharge_date": raw["dod"],
        "submission_ts": raw["submitted_at"],
        "submission_date": d["event_date"].date(),
        "claim_amount": float(d["claim_amount"]),
        "approved_amount": None,
        "paid_amount": None,
        "claim_status": str(raw["status"]).title(),
        "closed_date": None,
    }


def claim_core(con, claim_id: str) -> tuple[dict | None, bool]:
    c = one(
        con,
        """select claim_id, policy_number, source_system, lob, tpa_name, tpa_reference, tpa_claimant_name, tpa_claimant_dob,
                    hospital_id, treating_doctor, procedure_code, procedure_desc, diagnosis_code, loss_description, loss_date,
                    admission_date, discharge_date, submission_ts, submission_date, claim_amount, approved_amount, paid_amount,
                    claim_status, closed_date from silver.claims where claim_id = ?""",
        [claim_id],
    )
    if c:
        return c, False
    live = _parse_live_claim(con, claim_id)
    if live:
        return live, True
    from . import upload_service as US  # lazy: upload_service imports this module

    return US.claim_core(claim_id), False


def factors_for_frame(ref, rules, d) -> dict[str, list[dict]]:
    """Rule factors with human-readable details for every row of a canonical frame (needs claims_in_180d, policy_region).
    Shared by the live arrivals and by uploaded claims, so both are explained by the same code."""
    pts = R.rule_factor_points(F.rule_inputs(d, ref), rules)
    out = {}
    for i, r in zip(d.index, d.itertuples(index=False), strict=True):
        norm = ref.norms.norm_amount[r.procedure_code]
        wl = bool(ref.hospitals.fraud_watchlist.get(r.hospital_id, False))
        detail = {
            "AMOUNT_VS_NORM": f"Claim {r.claim_amount:,.0f} is {r.claim_amount / norm:.2f}x the procedure norm of {norm:,.0f}",
            "EARLY_TENURE": f"Policy age at admission: {int(r.policy_tenure_days)} days",
            "WATCHLIST_HOSPITAL": f"{ref.hospitals.hospital_name[r.hospital_id]} is "
            + ("on the hospital watchlist" if wl else "not on the watchlist"),
            "CLAIM_FREQUENCY": f"{int(r.claims_in_180d)} claim(s) on this policy in the last 180 days",
            "LATE_SUBMISSION": f"Submitted {int(r.submission_lag_days)} day(s) after discharge",
        }
        out[r.claim_id] = [
            {"claim_id": r.claim_id, "factor": k, "detail": detail[k], "points": int(pts.loc[i, k])}
            for k in R.FACTORS
        ]
    return out


def _factors_for_live(con, claim_id: str) -> list[dict]:
    f = F.live_arrivals(con)
    return factors_for_frame(F.Reference(con), R.load_rules(con), f[f.claim_id == claim_id])[claim_id]


def severity_for_frame(ref, d) -> dict[str, dict]:
    """Expected amount (and its 10th-90th percentile range) from the severity model, with claimed / expected."""
    d = d.copy()
    d["hospital_tier"] = d.hospital_id.map(ref.hospitals.hospital_tier)
    est = F.severity_estimate(d, ref, d.policy_region)
    sig = ref.sev[("sigma", "")]
    rnd = lambda v: round(v / 100) * 100
    out = {}
    for cid, e, amt in zip(d.claim_id, est, d.claim_amount, strict=True):
        c = float(e) / ref.sev[("smearing", "")]
        out[cid] = {
            "severity_estimate": rnd(float(e)),
            "severity_low_p10": rnd(c * math.exp(-1.2816 * sig)),
            "severity_high_p90": rnd(c * math.exp(1.2816 * sig)),
            "actual_vs_estimate": round(float(amt) / rnd(float(e)), 2),
        }
    return out


def _severity_live(con, claim_id: str, amount: float) -> dict:
    f = F.live_arrivals(con)
    return severity_for_frame(F.Reference(con), f[f.claim_id == claim_id])[claim_id]


def hybrid_and_band(
    eff: dict, ml_percentile: float | None, rule_score: float | None
) -> tuple[float | None, str | None]:
    """Hybrid score and risk band from the CURRENT settings (same formula as the warehouse claims)."""
    if ml_percentile is None or rule_score is None:
        return None, None
    w = eff["hybrid_ml_weight"]
    hyb = w * ml_percentile + (1 - w) * rule_score
    band = (
        "High" if hyb >= eff["risk_high_hybrid"] else "Medium" if hyb >= eff["risk_medium_hybrid"] else "Low"
    )
    return hyb, band


def get_claim_detail(con, eff: dict, claim_id: str) -> dict | None:
    """The claim with scores and explanations; `why_low` says why a Low-band claim is Low (empty for other bands)."""
    from .summary_service import why_low

    d = _claim_detail(con, eff, claim_id)
    if d is not None:
        d["why_low"] = why_low(d, eff)
    return d


def _claim_detail(con, eff: dict, claim_id: str) -> dict | None:
    from . import upload_service as US

    if up := US.get_claim(claim_id):
        return US.claim_detail(con, eff, up)
    core, is_live = claim_core(con, claim_id)
    if not core:
        return None
    pol = one(
        con,
        "select policy_number, customer_id, product_name, sum_insured, annual_premium, first_inception_date, period_start, period_end, "
        "policy_status, region from silver.policies where policy_number = ?",
        [core["policy_number"]],
    )
    cust = (
        one(
            con,
            "select customer_id, full_name, date_of_birth, city, state, kyc_verified, kyc_verified_date from silver.customers where customer_id = ?",
            [pol["customer_id"]],
        )
        if pol
        else None
    )
    hosp = (
        one(
            con,
            "select hospital_id, hospital_name, city, region, hospital_tier, fraud_watchlist, watchlist_reason from ref.hospitals where hospital_id = ?",
            [core["hospital_id"]],
        )
        if core.get("hospital_id")
        else None
    )
    norm = (
        one(
            con,
            "select norm_amount, typical_los_days from ref.procedure_norms where procedure_code = ?",
            [core["procedure_code"]],
        )
        if core.get("procedure_code")
        else None
    )

    sc = one(con, "select * from scores.claim_scores where claim_id = ?", [claim_id])
    scores = None
    if sc:
        w = eff["hybrid_ml_weight"]
        hyb = w * sc["ml_percentile"] + (1 - w) * sc["rule_score"]
        band = (
            "High"
            if hyb >= eff["risk_high_hybrid"]
            else "Medium" if hyb >= eff["risk_medium_hybrid"] else "Low"
        )
        scores = {
            "rule_score": sc["rule_score"],
            "rule_band": one(
                con,
                "select band from config.fraud_score_bands where ? between min_score and max_score",
                [sc["rule_score"]],
            )["band"],
            "ml_prob": sc["ml_prob"],
            "ml_percentile": sc["ml_percentile"],
            "hybrid_score": hyb,
            "risk_band": band,
            "flagged": band == "High",
            "isolation_score": sc["isolation_score"],
            "model_version": sc["model_version"],
            "scored_at": sc["scored_at"],
        }
    if is_live:
        factors, sev, cohort = (
            _factors_for_live(con, claim_id),
            _severity_live(con, claim_id, core["claim_amount"]),
            None,
        )
    else:
        factors = rows(
            con,
            "select factor, detail, points from gold.fraud_score_factors where claim_id = ? order by points desc, factor",
            [claim_id],
        )
        sev = one(
            con,
            "select s.severity_estimate, e.severity_low_p10, e.severity_high_p90, s.actual_vs_estimate from gold.severity_estimates s "
            "join gold.claims_enriched e on e.claim_id = s.claim_id where s.claim_id = ?",
            [claim_id],
        )
        cohort = one(
            con,
            "select cohort_size, cohort_p25, cohort_median, cohort_p75, percentile_in_cohort from gold.claim_cohort_position where claim_id = ?",
            [claim_id],
        )
    alerts = rows(
        con,
        "select alert_id, rule_id, severity, message, triggered_at, acknowledged from gold.alert_events where claim_id = ? order by triggered_at",
        [claim_id],
    )
    return {
        "claim": core,
        "is_live_arrival": is_live,
        "policy": pol,
        "customer": cust,
        "hospital": hosp,
        "procedure_norm": norm,
        "scores": scores,
        "rule_factors": factors,
        "shap_reasons": json.loads(sc["shap_reasons"]) if sc else [],
        "severity": sev,
        "cohort": cohort,
        "alerts": alerts,
    }


def get_events(con, claim_id: str) -> list[dict] | None:
    from . import upload_service as US

    if US.get_claim(claim_id):
        return US.events_for(claim_id)
    if one(con, "select 1 as x from silver.claims where claim_id = ?", [claim_id]):
        return rows(
            con,
            "select event_id, status, event_ts, approved_amount, source_system from silver.claim_events where claim_id = ? order by event_ts, event_id",
            [claim_id],
        )
    raw = rows(
        con, "select payload from live.claim_events_raw where payload like ?", [f'%"claim_id": "{claim_id}"%']
    )
    if not raw and not one(con, "select 1 as x from live.tpa_claims_raw where clm_no = ?", [claim_id]):
        return None
    ev = [json.loads(r["payload"]) for r in raw]
    return [
        {
            "event_id": e["event_id"],
            "status": e["status"],
            "event_ts": e["event_ts"],
            "approved_amount": e.get("approved_amount"),
            "source_system": e.get("source"),
        }
        for e in ev
    ]
