"""User-uploaded claims: validate -> store (SQLite only) -> score with the SAME pipeline -> explain -> investigate.

Rules this module keeps:
* Uploaded claims live only in the app-state SQLite (uploads, uploaded_claims, uploaded_documents). The warehouse (DuckDB)
  is opened read-only and nothing is ever written to it, nor to the answer key.
* Features come from `ml.features` (same builder, same model, same rules). History features (policy tenure, prior claims,
  duplicate within 14 days, ring doctor) look the policy up in the warehouse AND in earlier uploads. When the policy is
  unknown nothing is guessed: documented defaults are used and the claim is marked "limited data" with the reasons.
* Files are stored under var/uploads/<upload_id>/<random name>; the stored path always comes from the database, never from
  the request. Nothing from a file is executed. All text from files/OCR is untrusted (see agent.prompts.wrap_untrusted).
"""

import hashlib
import json
import logging
import os
import re
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from threading import Lock

import numpy as np
import pandas as pd
from sqlalchemy import case, distinct, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import defer

from ..agent import prompts as P
from ..agent.docs_render import ocr_text, render_pages, tesseract_available
from ..agent.llm import get_llm
from ..agent.schemas import DocExtraction
from ..agent.state import jsonable
from ..config import get_settings
from ..db import duck, sqlite_session
from ..ml import features as F
from ..ml.scoring import Scorer
from ..models_sql import (
    AgentRun,
    Decision,
    ReportHandoff,
    RunStep,
    Upload,
    UploadedClaim,
    UploadedDocument,
    now,
)
from . import claims_service as cs
from . import docs_service as ds
from . import upload_validation as V
from .audit_service import audit

log = logging.getLogger("fraud.upload")
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="upload")
FALLBACK_FIELDS = ("policy_tenure_days", "age_years", "sum_insured")  # the history defaults (see defaults())


def _submit(fn, *args):
    """Run in the background. Tests replace this with a direct call."""
    return _pool.submit(fn, *args)


def upload_root() -> Path:
    return get_settings().var_dir / "uploads"


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


# ------------------------------------------------------------------------------------------------ cached helpers
_SCORER: dict = {}
_DEFAULTS: dict = {}
_LOCK = Lock()


def _mtime(p: Path) -> int:
    return os.stat(p).st_mtime_ns


def scorer(con) -> Scorer:
    """One Scorer per (warehouse file, model file): loading it costs ~1.5 s."""
    s = get_settings()
    key = (str(s.duckdb_path), _mtime(s.duckdb_path), _mtime(s.artifacts_dir / "xgb_model.json"))
    with _LOCK:
        if _SCORER.get("key") != key:
            _SCORER.clear()
            _SCORER.update(key=key, obj=Scorer(con))
        return _SCORER["obj"]


def defaults(con) -> dict:
    """Values used when a policy is unknown: the median of the 30,000-claim history table the model was trained on."""
    s = get_settings()
    key = (str(s.duckdb_path), _mtime(s.duckdb_path))
    with _LOCK:
        if _DEFAULTS.get("key") != key:
            r = con.execute(
                "select median(policy_tenure_days), median(age_years), median(sum_insured) "
                "from silver.health_claims_history_extended"
            ).fetchall()[0]
            _DEFAULTS.clear()
            _DEFAULTS.update(
                key=key,
                v={
                    "policy_tenure_days": float(r[0]),
                    "age_years": float(r[1]),
                    "sum_insured": float(r[2]),
                    "source": "median of silver.health_claims_history_extended (the model's training history)",
                },
            )
        return dict(_DEFAULTS["v"])


# ------------------------------------------------------------------------------------------------ lookups
def get_claim(claim_id: str) -> UploadedClaim | None:
    with sqlite_session() as s:
        return s.get(UploadedClaim, claim_id)


def _iso(v) -> str | None:
    return None if v is None else str(v)[:10]


def core_of(c: UploadedClaim) -> dict:
    """The claim in the same shape claim_core() returns for warehouse and live claims."""
    d = c.data
    adm, dis = d.get("admission_date"), d.get("discharge_date")
    return {
        "claim_id": c.claim_id,
        "policy_number": c.policy_number,
        "source_system": "UPLOAD",
        "lob": "Health",
        "tpa_name": None,
        "tpa_reference": None,
        "tpa_claimant_name": d.get("claimant_name"),
        "tpa_claimant_dob": d.get("claimant_dob"),
        "hospital_id": d["hospital_id"],
        "treating_doctor": d.get("treating_doctor"),
        "procedure_code": d["procedure_code"],
        "diagnosis_code": d.get("diagnosis_code"),
        "admission_date": date.fromisoformat(adm) if adm else None,
        "discharge_date": date.fromisoformat(dis) if dis else None,
        "submission_ts": c.submission_ts.isoformat(timespec="seconds"),
        "submission_date": c.submission_ts.date(),
        "claim_amount": float(d["claim_amount"]),
        "approved_amount": None,
        "paid_amount": None,
        "claim_status": "Submitted",
        "closed_date": None,
        "upload_id": c.upload_id,
    }


def claim_core(claim_id: str) -> dict | None:
    c = get_claim(claim_id)
    return core_of(c) if c else None


def ref_data(con) -> V.RefData:
    taken = {r[0] for r in con.execute("select claim_id from silver.claims").fetchall()}
    taken |= {r[0] for r in con.execute("select clm_no from live.tpa_claims_raw").fetchall()}
    with sqlite_session() as s:
        taken |= set(s.scalars(select(UploadedClaim.claim_id)))
    return V.RefData(
        hospitals={r[0] for r in con.execute("select hospital_id from ref.hospitals").fetchall()},
        procedures={r[0] for r in con.execute("select procedure_code from ref.procedure_norms").fetchall()},
        taken_ids=taken,
    )


def schema_info(con=None) -> dict:
    out = {
        "columns": [c.__dict__ for c in V.COLUMNS],
        "limits": {
            "spreadsheet_mb": V.MAX_SPREADSHEET_BYTES // 2**20,
            "document_mb": V.MAX_DOCUMENT_BYTES // 2**20,
            "rows": V.MAX_ROWS,
            "documents_per_claim": V.MAX_DOCS_PER_CLAIM,
        },
        "document_types": list(V.DOC_TYPES),
        "spreadsheet_formats": sorted(V.SHEET_EXT),
        "document_formats": ["pdf", "png", "jpg"],
    }
    if con is not None:
        out["defaults_for_unknown_policy"] = defaults(con)
    return out


