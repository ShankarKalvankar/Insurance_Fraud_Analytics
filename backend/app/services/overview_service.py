from .claims_service import one, rows, scored_cte


def overview(con, eff: dict, acked_alert_ids: set) -> dict:
    cte, p = scored_cte(eff)
    k = one(
        con,
        f"""WITH {cte} SELECT count(*) AS total_claims, count(*) FILTER (WHERE lob = 'Health') AS health_claims,
                     count(hybrid_score) AS scored_claims, count(*) FILTER (WHERE risk_band = 'High') AS flagged,
                     count(*) FILTER (WHERE risk_band = 'Medium') AS medium_risk, sum(claim_amount) AS total_claimed FROM c""",
        p,
    )
    alerts = rows(con, "select alert_id from gold.alert_events where not acknowledged")
    k["open_alerts"] = sum(a["alert_id"] not in acked_alert_ids for a in alerts)
    k["fraud_review_rate"] = k["flagged"] / k["scored_claims"] if k["scored_claims"] else 0.0
    by_h = rows(
        con,
        f"""WITH {cte} SELECT hospital_id, any_value(hospital_name) AS hospital_name, bool_or(hospital_on_watchlist) AS on_watchlist, count(*) AS claims,
                         count(*) FILTER (WHERE risk_band = 'High') AS flagged,
                         round(count(*) FILTER (WHERE risk_band = 'High') * 1.0 / count(*), 4) AS flag_rate, round(avg(hybrid_score), 2) AS avg_hybrid
                         FROM c WHERE lob = 'Health' GROUP BY hospital_id ORDER BY flag_rate DESC""",
        p,
    )
    by_p = rows(
        con,
        f"""WITH {cte} SELECT procedure_code, any_value(procedure_desc) AS procedure_desc, count(*) AS claims,
                         count(*) FILTER (WHERE risk_band = 'High') AS flagged,
                         round(count(*) FILTER (WHERE risk_band = 'High') * 1.0 / count(*), 4) AS flag_rate
                         FROM c WHERE lob = 'Health' GROUP BY procedure_code ORDER BY flag_rate DESC""",
        p,
    )
    monthly = rows(
        con,
        f"""WITH {cte} SELECT strftime(submission_month, '%Y-%m') AS month, count(*) AS claims,
                            count(*) FILTER (WHERE lob = 'Health') AS health_claims, count(*) FILTER (WHERE risk_band = 'High') AS flagged
                            FROM c GROUP BY submission_month ORDER BY submission_month""",
        p,
    )
    by_status = rows(
        con, "select claim_status, count(*) as claims from silver.claims group by 1 order by 2 desc"
    )
    return {
        "kpis": k,
        "by_hospital": by_h,
        "by_procedure": by_p,
        "monthly": monthly,
        "by_status": by_status,
        "settings": eff,
    }
