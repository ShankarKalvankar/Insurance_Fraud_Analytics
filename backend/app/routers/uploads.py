"""Upload endpoints: batch (CSV/XLSX) and single claim (form + documents), history, per-claim results, template, files.

All routes need the analyst login. Limits are enforced three times: the body-size middleware (main.py), the per-file
checks here, and the content checks in upload_validation.
"""

import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import func, select

from ..config import ROOT
from ..deps import current_user, get_duck, get_session
from ..models_sql import Upload
from ..services import settings_service as st
from ..services import upload_service as US
from ..services import upload_validation as V

router = APIRouter(prefix="/uploads", tags=["uploads"], dependencies=[Depends(current_user)])

SAMPLES = {
    "valid": (
        "upload_sample_claims.csv",
        "A few claims built from the live arrivals (new ids, dates moved forward)",
    ),
    "errors": (
        "upload_sample_with_errors.csv",
        "The same file with deliberate mistakes, to try row-level errors",
    ),
}


async def _read(f: UploadFile, limit: int) -> bytes:
    data = await f.read(limit + 1)  # never read more than the limit allows
    if len(data) > limit:
        raise V.UploadRejected(
            413, f"'{V.display_name(f.filename)}' is larger than the {limit // 2**20} MB limit"
        )
    return data


def _reject(e: V.UploadRejected) -> HTTPException:
    return HTTPException(e.status, e.message)


@router.get("/schema")
def schema(con=Depends(get_duck)):
    return US.schema_info(con)


@router.get("/template")
def template(format: str = Query("csv", pattern="^(csv|xlsx)$")):
    if format == "xlsx":
        body = V.template_xlsx()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        body, mime = V.template_csv(), "text/csv"
    return Response(
        body,
        media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="claims_upload_template.{format}"'},
    )


@router.get("/sample")
def sample(kind: str = Query("valid", pattern="^(valid|errors)$")):
    name, _ = SAMPLES[kind]
    p = ROOT / "samples" / name
    if not p.is_file():
        raise HTTPException(
            404, "The sample file is missing. Run: .venv/bin/python backend/scripts/make_upload_sample.py"
        )
    return FileResponse(p, media_type="text/csv", filename=name)


@router.post("/batch", status_code=202)
async def create_batch(
    request: Request, con=Depends(get_duck), session=Depends(get_session), user=Depends(current_user)
):
    form = await request.form(max_files=1, max_fields=5)
    f = form.get("file")
    if f is None or not hasattr(f, "read"):
        raise HTTPException(422, "Send the spreadsheet in a form field named 'file'")
    try:
        data = await _read(f, V.MAX_SPREADSHEET_BYTES)
        out = US.ingest_batch(session, user, f.filename or "upload", data, con)
    except V.UploadRejected as e:
        raise _reject(e) from e
    up = session.get(Upload, out["upload_id"])
    return US.upload_dict(session, st.effective(session), up)


@router.post("/claims", status_code=202)
async def create_single(
    request: Request, con=Depends(get_duck), session=Depends(get_session), user=Depends(current_user)
):
    form = await request.form(max_files=V.MAX_DOCS_PER_CLAIM + 1, max_fields=60)
    fields = {c.name: form.get(c.name) for c in V.COLUMNS if isinstance(form.get(c.name), str)}
    files = [f for f in form.getlist("documents") if hasattr(f, "read") and f.filename]
    types = [t for t in form.getlist("doc_types") if isinstance(t, str)]
    try:
        if len(files) > V.MAX_DOCS_PER_CLAIM:
            raise V.UploadRejected(422, f"At most {V.MAX_DOCS_PER_CLAIM} documents per claim")
        docs = [
            (f.filename, await _read(f, V.MAX_DOCUMENT_BYTES), types[i] if i < len(types) else "Other")
            for i, f in enumerate(files)
        ]
        out = US.ingest_single(session, user, fields, docs, con)
    except V.UploadRejected as e:
        raise _reject(e) from e
    except ValueError as e:  # field errors: [{row, column, reason}]
        try:
            errs = json.loads(str(e))
        except json.JSONDecodeError:
            raise HTTPException(422, str(e)) from e
        msg = "Fix " + "; ".join(f"{x['column']}: {x['reason']}" for x in errs[:6])
        return JSONResponse(status_code=422, content={"detail": msg, "errors": errs})
    up = session.get(Upload, out["upload_id"])
    return {**US.upload_dict(session, st.effective(session), up), "claim_id": out["claim_id"]}