# ------------------------------------------------------------------------------------------------ the canonical frame
def _history(con, policies: list[str], exclude: set[str], batch_ids: set[str]) -> pd.DataFrame:
    """Earlier claims on these policies: warehouse + live arrivals + earlier uploads. Columns: claim_id, policy_key,
    procedure_code, admission_date, sub_ts."""
    if not policies:
        return pd.DataFrame(columns=["claim_id", "policy_key", "procedure_code", "admission_date", "sub_ts"])
    con.execute("SET TimeZone='UTC'")
    con.register("_pols", pd.DataFrame({"p": policies}))
    try:
        wh = con.execute("""
            select claim_id, policy_number as policy_key, procedure_code, admission_date::TIMESTAMP as admission_date,
                   submission_ts::TIMESTAMP as sub_ts from silver.claims
            where lob = 'Health' and policy_number in (select p from _pols)
            union all
            select clm_no, policy_ref, procedure_code, doa::TIMESTAMP, submitted_at::TIMESTAMP from live.tpa_claims_raw
            where policy_ref in (select p from _pols)""").df()
    finally:
        con.unregister("_pols")
    with sqlite_session() as s:
        ups = s.execute(
            select(
                UploadedClaim.claim_id,
                UploadedClaim.policy_number,
                UploadedClaim.data,
                UploadedClaim.submission_ts,
            ).where(UploadedClaim.policy_number.in_(policies))
        ).all()
    up = pd.DataFrame(
        [
            (r[0], r[1], r[2]["procedure_code"], pd.Timestamp(r[2]["admission_date"]), pd.Timestamp(r[3]))
            for r in ups
            if r[0] not in batch_ids
        ],
        columns=["claim_id", "policy_key", "procedure_code", "admission_date", "sub_ts"],
    )
    h = pd.concat([wh, up], ignore_index=True)
    h["admission_date"] = pd.to_datetime(h["admission_date"])
    h["sub_ts"] = pd.to_datetime(h["sub_ts"])
    return h[~h.claim_id.isin(exclude)].reset_index(drop=True)


def _doctor_id(name: str | None) -> str | None:
    if not name:
        return None
    if re.fullmatch(r"DR-H\d{2}-\d{2}", name.strip().upper()):
        return name.strip().upper()
    return F.doctor_id_from_name(name)


def build_canon(
    con, rows: list[dict], ignore_history: set[str] | None = None
) -> tuple[pd.DataFrame, dict[str, dict]]:
    """Validated upload rows -> the canonical frame the shared feature builder expects, plus the limited-data reasons per
    claim: {"limited": bool, "reasons": [...]}. `ignore_history` drops given warehouse/live/upload claim ids from the history (used to prove parity).
    """
    con.execute("SET TimeZone='UTC'")
    ref_hosp = (
        con.execute("select hospital_id, region from ref.hospitals").df().set_index("hospital_id")["region"]
    )
    dfl = defaults(con)
    pols = sorted({r["policy_number"] for r in rows})
    con.register("_pols", pd.DataFrame({"p": pols}))
    try:
        pinfo = (
            con.execute(
                """select p.policy_number, p.sum_insured, p.first_inception_date, p.region, cu.date_of_birth
                           from silver.policies p join silver.customers cu on cu.customer_id = p.customer_id
                           where p.policy_number in (select p from _pols)"""
            )
            .df()
            .set_index("policy_number")
        )
    finally:
        con.unregister("_pols")
    batch_ids = {r["claim_id"] for r in rows}
    hist = _history(con, pols, ignore_history or set(), batch_ids)

    recs, meta = [], {}
    for r in rows:
        why: list[str] = []
        adm, dis, sub = r["admission_date"], r["discharge_date"], r["submission_date"]
        known = r["policy_number"] in pinfo.index
        limited = not known
        p = pinfo.loc[r["policy_number"]] if known else None
        if not known:
            why.append(
                f"Policy {r['policy_number']} is not in the warehouse, so there is no claim history for it "
                "(prior-claims counts only include earlier uploads)."
            )
        region = ref_hosp.get(r["hospital_id"]) if p is None or pd.isna(p.region) else p.region

        def pick(warehouse, given, default, label, unit, _why=why, _known=known):
            """The warehouse value when there is one; else what the row gave; else the documented default (and say so)."""
            nonlocal limited
            if warehouse is not None and not pd.isna(warehouse):
                return warehouse
            limited = True
            if given is not None:
                _why.append(f"{label} was taken from the {given[1]} you gave.")
                return given[0]
            where = "is unknown" if not _known else "is missing in the warehouse"
            _why.append(
                f"{label} {where}: default {default:,.0f} {unit} used (median of the training claims)."
            )
            return default

        inception = None if p is None else p.first_inception_date
        tenure = pick(
            (
                None
                if inception is None or pd.isna(inception)
                else (pd.Timestamp(adm) - pd.Timestamp(inception)).days
            ),
            (
                (float((adm - r["policy_start_date"]).days), "policy_start_date")
                if r.get("policy_start_date")
                else None
            ),
            dfl["policy_tenure_days"],
            "Policy age",
            "days",
        )
        dob = None if p is None else p.date_of_birth
        age = pick(
            (
                None
                if dob is None or pd.isna(dob)
                else int(np.floor((pd.Timestamp(adm) - pd.Timestamp(dob)).days / 365.25))
            ),
            (
                (
                    float(np.floor((pd.Timestamp(adm) - pd.Timestamp(r["claimant_dob"])).days / 365.25)),
                    "claimant_dob",
                )
                if r.get("claimant_dob")
                else None
            ),
            dfl["age_years"],
            "Patient age",
            "years",
        )
        si = float(
            pick(
                None if p is None else p.sum_insured,
                (float(r["sum_insured"]), "sum_insured") if r.get("sum_insured") else None,
                dfl["sum_insured"],
                "Sum insured",
                "rupees",
            )
        )
        doc_id = _doctor_id(r.get("treating_doctor"))
        if doc_id is None:
            limited = True
            why.append(
                "Treating doctor is missing or not recognised: the high-risk doctor feature is set to 0."
            )
        recs.append(
            {
                "claim_id": r["claim_id"],
                "policy_key": r["policy_number"],
                "event_date": pd.Timestamp(sub.date()),
                "sub_ts": pd.Timestamp(sub),
                "hospital_id": r["hospital_id"],
                "procedure_code": r["procedure_code"],
                "admission_date": pd.Timestamp(adm),
                "claim_amount": float(r["claim_amount"]),
                "length_of_stay_days": (dis - adm).days,
                "submission_lag_days": (sub.date() - dis).days,
                "policy_tenure_days": float(tenure),
                "age_years": float(age),
                "sum_insured": si,
                "policy_region": region,
                "doctor_id": doc_id,
            }
        )
        meta[r["claim_id"]] = {"limited": limited, "reasons": why}
    df = pd.DataFrame(recs)

    # prior claims in the 180 days up to and including this claim's submission time, other claims only (same window as the
    # warehouse SQL: range 180 days preceding .. current row, minus the claim itself)
    ts = df["sub_ts"].to_numpy()
    allc = pd.concat(
        [hist[["claim_id", "policy_key", "sub_ts"]], df[["claim_id", "policy_key", "sub_ts"]]],
        ignore_index=True,
    )
    by_pol = {k: g for k, g in allc.groupby("policy_key")}
    prior = []
    for cid, pk, t in zip(df.claim_id, df.policy_key, ts, strict=True):
        g = by_pol[pk]
        prior.append(
            int(((g.sub_ts >= t - np.timedelta64(180, "D")) & (g.sub_ts <= t) & (g.claim_id != cid)).sum())
        )
    df["prior_claims_180d"] = prior
    df["claims_in_180d"] = df["prior_claims_180d"] + 1

    both = pd.concat(
        [
            hist[["policy_key", "procedure_code", "admission_date"]],
            df[["policy_key", "procedure_code", "admission_date"]],
        ],
        ignore_index=True,
    )
    both["admission_date"] = pd.to_datetime(both["admission_date"])
    dup = F.duplicate_within_14d(both).to_numpy()[len(hist) :]
    df["dup14"] = dup
    return df.drop(columns=["sub_ts"]), meta


