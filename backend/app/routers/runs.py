"""Agent endpoints: start a run, stream it (SSE), list/inspect runs, record the human decision, replay a live claim."""

import json
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..agent import graph as G
from ..agent import runner as R
from ..agent.nodes import evidence_catalog
from ..agent.schemas import HumanDecision
from ..db import sqlite_session
from ..deps import current_user, get_duck, get_session
from ..models_sql import AgentRun, Decision, RunStep
from ..services import claims_service as cs
from ..services import email_service as ES
from ..services import report_service as RS
from ..services import settings_service as settings_svc
from ..services.audit_service import audit

router = APIRouter(tags=["agent"], dependencies=[Depends(current_user)])

TERMINAL = ("completed", "cleared", "failed")


def _run_dict(r: AgentRun) -> dict:
    return {
        "run_id": r.run_id,
        "claim_id": r.claim_id,
        "status": r.status,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
        "started_by": r.started_by,
        "verdict": r.verdict,
        "report": r.report,
    }


def _step_dict(s: RunStep) -> dict:
    return {
        "id": s.id,
        "node": s.node,
        "status": s.status,
        "started_at": s.started_at,
        "finished_at": s.finished_at,
        "summary": s.summary,
        "tokens": s.tokens,
        "cost": s.cost,
    }


def _start(session, claim_id: str, user: str) -> AgentRun:
    busy = session.scalar(
        select(AgentRun).where(AgentRun.claim_id == claim_id, AgentRun.status.in_(R.ACTIVE))
    )
    if busy:
        raise HTTPException(409, f"Run {busy.run_id} is already {busy.status} for this claim")
    run = R.create_run(session, claim_id, user)
    R.submit_run(run.run_id, claim_id, user)
    return run


@router.post("/claims/live/replay", status_code=202)
def replay_live(
    claim_id: str | None = None,
    con=Depends(get_duck),
    session=Depends(get_session),
    user=Depends(current_user),
):
    """Run one of the live arrivals through scoring and the agent. Without `claim_id`, the next one not yet replayed."""
    live = [
        r["clm_no"]
        for r in cs.rows(con, "select clm_no from live.tpa_claims_raw order by submitted_at, clm_no")
    ]
    if claim_id is None:
        done = set(
            session.scalars(
                select(AgentRun.claim_id).where(AgentRun.claim_id.in_(live), AgentRun.status != "failed")
            )
        )
        todo = [c for c in live if c not in done]
        if not todo:
            raise HTTPException(
                409, "All live arrivals were already replayed; pass claim_id to replay one again"
            )
        claim_id = todo[0]
    elif claim_id not in live:
        raise HTTPException(404, f"{claim_id} is not one of the {len(live)} live arrivals")
    run = _start(session, claim_id, user)
    audit(session, user, "live.replay", "claim", claim_id, claim_id, after={"run_id": run.run_id})
    return {"run_id": run.run_id, "claim_id": claim_id, "status": run.status, "live_arrivals": len(live)}


@router.post("/claims/{claim_id}/investigate", status_code=202)
def investigate(
    claim_id: str, con=Depends(get_duck), session=Depends(get_session), user=Depends(current_user)
):
    if cs.claim_core(con, claim_id)[0] is None:
        raise HTTPException(404, "Claim not found")
    eff = settings_svc.effective(session)
    d = cs.get_claim_detail(con, eff, claim_id)
    sc = (d or {}).get("scores") or {}
    if (
        sc.get("risk_band") == "Low"
    ):  # Low claims are not sent to the agent; the claim page says why it is Low
        raise HTTPException(
            409,
            f"This claim is in the Low band (hybrid {sc['hybrid_score']:.1f}, below the Medium cut-off "
            f"{eff['risk_medium_hybrid']:.1f}), so it is not sent for investigation.",
        )
    run = _start(session, claim_id, user)
    return {"run_id": run.run_id, "status": run.status}


@router.get("/runs")
def list_runs(
    claim_id: str | None = None,
    status: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    session=Depends(get_session),
):
    q = select(AgentRun)
    if claim_id:
        q = q.where(AgentRun.claim_id == claim_id)
    if status:
        q = q.where(AgentRun.status.in_(status.split(",")))
    total = session.scalar(select(func.count()).select_from(q.subquery()))
    rs = session.scalars(
        q.order_by(AgentRun.started_at.desc()).limit(page_size).offset((page - 1) * page_size)
    )
    return {"items": [_run_dict(r) for r in rs], "total": total, "page": page, "page_size": page_size}


def _get_run(session, run_id: str) -> AgentRun:
    r = session.get(AgentRun, run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    return r


@router.get("/runs/{run_id}")
def run_detail(run_id: str, session=Depends(get_session)):
    r = _get_run(session, run_id)
    steps = session.scalars(select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.id))
    decisions = session.scalars(select(Decision).where(Decision.run_id == run_id).order_by(Decision.id))
    try:
        state = G.final_state(run_id)
    except Exception:  # noqa: BLE001 - no checkpoint yet (run just started)
        state = {}
    evidence = evidence_catalog(state) if state.get("claim") else {}
    keep = (
        "enrichment",
        "doc_findings",
        "rule_factors",
        "shap_reasons",
        "hybrid_score",
        "risk_band",
        "final_action",
    )
    return {
        **_run_dict(r),
        "steps": [_step_dict(s) for s in steps],
        "decisions": [
            {
                "decision": d.decision,
                "comment": d.comment,
                "decided_by": d.decided_by,
                "decided_at": d.decided_at,
            }
            for d in decisions
        ],
        "state": {k: state.get(k) for k in keep},
        "evidence": evidence,  # id -> text for every id the verdict may cite
    }


