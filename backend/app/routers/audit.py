from fastapi import APIRouter, Depends, Query

from ..deps import current_user, get_session
from ..models_sql import AuditLog

router = APIRouter(tags=["audit"], dependencies=[Depends(current_user)])


@router.get("/audit")
def audit_log(
    claim_id: str | None = None,
    user: str | None = None,
    type: str | None = Query(None, description="action prefix, e.g. alert or setting"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    session=Depends(get_session),
):
    q = session.query(AuditLog)
    if claim_id:
        q = q.filter(AuditLog.claim_id == claim_id)
    if user:
        q = q.filter(AuditLog.user == user)
    if type:
        q = q.filter(AuditLog.action.like(f"{type}%"))
    total = q.count()
    rows = (
        q.order_by(AuditLog.ts.desc(), AuditLog.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    items = [
        {
            "id": r.id,
            "ts": r.ts,
            "user": r.user,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "claim_id": r.claim_id,
            "before": r.before,
            "after": r.after,
            "detail": r.detail,
        }
        for r in rows
    ]
    return {"items": items, "total": total, "page": page, "page_size": page_size}
