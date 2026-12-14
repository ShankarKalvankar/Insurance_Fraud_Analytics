"""Graph state. Everything in it must be JSON-serialisable (it is checkpointed to SQLite)."""

import json
import operator
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict


class AgentState(TypedDict, total=False):
    claim_id: str
    claim: dict  # core facts: claim, policy, customer, hospital, procedure norm
    rule_score: float | None
    ml_score: float | None  # calibrated probability
    hybrid_score: float | None
    risk_band: str | None
    cleared: bool  # hybrid score below the investigation threshold
    rule_factors: list[dict]
    shap_reasons: list[dict]
    severity: dict | None
    enrichment: dict
    doc_findings: dict
    verdict: dict | None
    human_decision: dict | None
    final_action: str | None
    report: str | None
    trace: Annotated[list[dict], operator.add]  # one record per node execution


def now_iso() -> str:
    return datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="milliseconds")


def jsonable(obj: Any) -> Any:
    """Round-trip through JSON so dates, numpy scalars etc. become plain values."""
    return json.loads(json.dumps(obj, default=_default))


def _default(o):
    if hasattr(o, "item"):  # numpy scalar
        return o.item()
    return str(o)


def step_record(node: str, started: str, status: str, summary: str, usage=None) -> dict:
    return {
        "node": node,
        "status": status,  # ok | failed | skipped
        "started_at": started,
        "finished_at": now_iso(),
        "summary": summary,
        "tokens": getattr(usage, "tokens", None),
        "model": getattr(usage, "model", None),
    }
