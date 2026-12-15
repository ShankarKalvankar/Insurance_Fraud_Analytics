"""Documents of a claim: OCR fields compared with the claim, plus safe file lookup.

OCR text is untrusted data: it is only compared and displayed, never executed or used as an instruction.
Fields below 0.75 confidence are 'uncertain', never 'mismatch'.
"""

import hashlib
from pathlib import Path

from ..config import get_settings
from .claims_service import claim_core, one, rows

UNCERTAIN_BELOW = 0.75
AMOUNT_TOLERANCE = 0.01
# OCR field -> (claim key, comparison kind, severity if it mismatches)
FIELD_RULES = {
    "patient_name": ("tpa_claimant_name", "text", "high"),
    "policy_number": ("policy_number", "text", "medium"),
    "tpa_reference": ("tpa_reference", "text", "low"),
    "admission_date": ("admission_date", "date", "medium"),
    "discharge_date": ("discharge_date", "date", "medium"),
    "procedure_code": ("procedure_code", "text", "medium"),
    "diagnosis_code": ("diagnosis_code", "text", "low"),
    "treating_doctor": ("treating_doctor", "text", "low"),
    "bill_total": ("claim_amount", "amount", "high"),
}
LIVE_TYPES = {"DS": "Discharge summary", "DR": "Diagnostic report", "IB": "Itemized bill"}


def compare(field: str, ocr_value, confidence, claim: dict) -> dict:
    out = {
        "field_name": field,
        "value": ocr_value,
        "confidence": confidence,
        "expected": None,
        "status": "n/a",
        "severity": None,
        "note": None,
    }
    rule = FIELD_RULES.get(field)
    if not rule:
        return out
    key, kind, sev = rule
    expected = claim.get(key)
    out["expected"] = None if expected is None else str(expected)[:10] if kind == "date" else expected
    if expected is None or ocr_value is None:
        return out
    if kind == "text":
        same = str(ocr_value).strip().casefold() == str(expected).strip().casefold()
    elif kind == "date":
        same = str(ocr_value)[:10] == str(expected)[:10]
    else:
        try:
            same = abs(float(str(ocr_value).replace(",", "")) - float(expected)) <= AMOUNT_TOLERANCE * float(
                expected
            )
        except ValueError:
            same = False
    if confidence is not None and confidence < UNCERTAIN_BELOW:
        out["status"], out["note"] = (
            "uncertain",
            f"OCR confidence {confidence:.2f} is below {UNCERTAIN_BELOW}",
        )
    elif same:
        out["status"] = "match"
    else:
        out["status"], out["severity"] = "mismatch", sev
        if kind == "amount":
            out["note"] = (
                f"Bill total {float(str(ocr_value).replace(',', '')):,.0f} vs claimed {float(expected):,.0f}"
            )
    return out


def _file_hash(path: Path) -> str | None:
    try:
        return hashlib.sha1(path.read_bytes()).hexdigest()
    except OSError:
        return None


def get_documents(con, claim_id: str) -> dict | None:
    from . import upload_service as US  # lazy: upload_service imports this module

    if US.get_claim(claim_id):
        return US.documents_response(claim_id)
    claim, is_live = claim_core(con, claim_id)
    if not claim:
        return None
    base = get_settings().data_dir
    if is_live:
        docs = rows(
            con,
            "select doc_id as document_id, doc_type_code, file_name, file_path, mime as mime_type, cast(uploaded_at as varchar) as uploaded_at, "
            "uploaded_by from live.document_manifest_raw where clm_no = ? order by doc_id",
            [claim_id],
        )
        for d in docs:
            d["doc_type"] = LIVE_TYPES.get(d.pop("doc_type_code"), "Other")
        fx = "select doc_id as document_id, field_name, field_value, confidence from live.ocr_extractions_raw where doc_id in ({})"
    else:
        docs = rows(
            con,
            "select document_id, doc_type, file_name, file_path, mime_type, cast(upload_ts as varchar) as uploaded_at, uploaded_by "
            "from silver.claim_documents where claim_id = ? order by document_id",
            [claim_id],
        )
        fx = "select document_id, field_name, field_value, confidence from silver.document_extractions where document_id in ({})"
    fields = rows(con, fx.format(",".join("?" * len(docs))), [d["document_id"] for d in docs]) if docs else []
    hashes: dict[str, str] = {}
    mismatches, n_unc, n_dup, n_fields = [], 0, 0, 0
    for d in docs:
        d["url"] = f"/api/documents/{d['document_id']}/file"
        h = _file_hash(base / d["file_path"])
        d["file_exists"] = h is not None
        d["duplicate_of"] = hashes.get(h) if h else None
        if h:
            hashes.setdefault(h, d["document_id"])
        n_dup += d["duplicate_of"] is not None
        d["fields"] = [
            compare(f["field_name"], f["field_value"], f["confidence"], claim)
            for f in fields
            if f["document_id"] == d["document_id"]
        ]
        n_fields += len(d["fields"])
        n_unc += sum(f["status"] == "uncertain" for f in d["fields"])
        mismatches += [
            {"document_id": d["document_id"], "doc_type": d["doc_type"], **f}
            for f in d["fields"]
            if f["status"] == "mismatch"
        ]
        if d["duplicate_of"]:
            mismatches.append(
                {
                    "document_id": d["document_id"],
                    "doc_type": d["doc_type"],
                    "field_name": "file",
                    "status": "mismatch",
                    "severity": "medium",
                    "value": None,
                    "expected": None,
                    "confidence": None,
                    "note": f"Identical file to {d['duplicate_of']}",
                }
            )
    return {
        "claim_id": claim_id,
        "documents": docs,
        "mismatches": mismatches,
        "summary": {
            "documents": len(docs),
            "fields": n_fields,
            "mismatches": len(mismatches),
            "uncertain": n_unc,
            "duplicates": n_dup,
        },
    }


def resolve_file(con, document_id: str) -> tuple[Path, str] | None:
    """Return (absolute path, mime) for a document id, or None. The path must stay inside Data/demo_docs (no traversal)."""
    if document_id.startswith("UDOC-"):
        from . import upload_service as US

        return US.resolve_file(document_id)
    r = one(
        con, "select file_path, mime_type from silver.claim_documents where document_id = ?", [document_id]
    ) or one(
        con,
        "select file_path, mime as mime_type from live.document_manifest_raw where doc_id = ?",
        [document_id],
    )
    if not r:
        return None
    root = (get_settings().data_dir / "demo_docs").resolve()
    p = (get_settings().data_dir / r["file_path"]).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        return None
    return p, r["mime_type"]
