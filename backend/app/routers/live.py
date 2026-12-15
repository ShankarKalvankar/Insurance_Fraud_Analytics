"""The 24 live arrivals (bronze), with their scores and the latest agent run, for the Live claims page."""

from fastapi import APIRouter, Depends
from sqlalchemy import select

from ..deps import current_user, get_duck, get_session
from ..ml import features as F
from ..models_sql import AgentRun
from ..services import settings_service as st
from ..services.claims_service import rows

router = APIRouter(tags=["live"], dependencies=[Depends(current_user)])


@router.get("/live/claims")
def live_claims(con=Depends(get_duck), session=Depends(get_session)):
    eff = st.effective(session)
    w = eff["hybrid_ml_weight"]
    order = [
        r["clm_no"] for r in rows(con, "select clm_no from live.tpa_claims_raw order by submitted_at, clm_no")
    ]
    frame = F.live_frame(con, "live").set_index("claim_id")
    scores = {
        r["claim_id"]: r
        for r in rows(
            con,
            "select claim_id, rule_score, ml_prob, ml_percentile from scores.claim_scores where origin = 'live'",
        )
    }
    latest: dict[str, AgentRun] = {}
    for run in session.scalars(
        select(AgentRun).where(AgentRun.claim_id.in_(order)).order_by(AgentRun.started_at)
    ):
        latest[run.claim_id] = run
    items = []
    for cid in order:
        f, sc = frame.loc[cid], scores.get(cid)
        hybrid = None if not sc else w * sc["ml_percentile"] + (1 - w) * sc["rule_score"]
        band = (
            None
            if hybrid is None
            else (
                "High"
                if hybrid >= eff["risk_high_hybrid"]
                else "Medium" if hybrid >= eff["risk_medium_hybrid"] else "Low"
            )
        )
        run = latest.get(cid)
        items.append(
            {
                "claim_id": cid,
                "policy_number": f["policy_key"],
                "hospital_id": f["hospital_id"],
                "procedure_code": f["procedure_code"],
                "claim_amount": float(f["claim_amount"]),
                "submitted_on": str(f["event_date"].date()),
                "rule_score": None if not sc else sc["rule_score"],
                "ml_prob": None if not sc else sc["ml_prob"],
                "hybrid_score": None if hybrid is None else round(hybrid, 2),
                "risk_band": band,
                "run_id": run.run_id if run else None,
                "run_status": run.status if run else None,
            }
        )
    # a failed (e.g. interrupted by a restart) or never-started run does not count as "replayed"
    nxt = next((i["claim_id"] for i in items if i["run_status"] in (None, "failed")), None)
    return {"items": items, "total": len(items), "next_to_replay": nxt}