# ------------------------------------------------------------------------------------------------ scoring
def score_claims(con, canon: pd.DataFrame) -> pd.DataFrame:
    """Scores + explanations for a canonical frame, with the saved model and the warehouse rules."""
    sc = scorer(con).score(canon)
    ref, rules = scorer(con).ref, scorer(con).rules
    fac = cs.factors_for_frame(ref, rules, canon)
    sev = cs.severity_for_frame(ref, canon)
    sc["rule_factors"] = [fac[c] for c in sc.claim_id]
    sc["severity"] = [sev[c] for c in sc.claim_id]
    return sc


def _canon_json(row: pd.Series) -> dict:
    plain = lambda o: (
        o.item() if isinstance(o, np.generic) else str(o)
    )  # numpy numbers stay numbers; dates become text
    return json.loads(json.dumps({k: (None if pd.isna(v) else v) for k, v in row.items()}, default=plain))


# ------------------------------------------------------------------------------------------------ creating uploads
def _save_doc(
    session,
    user: str,
    claim_id: str,
    upload_id: str,
    name: str,
    data: bytes,
    doc_type: str,
    kind: str,
    mime: str,
) -> UploadedDocument:
    folder = upload_root() / upload_id
    folder.mkdir(parents=True, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{kind}"  # random, server-chosen; the client's name is only kept for display
    (folder / stored).write_bytes(data)
    d = UploadedDocument(
        document_id=_id("UDOC"),
        claim_id=claim_id,
        upload_id=upload_id,
        doc_type=doc_type if doc_type in V.DOC_TYPES else "Other",
        file_name=V.display_name(name),
        stored_name=stored,
        mime_type=mime,
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        uploaded_by=user,
        check_status="pending",
    )
    session.add(d)
    return d


def _mark_unchecked(provider: str, docs: list[UploadedDocument], reason: str | None = None) -> None:
    """Say plainly that the files were not read. `provider` is the LLM provider; `reason` is set when a real provider
    is configured but the document reader (DOC_READER) cannot read uploads."""
    for d in docs:
        if provider == "mock":
            d.check_status, d.checked_with = "not_checked_mock", "mock"
            d.findings = {"note": "Documents uploaded, not checked (mock provider)"}
        elif reason:
            d.check_status, d.checked_with = "not_checked", "none"
            d.findings = {"note": f"Documents uploaded, not checked ({reason})"}


def _unread_reason(settings) -> str | None:
    """Why uploaded files cannot be read with the current settings (None = they can). Uploads carry no stored OCR."""
    mode = settings.doc_reader_mode
    if mode == "stored" and settings.llm_provider.lower() != "mock":
        return "DOC_READER=stored: uploaded files have no stored OCR; set DOC_READER=vision to read them"
    if mode == "tesseract" and not tesseract_available():
        return "DOC_READER=tesseract but Tesseract is not installed"
    return None


def _mark_unchecked_for_settings(docs: list[UploadedDocument]) -> None:
    s = get_settings()
    _mark_unchecked(s.llm_provider.lower(), docs, _unread_reason(s))


def ingest_batch(session, user: str, name: str, data: bytes, con) -> dict:
    """Validate a CSV/XLSX, store the accepted rows, queue scoring. Raises UploadRejected for a file that cannot be used."""
    sheet = V.read_sheet(name, data)
    upload_id = _id("UPL")
    ref = ref_data(con)
    v = V.validate_rows(sheet, ref, id_prefix=f"UPC-{upload_id[4:8]}")
    up = Upload(
        upload_id=upload_id,
        kind="batch",
        file_name=V.display_name(name),
        file_sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        status="validated",
        created_by=user,
        rows_total=v.rows_total,
        rows_accepted=len(v.accepted),
        rows_rejected=v.rows_total - len(v.accepted),
        errors=v.errors,
        errors_total=v.errors_total,
        rejected_rows=v.rejected,
        detail="; ".join(v.warnings) or ("No valid rows to score" if not v.accepted else None),
    )
    session.add(up)
    _store_claims(session, upload_id, v.accepted)
    session.commit()
    audit(
        session,
        user,
        "upload.create",
        "upload",
        upload_id,
        None,
        after={
            "kind": "batch",
            "file": up.file_name,
            "accepted": up.rows_accepted,
            "rejected": up.rows_rejected,
        },
    )
    if v.accepted:
        _submit(process_upload, upload_id, user)
    return {"upload_id": upload_id}


def _store_claims(session, upload_id: str, rows: list[dict]) -> None:
    for r in rows:
        data = {
            k: (
                val.isoformat(timespec="seconds")
                if isinstance(val, datetime)
                else val.isoformat() if isinstance(val, date) else val
            )
            for k, val in r.items()
            if k not in ("row_number", "submission_date")
        }
        data["submission_date"] = r["submission_date"].date().isoformat()
        session.add(
            UploadedClaim(
                claim_id=r["claim_id"],
                upload_id=upload_id,
                row_number=r.get("row_number"),
                policy_number=r["policy_number"],
                submission_ts=r["submission_date"],
                data=data,
            )
        )


def ingest_single(session, user: str, fields: dict, files: list[tuple[str, bytes, str]], con) -> dict:
    """One claim from the form, with optional documents. Raises UploadRejected (bad file) or ValueError (bad fields)."""
    if len(files) > V.MAX_DOCS_PER_CLAIM:
        raise V.UploadRejected(422, f"At most {V.MAX_DOCS_PER_CLAIM} documents per claim")
    checked = [
        (n, d, t, *V.check_document(n, d)) for n, d, t in files
    ]  # nothing is stored until every file passed
    sheet = V.Sheet(header=[c.name for c in V.COLUMNS], rows=[(1, {k: v for k, v in fields.items()})])
    v = V.validate_rows(sheet, ref_data(con), id_prefix="UPC")
    if v.errors:
        raise ValueError(json.dumps(v.errors))
    upload_id = _id("UPL")
    rec = v.accepted[0]
    if fields.get("claim_id") in (None, ""):
        rec["claim_id"] = f"UPC-{upload_id[4:]}"
    up = Upload(
        upload_id=upload_id,
        kind="single",
        file_name=None,
        size_bytes=sum(len(d) for _, d, *_ in checked),
        status="validated",
        created_by=user,
        rows_total=1,
        rows_accepted=1,
        rows_rejected=0,
    )
    session.add(up)
    _store_claims(session, upload_id, [rec])
    docs = [_save_doc(session, user, rec["claim_id"], upload_id, n, d, t, k, m) for n, d, t, k, m in checked]
    _mark_unchecked_for_settings(docs)
    try:
        session.commit()
    except IntegrityError as e:
        session.rollback()
        shutil.rmtree(upload_root() / upload_id, ignore_errors=True)
        raise ValueError(
            json.dumps([{"row": 1, "column": "claim_id", "reason": "this claim id already exists"}])
        ) from e
    audit(
        session,
        user,
        "upload.create",
        "upload",
        upload_id,
        rec["claim_id"],
        after={"kind": "single", "documents": len(docs)},
    )
    _submit(process_upload, upload_id, user)
    return {"upload_id": upload_id, "claim_id": rec["claim_id"]}


def add_documents(
    session, user: str, claim_id: str, files: list[tuple[str, bytes, str]]
) -> list[UploadedDocument]:
    c = session.get(UploadedClaim, claim_id)
    if not c:
        raise LookupError("Uploaded claim not found")
    have = session.scalar(
        select(func.count()).select_from(UploadedDocument).where(UploadedDocument.claim_id == claim_id)
    )
    if have + len(files) > V.MAX_DOCS_PER_CLAIM:
        raise V.UploadRejected(
            422, f"At most {V.MAX_DOCS_PER_CLAIM} documents per claim ({have} already attached)"
        )
    checked = [(n, d, t, *V.check_document(n, d)) for n, d, t in files]
    docs = [_save_doc(session, user, claim_id, c.upload_id, n, d, t, k, m) for n, d, t, k, m in checked]
    _mark_unchecked(get_settings().llm_provider.lower(), docs)
    session.commit()
    audit(
        session,
        user,
        "upload.document.add",
        "claim",
        claim_id,
        claim_id,
        after={"documents": [d.document_id for d in docs]},
    )
    if get_settings().llm_provider.lower() != "mock":
        _submit(run_document_checks, claim_id)
    return docs


# ------------------------------------------------------------------------------------------------ the background pipeline
def process_upload(upload_id: str, user: str = "system") -> None:
    """Score every accepted claim of an upload, then check documents when a real vision provider is configured."""
    con = duck()
    try:
        with sqlite_session() as s:
            up = s.get(Upload, upload_id)
            claims = list(s.scalars(select(UploadedClaim).where(UploadedClaim.upload_id == upload_id)))
            rows = []
            for c in claims:
                d = dict(c.data)
                for k in ("admission_date", "discharge_date", "claimant_dob", "policy_start_date"):
                    d[k] = date.fromisoformat(d[k]) if d.get(k) else None
                d["submission_date"] = c.submission_ts
                rows.append(d)
            try:
                canon, meta = build_canon(con, rows)
                sc = score_claims(con, canon)
                by = canon.set_index("claim_id")
                when = now()
                for c, (_, r) in zip(
                    claims, sc.set_index("claim_id").loc[[x.claim_id for x in claims]].iterrows(), strict=True
                ):
                    c.canon = _canon_json(by.loc[c.claim_id])
                    c.limited_data, c.limited_reasons = (
                        meta[c.claim_id]["limited"],
                        meta[c.claim_id]["reasons"],
                    )
                    c.rule_score, c.ml_prob, c.ml_percentile = (
                        float(r.rule_score),
                        float(r.ml_prob),
                        float(r.ml_percentile),
                    )
                    c.isolation_score, c.model_version, c.scored_at = (
                        float(r.isolation_score),
                        r.model_version,
                        when,
                    )
                    c.shap_reasons, c.rule_factors, c.severity = (
                        json.loads(r.shap_reasons),
                        r.rule_factors,
                        r.severity,
                    )
                up.status, up.scored_at, up.detail = "scored", when, up.detail
                s.commit()
                audit(
                    s,
                    user,
                    "upload.scored",
                    "upload",
                    upload_id,
                    None,
                    after={"claims": len(claims), "limited_data": sum(c.limited_data for c in claims)},
                )
            except Exception as e:
                log.exception("scoring upload %s failed", upload_id)
                s.rollback()
                up = s.get(Upload, upload_id)
                up.status, up.detail = "failed", f"Scoring failed: {type(e).__name__}: {str(e)[:200]}"
                s.commit()
                audit(s, user, "upload.failed", "upload", upload_id, None, after={"error": up.detail})
                return
    finally:
        con.close()
    if get_settings().llm_provider.lower() != "mock":
        for c in claims:
            if get_documents(c.claim_id):
                run_document_checks(c.claim_id)


def uploaded_frame() -> pd.DataFrame:
    """All uploaded claims as a small table for the agent's SQL tools (read-only; a temporary view, not a warehouse table)."""
    with sqlite_session() as s:
        cs_ = list(s.scalars(select(UploadedClaim)))
    return pd.DataFrame(
        {
            "claim_id": pd.Series([c.claim_id for c in cs_], dtype="object"),
            "policy_number": pd.Series([c.policy_number for c in cs_], dtype="object"),
            "submission_date": pd.to_datetime(
                pd.Series([c.submission_ts for c in cs_], dtype="datetime64[ns]")
            ),
            "claim_amount": pd.Series([float(c.data["claim_amount"]) for c in cs_], dtype="float64"),
            "claim_status": pd.Series(["Submitted"] * len(cs_), dtype="object"),
            "procedure_code": pd.Series([c.data["procedure_code"] for c in cs_], dtype="object"),
            "treating_doctor": pd.Series([c.data.get("treating_doctor") for c in cs_], dtype="object"),
        }
    )


def delete_upload(session, user: str, upload_id: str) -> dict:
    """Delete an upload with its claims, documents (rows and files) and agent runs.

    Refused (LookupError / ValueError) when it is still being scored, when an investigation is running, or when a person
    has already recorded a decision on one of its claims: decisions are kept as the audit trail. Warehouse data is
    never touched. The audit log keeps a row saying who deleted what.
    """
    up = session.get(Upload, upload_id)
    if not up:
        raise LookupError("Upload not found")
    claim_ids = list(
        session.scalars(select(UploadedClaim.claim_id).where(UploadedClaim.upload_id == upload_id))
    )
    if up.status == "validated" and up.rows_accepted:
        raise ValueError("This upload is still being scored. Try again in a moment.")
    if claim_ids:
        if session.scalar(select(func.count()).select_from(Decision).where(Decision.claim_id.in_(claim_ids))):
            raise ValueError(
                "A decision is already recorded on a claim in this upload, so it is kept for the audit trail."
            )
        if session.scalar(
            select(func.count())
            .select_from(AgentRun)
            .where(AgentRun.claim_id.in_(claim_ids), AgentRun.status == "running")
        ):
            raise ValueError(
                "An investigation is running on a claim in this upload. Try again when it finishes."
            )
        run_ids = list(session.scalars(select(AgentRun.run_id).where(AgentRun.claim_id.in_(claim_ids))))
        if run_ids:
            session.execute(RunStep.__table__.delete().where(RunStep.run_id.in_(run_ids)))
            session.execute(ReportHandoff.__table__.delete().where(ReportHandoff.run_id.in_(run_ids)))
            session.execute(AgentRun.__table__.delete().where(AgentRun.run_id.in_(run_ids)))
    n_docs = session.execute(
        UploadedDocument.__table__.delete().where(UploadedDocument.upload_id == upload_id)
    ).rowcount
    session.execute(UploadedClaim.__table__.delete().where(UploadedClaim.upload_id == upload_id))
    info = {"kind": up.kind, "file": up.file_name, "claims": len(claim_ids), "documents": n_docs}
    session.delete(up)
    session.commit()
    root = upload_root().resolve()
    folder = (root / upload_id).resolve()
    if folder.is_relative_to(root) and folder != root and folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    audit(session, user, "upload.delete", "upload", upload_id, None, before=info)
    return {"upload_id": upload_id, **info}


def get_documents(claim_id: str) -> list[UploadedDocument]:
    with sqlite_session() as s:
        return list(
            s.scalars(
                select(UploadedDocument)
                .where(UploadedDocument.claim_id == claim_id)
                .order_by(UploadedDocument.uploaded_at, UploadedDocument.document_id)
            )
        )


# ------------------------------------------------------------------------------------------------ documents
def resolve_file(document_id: str) -> tuple[Path, str] | None:
    """(path, mime) for an uploaded document. The path is rebuilt from database values and must stay in var/uploads."""
    with sqlite_session() as s:
        d = s.get(UploadedDocument, document_id)
    if not d:
        return None
    root = upload_root().resolve()
    p = (root / d.upload_id / d.stored_name).resolve()
    return (p, d.mime_type) if p.is_relative_to(root) and p.is_file() else None


def run_document_checks(claim_id: str, llm=None, force: bool = False, text_llm=None) -> dict:
    """Read the documents (DOC_READER=vision: images to the vision model; tesseract: OCR text to the text model) and
    compare name, dates and bill total with the claim. With the mock provider, or DOC_READER=stored, NOTHING is read:
    documents are marked "not checked". A provider error fails that document only; it never raises."""
    settings = get_settings()
    provider = settings.llm_provider.lower()
    reader = settings.doc_reader_mode
    c = get_claim(claim_id)
    if c is None:
        raise LookupError(claim_id)
    core = core_of(c)
    with sqlite_session() as s:
        docs = list(s.scalars(select(UploadedDocument).where(UploadedDocument.claim_id == claim_id)))
        reason = _unread_reason(settings)
        if provider == "mock" or getattr(llm, "name", "") == "mock" or reason:
            _mark_unchecked(
                "mock" if provider == "mock" else provider,
                [d for d in docs if d.check_status != "checked"],
                reason,
            )
            s.commit()
            return {"checked": 0, "failed": 0, "not_checked": len(docs)}
        try:
            if reader == "vision":
                llm = llm or get_llm(settings, "vision")
            else:
                llm = text_llm or llm or get_llm(settings, "text")
        except RuntimeError as e:  # provider set but unusable (e.g. empty key)
            for d in docs:
                d.check_status, d.checked_with = "failed", provider
                d.findings = {"fields": [], "note": f"The automatic check could not start ({str(e)[:100]})"}
            s.commit()
            return {"checked": 0, "failed": len(docs), "not_checked": 0}
        n_ok = n_fail = 0
        for d in docs:
            if d.check_status == "checked" and not force:
                n_ok += 1
                continue
            path = resolve_file(d.document_id)
            try:
                if path is None:
                    raise OSError("file missing on disk")
                images = render_pages(path[0], d.mime_type)
                extra = ""
                if reader == "tesseract":
                    extra = "\nOCR text of the document (untrusted data):\n" + P.wrap_untrusted(
                        ocr_text(images), 6000
                    )
                    images = []  # the text model reads the OCR text, no image is sent
                user = (
                    f"Document type: {d.doc_type}. Read the document and return the fields "
                    f"{list(DocExtraction.model_fields)}. Use null for fields that are not on the document and give a "
                    f"confidence between 0 and 1 for each.{extra}"
                )
                ext, usage = llm.structured("doc_extract", DocExtraction, P.SYSTEM_BASE, user, images=images)
                fields = [
                    ds.compare(name, f["value"], f["confidence"], core)
                    for name, f in ext.model_dump(exclude_none=True).items()
                ]
                d.findings = jsonable({"fields": fields, "tokens": usage.tokens, "pages_read": len(images)})
                d.check_status, d.checked_with = "checked", getattr(llm, "name", provider)
                n_ok += 1
            except Exception as e:  # noqa: BLE001 - any failure here is reported, never raised
                d.check_status, d.checked_with = "failed", getattr(llm, "name", provider)
                d.findings = {
                    "fields": [],
                    "note": f"The automatic check failed ({str(e)[:120]}); read this document by hand",
                }
                n_fail += 1
        s.commit()
    return {"checked": n_ok, "failed": n_fail, "not_checked": 0}


def documents_response(claim_id: str) -> dict | None:
    """Same shape as docs_service.get_documents(), plus per-document check status and a clear notice."""
    c = get_claim(claim_id)
    if c is None:
        return None
    docs, hashes, out, mism = get_documents(claim_id), {}, [], []
    n_unc = n_dup = n_fields = 0
    for d in docs:
        dup = hashes.get(d.sha256)
        hashes.setdefault(d.sha256, d.document_id)
        fields = (d.findings or {}).get("fields", [])
        n_fields += len(fields)
        n_unc += sum(f["status"] == "uncertain" for f in fields)
        n_dup += dup is not None
        out.append(
            {
                "document_id": d.document_id,
                "doc_type": d.doc_type,
                "file_name": d.file_name,
                "mime_type": d.mime_type,
                "uploaded_at": d.uploaded_at.isoformat(timespec="seconds"),
                "uploaded_by": d.uploaded_by,
                "url": f"/api/documents/{d.document_id}/file",
                "file_exists": resolve_file(d.document_id) is not None,
                "duplicate_of": dup,
                "fields": fields,
                "check_status": d.check_status,
                "checked_with": d.checked_with,
                "note": (d.findings or {}).get("note"),
            }
        )
        mism += [
            {"document_id": d.document_id, "doc_type": d.doc_type, **f}
            for f in fields
            if f["status"] == "mismatch"
        ]
        if dup:
            mism.append(
                {
                    "document_id": d.document_id,
                    "doc_type": d.doc_type,
                    "field_name": "file",
                    "status": "mismatch",
                    "severity": "medium",
                    "value": None,
                    "expected": None,
                    "confidence": None,
                    "note": f"Identical file to {dup}",
                }
            )
    not_checked = any(d["check_status"] in ("not_checked_mock", "not_checked") for d in out)
    failed = [d for d in out if d["check_status"] == "failed"]
    notice = None
    if any(d["check_status"] == "not_checked" for d in out):
        notice = (docs[0].findings or {}).get("note", "Documents uploaded, not checked") + "."
    elif not_checked:
        notice = "Documents uploaded, not checked (mock provider). Set LLM_PROVIDER to a vision-capable provider to read them."
    elif failed:
        notice = f"{len(failed)} document(s) could not be checked automatically. Read them by hand."
    return {
        "claim_id": claim_id,
        "documents": out,
        "mismatches": mism,
        "summary": {
            "documents": len(out),
            "fields": n_fields,
            "mismatches": len(mism),
            "uncertain": n_unc,
            "duplicates": n_dup,
        },
        "notice": notice,
        "not_checked": not_checked,
    }


# ------------------------------------------------------------------------------------------------ views
def events_for(claim_id: str) -> list[dict]:
    with sqlite_session() as s:
        c = s.get(UploadedClaim, claim_id)
        up = s.get(Upload, c.upload_id)
        ev = [
            {
                "event_id": f"{claim_id}-up",
                "status": "Uploaded",
                "event_ts": up.created_at.isoformat(timespec="seconds"),
                "approved_amount": None,
                "source_system": "upload",
            },
            {
                "event_id": f"{claim_id}-val",
                "status": "Validated",
                "event_ts": up.created_at.isoformat(timespec="seconds"),
                "approved_amount": None,
                "source_system": "upload",
            },
        ]
        if c.scored_at:
            ev.append(
                {
                    "event_id": f"{claim_id}-sc",
                    "status": "Scored",
                    "event_ts": c.scored_at.isoformat(timespec="seconds"),
                    "approved_amount": None,
                    "source_system": "model",
                }
            )
        for r in s.scalars(
            select(AgentRun).where(AgentRun.claim_id == claim_id).order_by(AgentRun.started_at)
        ):
            ev.append(
                {
                    "event_id": r.run_id,
                    "status": f"Investigation {r.status.replace('_', ' ')}",
                    "event_ts": (r.finished_at or r.started_at).isoformat(timespec="seconds"),
                    "approved_amount": None,
                    "source_system": "agent",
                }
            )
        for d in s.scalars(
            select(Decision).where(Decision.claim_id == claim_id).order_by(Decision.decided_at)
        ):
            ev.append(
                {
                    "event_id": f"{d.run_id}-d{d.id}",
                    "status": f"Decision: {d.decision} by {d.decided_by}",
                    "event_ts": d.decided_at.isoformat(timespec="seconds"),
                    "approved_amount": None,
                    "source_system": "analyst",
                }
            )
    return sorted(ev, key=lambda e: e["event_ts"])


def claim_detail(con, eff: dict, c: UploadedClaim) -> dict:
    """The same JSON shape as get_claim_detail() for warehouse claims, plus `is_upload` and an `upload` block."""
    core = core_of(c)
    one = cs.one
    pol = one(
        con,
        "select policy_number, customer_id, product_name, sum_insured, annual_premium, first_inception_date, period_start, "
        "period_end, policy_status, region from silver.policies where policy_number = ?",
        [c.policy_number],
    )
    cust = (
        one(
            con,
            "select customer_id, full_name, date_of_birth, city, state, kyc_verified, kyc_verified_date from silver.customers where customer_id = ?",
            [pol["customer_id"]],
        )
        if pol
        else None
    )
    hosp = one(
        con,
        "select hospital_id, hospital_name, city, region, hospital_tier, fraud_watchlist, watchlist_reason from ref.hospitals where hospital_id = ?",
        [core["hospital_id"]],
    )
    norm = one(
        con,
        "select norm_amount, typical_los_days from ref.procedure_norms where procedure_code = ?",
        [core["procedure_code"]],
    )
    scores = None
    if c.scored_at is not None:
        hyb, band = cs.hybrid_and_band(eff, c.ml_percentile, c.rule_score)
        scores = {
            "rule_score": c.rule_score,
            "rule_band": one(
                con,
                "select band from config.fraud_score_bands where ? between min_score and max_score",
                [c.rule_score],
            )["band"],
            "ml_prob": c.ml_prob,
            "ml_percentile": c.ml_percentile,
            "hybrid_score": hyb,
            "risk_band": band,
            "flagged": band == "High",
            "isolation_score": c.isolation_score,
            "model_version": c.model_version,
            "scored_at": c.scored_at,
        }
    with sqlite_session() as s:
        up = s.get(Upload, c.upload_id)
    return {
        "claim": core,
        "is_live_arrival": False,
        "is_upload": True,
        "policy": pol,
        "customer": cust,
        "hospital": hosp,
        "procedure_norm": norm,
        "scores": scores,
        "rule_factors": c.rule_factors or [],
        "shap_reasons": c.shap_reasons or [],
        "severity": c.severity,
        "cohort": None,
        "alerts": [],
        "upload": {
            "upload_id": c.upload_id,
            "row_number": c.row_number,
            "file_name": up.file_name if up else None,
            "limited_data": c.limited_data,
            "limited_reasons": c.limited_reasons or [],
            "scored": c.scored_at is not None,
        },
    }


UC = UploadedClaim


def _hybrid_sql(eff: dict):
    w = eff["hybrid_ml_weight"]
    return w * UC.ml_percentile + (1 - w) * UC.rule_score


def _band_sql(eff: dict):
    """The risk band as a SQL expression, from the CURRENT settings (same formula as cs.hybrid_and_band)."""
    h = _hybrid_sql(eff)
    return case(
        (h >= eff["risk_high_hybrid"], "High"),
        (h >= eff["risk_medium_hybrid"], "Medium"),
        (h.is_not(None), "Low"),
        else_=None,
    )


def _runs_by_claim(session, claim_ids: list[str]) -> tuple[dict[str, AgentRun], set[str]]:
    """The latest run per claim, and the claims that have a decision: a human decision, or a run that finished without needing one."""
    latest: dict[str, AgentRun] = {}
    decided: set[str] = set(
        session.scalars(select(Decision.claim_id).where(Decision.claim_id.in_(claim_ids)))
    )
    for r in session.scalars(
        select(AgentRun).where(AgentRun.claim_id.in_(claim_ids)).order_by(AgentRun.started_at)
    ):
        latest[r.claim_id] = r
        if r.status in ("completed", "cleared"):
            decided.add(r.claim_id)
    return latest, decided


_REASON_LABEL = {
    "AMOUNT_VS_NORM": "Amount well above the usual cost of the procedure",
    "EARLY_TENURE": "Policy is very new",
    "WATCHLIST_HOSPITAL": "Hospital is on the watchlist",
    "CLAIM_FREQUENCY": "Many recent claims on the policy",
    "LATE_SUBMISSION": "Submitted long after discharge",
    "duplicate_within_14d": "Same policy and procedure claimed within 14 days",
    "is_ring_doctor": "Treating doctor is in a high-risk group",
    "frequent_claimant": "Many recent claims on the policy",
    "amount_to_norm_ratio": "Amount well above the usual cost of the procedure",
    "log_claim_amount": "Amount well above the usual cost of the procedure",
}


def _detail_for_why(c: UploadedClaim, band, hyb) -> dict:
    return {
        "claim": {"claim_id": c.claim_id, "claim_amount": c.data.get("claim_amount")},
        "scores": {"risk_band": band, "hybrid_score": hyb},
        "rule_factors": c.rule_factors or [],
        "shap_reasons": c.shap_reasons or [],
        "severity": c.severity,
        "upload": {"limited_data": c.limited_data, "limited_reasons": c.limited_reasons or []},
    }


def why_flagged(c: UploadedClaim, band, hyb, eff: dict) -> list[str]:
    """Why the claim got its band, in words, from the stored rule factors and model drivers (no LLM).

    High/Medium: the top reasons it was flagged. Low: why it is Low (score vs the cut-off, rules, what lowered it).
    """
    from . import summary_service as SS

    detail = _detail_for_why(c, band, hyb)
    if band == "Low":
        return SS.why_low(detail, eff)
    return SS.build_context(detail)["facts"][:3]


def _reason_keys(c: UploadedClaim) -> list[str]:
    """Labels of the things that pushed this claim up: fired rule factors and positive model drivers (once each)."""
    from .summary_service import _SHAP_COVERED_BY  # model drivers that are the same thing as a rule factor

    keys: list[str] = []
    fired = {f["factor"] for f in (c.rule_factors or []) if f.get("points", 0) > 0}
    for f in fired:
        keys.append(_REASON_LABEL.get(f, f.replace("_", " ").capitalize()))
    for r in sorted(c.shap_reasons or [], key=lambda r: -r["contribution"]):
        if r["contribution"] <= 0.1:
            break
        k = _SHAP_COVERED_BY.get(r["feature"], r["feature"])
        keys.append(_REASON_LABEL.get(k, k.replace("_", " ").capitalize()))
        if len(keys) >= 6:
            break
    return list(dict.fromkeys(keys))


def upload_summary(session, eff: dict, up: Upload) -> dict:
    """A plain summary of one upload: bands, the amount in High/Medium claims, the most common reasons and the top claims.

    Worked out from the stored scores and reasons, with no LLM. It says which claims to look at first, not which are fraud.
    """
    claims = list(
        session.scalars(
            select(UC).options(defer(UC.canon)).where(UC.upload_id == up.upload_id).order_by(UC.row_number)
        )
    )
    by_band = {"High": 0, "Medium": 0, "Low": 0}
    reasons: dict[str, int] = {}
    flagged = []
    unscored = 0
    for c in claims:
        hyb, band = cs.hybrid_and_band(eff, c.ml_percentile, c.rule_score)
        if band is None:
            unscored += 1
            continue
        by_band[band] += 1
        if band == "Low":
            continue
        for k in _reason_keys(c):
            reasons[k] = reasons.get(k, 0) + 1
        why = why_flagged(c, band, hyb, eff)
        flagged.append(
            {
                "claim_id": c.claim_id,
                "risk_band": band,
                "hybrid_score": round(hyb, 2),
                "claim_amount": c.data.get("claim_amount"),
                "why": why[:2],
            }
        )
    flagged.sort(key=lambda f: -f["hybrid_score"])
    n_flag = by_band["High"] + by_band["Medium"]
    top = sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    scored = sum(by_band.values())
    if not claims:
        text = "No claims were accepted from this upload, so there is nothing to score."
    elif not scored:
        text = f"{len(claims)} claim(s) accepted; scoring has not finished yet."
    else:
        text = (
            f"{scored} claim(s) scored: {by_band['High']} High, {by_band['Medium']} Medium, {by_band['Low']} Low. "
            + (
                f"{n_flag} claim(s) are worth a person's review first."
                if n_flag
                else "No claim reached Medium or High, so only routine checks are needed."
            )
            + " Low claims are not sent for investigation; each one says why it is Low."
            + " A High or Medium band means 'look at this first', not that the claim is fraud: a person decides."
        )
    return {
        "upload_id": up.upload_id,
        "text": text,
        "scored": scored,
        "not_scored": unscored,
        "by_band": by_band,
        "flagged_claims": n_flag,
        "flagged_amount": round(sum(f["claim_amount"] or 0 for f in flagged), 2),
        "limited_data": sum(1 for c in claims if c.limited_data),
        "rejected_rows": up.rows_rejected,
        "top_reasons": [{"reason": k, "claims": v} for k, v in top],
        "top_claims": flagged[:5],
    }


def claim_rows(session, eff: dict, claims: list[UploadedClaim]) -> list[dict]:
    runs, decided = _runs_by_claim(session, [c.claim_id for c in claims])
    out = []
    for c in claims:
        hyb, band = cs.hybrid_and_band(eff, c.ml_percentile, c.rule_score)
        run = runs.get(c.claim_id)
        status = "Scored" if c.scored_at else "Validated"
        if run:
            status = "Investigated"
        if c.claim_id in decided:
            status = "Decision"
        d = c.data
        out.append(
            {
                "claim_id": c.claim_id,
                "upload_id": c.upload_id,
                "row_number": c.row_number,
                "policy_number": c.policy_number,
                "hospital_id": d["hospital_id"],
                "procedure_code": d["procedure_code"],
                "claim_amount": d["claim_amount"],
                "submission_date": d["submission_date"],
                "rule_score": c.rule_score,
                "ml_prob": c.ml_prob,
                "hybrid_score": None if hyb is None else round(hyb, 2),
                "risk_band": band,
                "limited_data": c.limited_data,
                "why": why_flagged(c, band, hyb, eff) if band else [],
                "status": status,
                "run_id": run.run_id if run else None,
                "run_status": run.status if run else None,
                "has_report": bool(run and run.report),
            }
        )
    return out


def list_claims(
    session,
    eff: dict,
    upload_id: str,
    bands: set[str] | None,
    sort: str,
    order: str,
    page: int,
    page_size: int,
) -> tuple[list[dict], int]:
    """One page of an upload's claims, filtered, sorted and paginated in SQL (only the page's rows are loaded)."""
    h = _hybrid_sql(eff)
    key = {
        "hybrid_score": h,
        "claim_amount": func.json_extract(UC.data, "$.claim_amount"),
        "row_number": UC.row_number,
        "claim_id": UC.claim_id,
        "risk_band": case(
            (_band_sql(eff) == "High", 2),
            (_band_sql(eff) == "Medium", 1),
            (_band_sql(eff) == "Low", 0),
            else_=-1,
        )
        * 1000
        + func.coalesce(h, 0),
    }[sort]
    where = [UC.upload_id == upload_id]
    if bands:
        where.append(_band_sql(eff).in_(bands))
    total = session.scalar(select(func.count()).select_from(UC).where(*where))
    ordering = key.desc().nulls_last() if str(order).lower() == "desc" else key.asc().nulls_last()
    rows = session.scalars(
        select(UC)
        .options(defer(UC.canon))
        .where(*where)
        .order_by(ordering, UC.claim_id)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return claim_rows(session, eff, list(rows)), total


def counts_for(session, eff: dict, upload_ids: list[str]) -> dict[str, dict]:
    """Band counts, scored/limited counts and how many claims were investigated / decided, per upload, in SQL."""
    out = {
        i: {"High": 0, "Medium": 0, "Low": 0, "scored": 0, "limited": 0, "investigated": 0, "decided": 0}
        for i in upload_ids
    }
    band = _band_sql(eff)
    for uid, b, n in session.execute(
        select(UC.upload_id, band, func.count())
        .where(UC.upload_id.in_(upload_ids))
        .group_by(UC.upload_id, band)
    ):
        if b:
            out[uid][b] = n
    for uid, scored, limited in session.execute(
        select(
            UC.upload_id,
            func.sum(case((UC.scored_at.is_not(None), 1), else_=0)),
            func.sum(case((UC.limited_data.is_(True), 1), else_=0)),
        )
        .where(UC.upload_id.in_(upload_ids))
        .group_by(UC.upload_id)
    ):
        out[uid]["scored"], out[uid]["limited"] = int(scored or 0), int(limited or 0)
    for uid, n in session.execute(
        select(UC.upload_id, func.count(distinct(UC.claim_id)))
        .join(AgentRun, AgentRun.claim_id == UC.claim_id)
        .where(UC.upload_id.in_(upload_ids))
        .group_by(UC.upload_id)
    ):
        out[uid]["investigated"] = n
    for uid, n in session.execute(
        select(UC.upload_id, func.count(distinct(UC.claim_id)))
        .outerjoin(AgentRun, AgentRun.claim_id == UC.claim_id)
        .outerjoin(Decision, Decision.claim_id == UC.claim_id)
        .where(
            UC.upload_id.in_(upload_ids),
            or_(AgentRun.status.in_(("completed", "cleared")), Decision.id.is_not(None)),
        )
        .group_by(UC.upload_id)
    ):
        out[uid]["decided"] = n
    return out


def upload_dict(session, eff: dict, up: Upload, counts: dict | None = None) -> dict:
    c = counts or counts_for(session, eff, [up.upload_id])[up.upload_id]
    total = up.rows_accepted
    stage = {"validated": "Validated", "scored": "Scored", "failed": "Failed", "uploaded": "Uploaded"}[
        up.status
    ]
    if up.status == "scored" and c["investigated"]:
        stage = "Decision" if c["decided"] >= total and total else "Investigated"
    return {
        "upload_id": up.upload_id,
        "kind": up.kind,
        "file_name": up.file_name,
        "status": up.status,
        "stage": stage,
        "detail": up.detail,
        "created_at": up.created_at.isoformat(timespec="seconds"),
        "created_by": up.created_by,
        "rows_total": up.rows_total,
        "rows_accepted": up.rows_accepted,
        "rows_rejected": up.rows_rejected,
        "errors": up.errors or [],
        "errors_total": up.errors_total,
        "scored": c["scored"],
        "limited_data": c["limited"],
        "high": c["High"],
        "medium": c["Medium"],
        "low": c["Low"],
        "investigated": c["investigated"],
        "decided": c["decided"],
        "progress": {
            "uploaded": True,
            "validated": up.status in ("validated", "scored"),
            "scored": up.status == "scored",
            "investigated": c["investigated"],
            "decided": c["decided"],
            "total": total,
        },
    }


def export_rows(session, eff: dict, up: Upload) -> tuple[list[str], list[list]]:
    """Header and rows for the results download (accepted claims with scores, then the rejected rows)."""
    claims = list(
        session.scalars(
            select(UploadedClaim)
            .where(UploadedClaim.upload_id == up.upload_id)
            .order_by(UploadedClaim.row_number)
        )
    )
    header = [
        "row",
        "claim_id",
        "policy_number",
        "hospital_id",
        "procedure_code",
        "claimant_name",
        "claim_amount",
        "hybrid_score",
        "risk_band",
        "rule_score",
        "ml_prob",
        "limited_data",
        "why_flagged",
        "result",
        "reason",
    ]
    rows = []
    for c, r in zip(claims, claim_rows(session, eff, claims), strict=True):
        rows.append(
            [
                c.row_number,
                c.claim_id,
                c.policy_number,
                r["hospital_id"],
                r["procedure_code"],
                c.data.get("claimant_name"),
                r["claim_amount"],
                r["hybrid_score"],
                r["risk_band"],
                c.rule_score,
                c.ml_prob,
                "yes" if c.limited_data else "no",
                "; ".join(r["why"]),
                "accepted",
                "; ".join(c.limited_reasons or []),
            ]
        )
    for e in up.errors or []:
        rows.append(
            [
                e["row"],
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                "rejected",
                f"{e['column']}: {e['reason']}",
            ]
        )
    return header, rows