@router.get("")
def list_uploads(
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100), session=Depends(get_session)
):
    eff = st.effective(session)
    total = session.scalar(select(func.count()).select_from(Upload))
    ups = session.scalars(
        select(Upload).order_by(Upload.created_at.desc()).limit(page_size).offset((page - 1) * page_size)
    )
    ups = list(ups)
    counts = US.counts_for(session, eff, [u.upload_id for u in ups])
    items = [US.upload_dict(session, eff, u, counts[u.upload_id]) for u in ups]
    for i in items:
        i.pop("errors")  # the list stays small; the detail has them
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def _upload(session, upload_id: str) -> Upload:
    up = session.get(Upload, upload_id)
    if not up:
        raise HTTPException(404, "Upload not found")
    return up


@router.get("/{upload_id}")
def upload_detail(upload_id: str, session=Depends(get_session)):
    return US.upload_dict(session, st.effective(session), _upload(session, upload_id))


SORTS = {"hybrid_score", "claim_amount", "row_number", "claim_id", "risk_band"}


@router.get("/{upload_id}/summary")
def upload_summary(upload_id: str, session=Depends(get_session)):
    """Plain summary of one upload: counts by band, the most common reasons, the top claims. No LLM."""
    return US.upload_summary(session, st.effective(session), _upload(session, upload_id))


@router.get("/{upload_id}/claims")
def upload_claims(
    upload_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    sort: str = "hybrid_score",
    order: str = "desc",
    risk_band: str | None = None,
    session=Depends(get_session),
):
    _upload(session, upload_id)
    if sort not in SORTS:
        raise HTTPException(422, f"cannot sort by {sort}")
    rows, total = US.list_claims(
        session,
        st.effective(session),
        upload_id,
        set(risk_band.split(",")) if risk_band else None,
        sort,
        order,
        page,
        page_size,
    )
    return {
        "items": rows,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": -(-total // page_size),
    }


@router.delete("/{upload_id}")
def delete_upload(upload_id: str, session=Depends(get_session), user=Depends(current_user)):
    """Remove an upload and everything stored for it (claims, documents, files, agent runs). Decisions block it."""
    try:
        return US.delete_upload(session, user, upload_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/{upload_id}/export")
def export(upload_id: str, session=Depends(get_session)):
    """Results as CSV. Text cells that start with = + - @ are neutralised so a spreadsheet cannot run them."""
    up = _upload(session, upload_id)
    header, rows = US.export_rows(session, st.effective(session), up)
    return Response(
        V.export_csv(header, rows),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{upload_id}_results_{date.today()}.csv"'},
    )


@router.get("/{upload_id}/rejected")
def rejected(upload_id: str, session=Depends(get_session)):
    """The rows that were refused, as typed, with the reasons: fix them and upload this file again."""
    up = _upload(session, upload_id)
    return Response(
        V.rejected_csv(up.rejected_rows or [], up.errors or []),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{upload_id}_rejected_rows.csv"'},
    )


@router.post("/claims/{claim_id}/documents", status_code=201)
async def add_documents(
    claim_id: str, request: Request, session=Depends(get_session), user=Depends(current_user)
):
    form = await request.form(max_files=V.MAX_DOCS_PER_CLAIM + 1, max_fields=20)
    files = [f for f in form.getlist("documents") if hasattr(f, "read") and f.filename]
    types = [t for t in form.getlist("doc_types") if isinstance(t, str)]
    if not files:
        raise HTTPException(422, "Send at least one file in the 'documents' field")
    try:
        docs = [
            (f.filename, await _read(f, V.MAX_DOCUMENT_BYTES), types[i] if i < len(types) else "Other")
            for i, f in enumerate(files)
        ]
        added = US.add_documents(session, user, claim_id, docs)
    except V.UploadRejected as e:
        raise _reject(e) from e
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    return {"claim_id": claim_id, "added": [d.document_id for d in added]}


@router.get("/documents/{document_id}/file")
def document_file(document_id: str):
    r = US.resolve_file(document_id)
    if not r:
        raise HTTPException(404, "Document not found")
    path, mime = r
    return FileResponse(
        path,
        media_type=mime,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )
