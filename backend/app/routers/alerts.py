from fastapi import APIRouter, Depends, HTTPException, Query

from ..deps import current_user, get_duck, get_session
from ..models_sql import AlertAck
from ..schemas import AckIn
from ..services.audit_service import audit
from ..services.claims_service import one, rows

router = APIRouter(tags=["alerts"])


@router.get("/alerts")
def list_alerts(
    status: str = Query("all", pattern="^(all|open|acknowledged)$"),
    rule_id: str | None = None,
    severity: str | None = None,
    claim_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    con=Depends(get_duck),
    session=Depends(get_session),
    _=Depends(current_user),
):
    acks = {a.alert_id: a for a in session.query(AlertAck).all()}
    where, p = [], []
    for col, val in (("rule_id", rule_id), ("severity", severity), ("claim_id", claim_id)):
        if val:
            where.append(f"{col} = ?")
            p.append(val)
    items = rows(
        con,
        f"select * from gold.alert_events {'where ' + ' and '.join(where) if where else ''} order by triggered_at desc, alert_id",
        p,
    )
    for a in items:
        k = acks.get(a["alert_id"])
        a["acknowledged"] = bool(a["acknowledged"]) or k is not None
        a["acknowledged_by"] = k.acked_by if k else None
        a["acknowledged_at"] = k.acked_at if k else None
    if status != "all":
        items = [a for a in items if a["acknowledged"] == (status == "acknowledged")]
    total = len(items)
    return {
        "items": items[(page - 1) * page_size : page * page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "open": sum(not a["acknowledged"] for a in items),
    }


@router.post("/alerts/{alert_id}/ack")
def ack_alert(
    alert_id: str,
    body: AckIn | None = None,
    con=Depends(get_duck),
    session=Depends(get_session),
    user: str = Depends(current_user),
):
    a = one(
        con, "select alert_id, claim_id, acknowledged from gold.alert_events where alert_id = ?", [alert_id]
    )
    if not a:
        raise HTTPException(404, "Alert not found")
    if a["acknowledged"] or session.get(AlertAck, alert_id):
        raise HTTPException(409, "Alert already acknowledged")
    session.add(AlertAck(alert_id=alert_id, acked_by=user, comment=body.comment if body else None))
    session.commit()
    audit(
        session,
        user,
        "alert.ack",
        "alert",
        alert_id,
        claim_id=a["claim_id"],
        before={"acknowledged": False},
        after={"acknowledged": True},
        detail=body.comment if body else None,
    )
    return {"alert_id": alert_id, "acknowledged": True, "acknowledged_by": user}