@router.get("/runs/{run_id}/stream")
def stream_run(run_id: str, after: int = 0, session=Depends(get_session)):
    """Server-sent events. `step` events replay every step after id `after`, then new ones as they are written.
    The stream closes with `waiting_for_approval` (reconnect after the decision) or `done`."""
    _get_run(session, run_id)

    def gen():
        last, deadline = after, time.time() + 900
        yield "retry: 3000\n\n"
        while time.time() < deadline:
            with sqlite_session() as s:
                steps = list(
                    s.scalars(
                        select(RunStep)
                        .where(RunStep.run_id == run_id, RunStep.id > last)
                        .order_by(RunStep.id)
                    )
                )
                status = s.get(AgentRun, run_id).status
            for st in steps:
                last = st.id
                yield f"id: {st.id}\nevent: step\ndata: {json.dumps(_step_dict(st), default=str)}\n\n"
            if not steps and status in TERMINAL:
                yield f"event: done\ndata: {json.dumps({'status': status})}\n\n"
                return
            if not steps and status == "waiting_for_approval":
                yield f"event: waiting_for_approval\ndata: {json.dumps({'status': status})}\n\n"
                return
            if not steps:
                yield ": keep-alive\n\n"
            time.sleep(0.25)
        yield "event: timeout\ndata: {}\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/runs/{run_id}/decision")
def decide(run_id: str, body: HumanDecision, session=Depends(get_session), user=Depends(current_user)):
    run = _get_run(session, run_id)
    if run.status != "waiting_for_approval":
        raise HTTPException(409, f"Run is {run.status}, not waiting for approval")
    if body.decision == "override" and not body.override_action:
        raise HTTPException(422, "override needs override_action")
    if body.decision == "approve" and not run.verdict:
        raise HTTPException(
            422,
            "There is no recommendation to approve (the investigation failed); use override with an action",
        )
    decision = {**body.model_dump(), "user": user}
    if not R.record_decision(session, run, decision, user):
        raise HTTPException(409, "Decision already recorded for this run")
    R.submit_resume(run_id, decision, user)
    return {"run_id": run_id, "status": "running"}


# ------------------------------------------------------------------------------------------------ case reports
@router.get("/runs/{run_id}/report.pdf")
def report_pdf(run_id: str, session=Depends(get_session), user=Depends(current_user)):
    r = _get_run(session, run_id)
    if not r.report:
        raise HTTPException(404, "This run has no report yet")
    body = RS.report_pdf(r)
    audit(session, user, "report.download", "agent_run", r.run_id, r.claim_id, after={"format": "pdf"})
    return Response(
        body,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="case_report_{r.claim_id}_{r.run_id}.pdf"'},
    )


class SendReport(BaseModel):
    to: str = Field(min_length=2, max_length=80)
    note: str = Field("", max_length=1000)


@router.get("/reports/recipients")
def recipients():
    return {"recipients": RS.RECIPIENTS}


@router.post("/runs/{run_id}/handoffs", status_code=201)
def send_report(run_id: str, body: SendReport, session=Depends(get_session), user=Depends(current_user)):
    """Send the case report to a person or team inside the app (no email). Recorded on the claim and in the audit log."""
    r = _get_run(session, run_id)
    try:
        h = RS.send(session, user, r, body.to, body.note)
    except LookupError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return RS.handoff_dict(h)


class EmailReport(BaseModel):
    to: list[str] = Field(min_length=1, max_length=ES.MAX_RECIPIENTS)
    note: str = Field("", max_length=1000)


@router.get("/reports/email-status")
def email_status():
    """Whether email is set up (never returns the SMTP username or password)."""
    return ES.status()


@router.post("/runs/{run_id}/email", status_code=201)
def email_report(run_id: str, body: EmailReport, session=Depends(get_session), user=Depends(current_user)):
    """Email the case report as a PDF through the SMTP server in .env. Recorded on the claim and in the audit log."""
    r = _get_run(session, run_id)
    try:
        h = RS.email(session, user, r, body.to, body.note)
    except LookupError as e:
        raise HTTPException(409, str(e)) from e
    except ES.EmailNotConfigured as e:
        raise HTTPException(503, str(e)) from e
    except ES.EmailFailed as e:
        raise HTTPException(502, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return RS.handoff_dict(h)


@router.get("/runs/{run_id}/handoffs")
def run_handoffs(run_id: str, session=Depends(get_session)):
    _get_run(session, run_id)
    return {"items": RS.handoffs(session, run_id=run_id)}


@router.get("/reports/sent")
def sent_reports(limit: int = Query(50, ge=1, le=200), session=Depends(get_session)):
    """Every report sent inside the app, newest first."""
    return {"items": RS.handoffs(session, limit=limit)}
