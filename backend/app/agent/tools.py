"""Read-only tools (LangChain tools) over a read-only DuckDB connection. No tool can change a claim."""

from langchain_core.tools import tool

from ..services import claims_service as cs
from ..services.claims_service import one, rows

WINDOW_DAYS = 14

# Warehouse claims and the live arrivals as one table, so a live claim also sees earlier live claims on its policy.
ALL_CLAIMS = r"""all_claims as (
  select claim_id, policy_number, cast(submission_date as date) as submission_date, claim_amount, claim_status,
         procedure_code, treating_doctor, 'warehouse' as source from silver.claims
  union all
  select clm_no, policy_ref, cast(cast(submitted_at as timestamp) as date),
         cast(regexp_replace(claimed_amount, 'Rs\.|/-|,|\s', '', 'g') as double),
         upper(left(status, 1)) || lower(substr(status, 2)), procedure_code, treating_doctor, 'live'
  from live.tpa_claims_raw
  union all
  select claim_id, policy_number, cast(submission_date as date), claim_amount, claim_status, procedure_code,
         treating_doctor, 'upload' from _uploaded_v
)"""


def make_tools(con) -> dict:
    """Build the six tools bound to one read-only connection. Returns {name: tool}.
    Uploaded claims (SQLite) are exposed to the SQL as a temporary in-memory view; nothing is written to the warehouse.
    """
    from ..services import upload_service as US

    con.register("_uploaded_v", US.uploaded_frame())

    def _claim(claim_id: str) -> dict:
        core, _ = cs.claim_core(con, claim_id)
        if not core:
            raise ValueError(f"claim {claim_id} not found")
        return core

    @tool
    def get_hospital_info(hospital_id: str) -> dict:
        """Hospital details including fraud-watchlist status and the reason."""
        h = one(
            con,
            "select hospital_id, hospital_name, city, region, hospital_tier, is_network, fraud_watchlist, watchlist_reason "
            "from ref.hospitals where hospital_id = ?",
            [hospital_id],
        )
        return h or {"hospital_id": hospital_id, "found": False}

    @tool
    def get_policy_history(policy_number: str) -> dict:
        """Policy tenure and every claim on the policy, warehouse history and live arrivals (id, date, amount, status)."""
        pol = one(
            con,
            "select policy_number, product_name, sum_insured, first_inception_date, period_start, period_end, policy_status "
            "from silver.policies where policy_number = ?",
            [policy_number],
        )
        claims = rows(
            con,
            f"with {ALL_CLAIMS} select claim_id, submission_date, claim_amount, claim_status, procedure_code, source "
            "from all_claims where policy_number = ? order by submission_date, claim_id",
            [policy_number],
        )
        return {
            "policy": pol,
            "claims_on_policy": claims,
            "n_claims": len(claims),
            "n_warehouse": sum(c["source"] == "warehouse" for c in claims),
            "n_live": sum(c["source"] == "live" for c in claims),
        }

    @tool
    def find_similar_claims(claim_id: str) -> dict:
        """Other claims on the same policy within 14 days, same policy and procedure, and same doctor within 14 days."""
        c = _claim(claim_id)
        anchor = str(c["submission_date"])[:10]
        near = "abs(date_diff('day', submission_date, cast(? as date))) <= ?"
        same_policy = rows(
            con,
            f"with {ALL_CLAIMS} select claim_id, submission_date, claim_amount, procedure_code, claim_status, source "
            f"from all_claims where policy_number = ? and claim_id <> ? and {near} order by submission_date",
            [c["policy_number"], claim_id, anchor, WINDOW_DAYS],
        )
        doctor = rows(
            con,
            f"with {ALL_CLAIMS} select claim_id, policy_number, submission_date, claim_amount, source "
            f"from all_claims where treating_doctor = ? and claim_id <> ? and {near} order by submission_date limit 10",
            [c["treating_doctor"], claim_id, anchor, WINDOW_DAYS],
        )
        return {
            "window_days": WINDOW_DAYS,
            "same_policy": same_policy,
            "same_policy_same_procedure": [
                r for r in same_policy if r["procedure_code"] == c["procedure_code"]
            ],
            "same_doctor": doctor,
        }

    @tool
    def get_procedure_norm(procedure_code: str) -> dict:
        """Typical amount and length of stay for a procedure."""
        r = one(
            con,
            "select procedure_code, procedure_desc, norm_amount, typical_los_days from ref.procedure_norms where procedure_code = ?",
            [procedure_code],
        )
        return r or {"procedure_code": procedure_code, "found": False}

    @tool
    def get_claim_events(claim_id: str) -> list:
        """Status timeline of the claim."""
        return cs.get_events(con, claim_id) or []

    @tool
    def get_claimant_vs_policyholder(claim_id: str) -> dict:
        """Does the claimant named on the claim match the policyholder (name and date of birth)?"""
        c = _claim(claim_id)
        cust = one(
            con,
            "select cu.full_name, cu.date_of_birth from silver.policies p join silver.customers cu on cu.customer_id = p.customer_id "
            "where p.policy_number = ?",
            [c["policy_number"]],
        )
        if not cust:
            return {"claim_id": claim_id, "policyholder_found": False}
        norm = lambda s: " ".join(str(s or "").casefold().split())
        return {
            "claim_id": claim_id,
            "claimant_name": c["tpa_claimant_name"],
            "policyholder_name": cust["full_name"],
            "name_match": norm(c["tpa_claimant_name"]) == norm(cust["full_name"]),
            "dob_match": str(c.get("tpa_claimant_dob") or "")[:10] == str(cust["date_of_birth"])[:10],
        }

    ts = [
        get_hospital_info,
        get_policy_history,
        find_similar_claims,
        get_procedure_norm,
        get_claim_events,
        get_claimant_vs_policyholder,
    ]
    return {t.name: t for t in ts}
