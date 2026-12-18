from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse

from ..deps import current_user, get_duck, get_session
from ..schemas import Page
from ..services import claims_service as cs
from ..services import docs_service as ds
from ..services import report_service as rs
from ..services import settings_service as st
from ..services import summary_service as ss

router = APIRouter(tags=["claims"], dependencies=[Depends(current_user)])


@router.get("/claims", response_model=Page)
def list_claims(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    sort: str = "submission_date",
    order: str = "desc",
    risk_band: str | None = None,
    status: str | None = None,
    lob: str | None = None,
    hospital_id: str | None = None,
    procedure_code: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = Query(None, max_length=100),
    has_alert: bool | None = None,
    con=Depends(get_duck),
    session=Depends(get_session),
):
    try:
        return cs.list_claims(
            con,
            st.effective(session),
            page,
            page_size,
            sort,
            order,
            risk_band,
            status,
            lob,
            hospital_id,
            procedure_code,
            date_from,
            date_to,
            q,
            has_alert,
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/claims/{claim_id}")
def claim_detail(claim_id: str, con=Depends(get_duck), session=Depends(get_session)):
    d = cs.get_claim_detail(con, st.effective(session), claim_id)
    if not d:
        raise HTTPException(404, "Claim not found")
    return d


@router.get("/claims/{claim_id}/summary")
def claim_summary(claim_id: str, con=Depends(get_duck), session=Depends(get_session)):
    """Plain-language summary (why flagged, what to check next) for any claim; written by the configured LLM (mock by default)."""
    d = cs.get_claim_detail(con, st.effective(session), claim_id)
    if not d:
        raise HTTPException(404, "Claim not found")
    return ss.summarize(d, ds.get_documents(con, claim_id))


@router.get("/claims/{claim_id}/events")
def claim_events(claim_id: str, con=Depends(get_duck), session=Depends(get_session)):
    ev = cs.get_events(con, claim_id)
    if ev is None:
        raise HTTPException(404, "Claim not found")
    sent = rs.timeline_events(session, claim_id)
    return sorted([*ev, *sent], key=lambda e: str(e["event_ts"])) if sent else ev


@router.get("/claims/{claim_id}/documents")
def claim_documents(claim_id: str, con=Depends(get_duck)):
    d = ds.get_documents(con, claim_id)
    if d is None:
        raise HTTPException(404, "Claim not found")
    return d


@router.get("/documents/{document_id}/file")
def document_file(document_id: str, con=Depends(get_duck)):
    r = ds.resolve_file(con, document_id)
    if not r:
        raise HTTPException(404, "Document not found")
    path, mime = r
    return FileResponse(
        path,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )
