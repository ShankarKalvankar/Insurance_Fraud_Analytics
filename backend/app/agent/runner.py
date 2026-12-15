"""Runs the graph in a background thread and persists everything to the app-state SQLite:
agent_runs, run_steps, decisions, audit_log. The SSE endpoint just reads these tables."""

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from sqlalchemy import update

from ..db import sqlite_session
from ..models_sql import AgentRun, Decision, RunStep, now
from ..services.audit_service import audit
from . import graph as G
from .llm import BaseLLM

log = logging.getLogger("fraud.agent.runner")
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="agent")
ACTIVE = ("running", "waiting_for_approval")


def new_run_id() -> str:
    return "RUN-" + uuid.uuid4().hex[:10].upper()


def create_run(session, claim_id: str, user: str) -> AgentRun:
    run = AgentRun(run_id=new_run_id(), claim_id=claim_id, status="running", started_by=user)
    session.add(run)
    session.commit()
    audit(session, user, "agent.run.start", "agent_run", run.run_id, claim_id, after={"status": "running"})
    return run


def fail_interrupted_runs() -> int:
    """At API start-up: a run still marked 'running' lost its worker thread with the old process, so it can never
    finish. Mark it failed (with a step and an audit row) so the UI can offer a clean replay.
    Runs 'waiting_for_approval' are NOT touched: their state is in the SQLite checkpointer and a decision resumes them.
    """
    from sqlalchemy import select

    n = 0
    with sqlite_session() as s:
        for run in s.scalars(select(AgentRun).where(AgentRun.status == "running")).all():
            s.add(
                RunStep(
                    run_id=run.run_id,
                    node="restart",
                    status="failed",
                    summary="The API restarted while this run was in progress; replay the claim to run it again",
                )
            )
            run.status, run.finished_at = "failed", now()
            s.commit()
            audit(
                s,
                "system",
                "agent.run.failed",
                "agent_run",
                run.run_id,
                run.claim_id,
                before={"status": "running"},
                after={"status": "failed", "error": "interrupted by an API restart"},
            )
            n += 1
    if n:
        log.warning("marked %d interrupted run(s) as failed after a restart", n)
    return n


def submit_run(run_id: str, claim_id: str, user: str, llm: BaseLLM | None = None):
    return _pool.submit(_consume, run_id, G.run_claim, (run_id, claim_id, llm), user)


def submit_resume(run_id: str, decision: dict, user: str, llm: BaseLLM | None = None):
    return _pool.submit(_consume, run_id, G.resume, (run_id, decision, llm), user)


def _dt(iso: str | None) -> datetime | None:
    return datetime.fromisoformat(iso) if iso else None


def _consume(run_id: str, fn, args: tuple, user: str) -> None:
    """Drain the event generator, writing each step as it happens. Never raises: failures become a failed run."""
    last_node = "run"
    try:
        with sqlite_session() as s:
            run = s.get(AgentRun, run_id)
            claim_id = run.claim_id
            interrupted = False
            for ev in fn(*args):
                if ev["type"] == "interrupt":
                    interrupted = True
                    p = ev["payload"]
                    s.add(
                        RunStep(
                            run_id=run_id, node="approve", status="waiting_for_approval", summary=p["reason"]
                        )
                    )
                    run.status = "waiting_for_approval"
                    s.commit()
                    audit(
                        s,
                        user,
                        "agent.run.waiting",
                        "agent_run",
                        run_id,
                        claim_id,
                        after={"reason": p["reason"]},
                    )
                    continue
                last_node = ev["node"]
                upd = ev["update"]
                for rec in upd.get("trace", []):
                    s.add(
                        RunStep(
                            run_id=run_id,
                            node=rec["node"],
                            status=rec["status"],
                            started_at=_dt(rec["started_at"]),
                            finished_at=_dt(rec["finished_at"]),
                            summary=rec["summary"],
                            tokens=rec.get("tokens"),
                        )
                    )
                if "verdict" in upd and upd["verdict"] is not None:
                    run.verdict = upd["verdict"]
                if upd.get("report"):
                    run.report = upd["report"]
                s.commit()
            if interrupted:
                return
            st = G.final_state(run_id)
            run.status = "cleared" if st.get("cleared") else "completed"
            run.finished_at = now()
            if run.verdict is not None:
                run.verdict = {
                    **run.verdict,
                    "final_action": st.get("final_action"),
                    "risk_band": st.get("risk_band"),
                }
            s.commit()
            audit(
                s,
                user,
                "agent.run.finish",
                "agent_run",
                run_id,
                claim_id,
                before={"status": "running"},
                after={"status": run.status, "final_action": st.get("final_action")},
            )
    except Exception as e:
        log.exception("run %s failed", run_id)
        with sqlite_session() as s:
            s.add(
                RunStep(
                    run_id=run_id,
                    node=last_node,
                    status="failed",
                    summary=f"{type(e).__name__}: {str(e)[:300]}",
                )
            )
            s.execute(
                update(AgentRun).where(AgentRun.run_id == run_id).values(status="failed", finished_at=now())
            )
            s.commit()
            audit(s, user, "agent.run.failed", "agent_run", run_id, None, after={"error": str(e)[:300]})


def record_decision(session, run: AgentRun, decision: dict, user: str) -> bool:
    """Store the human decision and flip waiting -> running atomically. Returns False if the run was not waiting
    (so two clicks cannot both resume it)."""
    res = session.execute(
        update(AgentRun)
        .where(AgentRun.run_id == run.run_id, AgentRun.status == "waiting_for_approval")
        .values(status="running")
    )
    if res.rowcount != 1:
        session.rollback()
        return False
    session.add(
        Decision(
            run_id=run.run_id,
            claim_id=run.claim_id,
            decision=decision["decision"],
            comment=decision["comment"],
            decided_by=user,
        )
    )
    session.commit()
    audit(
        session,
        user,
        f"decision.{decision['decision']}",
        "agent_run",
        run.run_id,
        run.claim_id,
        before={"status": "waiting_for_approval"},
        after={"decision": decision["decision"], "override_action": decision.get("override_action")},
        detail=decision["comment"],
    )
    return True
