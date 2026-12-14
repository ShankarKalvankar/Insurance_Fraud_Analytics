from sqlalchemy.orm import Session

from ..models_sql import AuditLog


def audit(
    session: Session,
    user: str,
    action: str,
    entity_type: str,
    entity_id=None,
    claim_id=None,
    before=None,
    after=None,
    detail=None,
):
    """Write one audit row (who, what, when, before/after) and commit it."""
    session.add(
        AuditLog(
            user=user,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            claim_id=claim_id,
            before=before,
            after=after,
            detail=detail,
        )
    )
    session.commit()
