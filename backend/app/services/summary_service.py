"""Plain-language summary of one claim ("why flagged" and "what to check next"), for the side panel and the upload results.

The facts and the checks are computed from the claim state (scores, rule factors, SHAP reasons, severity, documents,
limited-data reasons). The LLM only words them: the mock does it deterministically; a real model is told to use these
facts and nothing else. Anything that came from a document is fenced as untrusted data.
"""

import logging
from collections import OrderedDict
from datetime import UTC, datetime
from threading import Lock

from ..agent import prompts as P
from ..agent.llm import BaseLLM, LLMOutputError, MockLLM, get_llm
from ..agent.schemas import ClaimSummary
from ..ml.explain import driver_label

log = logging.getLogger("fraud.summary")

# a SHAP driver that the rule factor of the same name already says: do not list it twice
_SHAP_COVERED_BY = {
    "amount_to_norm_ratio": "AMOUNT_VS_NORM",
    "log_claim_amount": "AMOUNT_VS_NORM",
    "early_tenure": "EARLY_TENURE",
    "policy_tenure_days": "EARLY_TENURE",
    "is_watchlist_hospital": "WATCHLIST_HOSPITAL",
    "frequent_claimant": "CLAIM_FREQUENCY",
    "prior_claims_180d": "CLAIM_FREQUENCY",
    "late_submission": "LATE_SUBMISSION",
    "submission_lag_days": "LATE_SUBMISSION",
}
_CHECK_FOR_FACTOR = {
    "AMOUNT_VS_NORM": "Compare each line of the itemized bill with the usual cost of this procedure",
    "EARLY_TENURE": "Check the policy start date and any recent cover or sum-insured change",
    "WATCHLIST_HOSPITAL": "Review this hospital's recent billing with the network team",
    "CLAIM_FREQUENCY": "Review the other recent claims on this policy",
    "LATE_SUBMISSION": "Ask why the claim was submitted so long after discharge",
}
_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_LOCK = Lock()


def docs_note(docs: dict | None, provider: str) -> str:
    """The sentence about documents. Never claims a file was read when it was not."""
    if not docs or not docs.get("documents"):
        return "No documents uploaded."
    n = len(docs["documents"])
    if not any(
        "check_status" in d for d in docs["documents"]
    ):  # warehouse / live documents: stored OCR, not an upload
        return f"{n} document(s) on file; {len(docs.get('mismatches') or [])} mismatch(es) in the stored OCR comparison."
    statuses = {d.get("check_status") for d in docs["documents"]}
    if "not_checked" in statuses:
        return f"{n} document(s) uploaded, not checked (the document reader is set to stored OCR or is unavailable)."
    if "not_checked_mock" in statuses or docs.get("not_checked"):
        return f"{n} document(s) uploaded, not checked (mock provider)."
    if "failed" in statuses:
        return f"{n} document(s) uploaded; the automatic check failed for at least one, so read them by hand."
    mm = len(docs.get("mismatches") or [])
    return (
        f"{n} document(s) checked by {provider}: {mm} mismatch(es)."
        if "checked" in statuses
        else f"{n} document(s) uploaded."
    )


def why_low(detail: dict, eff: dict) -> list[str]:
    """Why a Low-band claim is Low, in words: the score against the cut-off, the rules, and what pulled the model down.

    From the stored scores, rule factors and model drivers only (no LLM). Empty when the claim is not Low."""
    sc = detail.get("scores") or {}
    if sc.get("risk_band") != "Low" or sc.get("hybrid_score") is None:
        return []
    out = [
        f"Hybrid score {sc['hybrid_score']:.1f} is below the Medium cut-off {eff['risk_medium_hybrid']:.1f}"
    ]
    fired = [f for f in detail.get("rule_factors") or [] if f.get("points", 0) > 0]
    if fired:
        out.append(
            "Only a small rule signal: "
            + "; ".join(f"{f['detail']} (+{f['points']} rule points)" for f in fired[:2])
        )
    else:
        out.append("No rule factor fired")
    down = sorted(
        (r for r in detail.get("shap_reasons") or [] if r["contribution"] < 0),
        key=lambda r: r["contribution"],
    )
    out += [f"Lowers the score: {driver_label(r['feature'], r.get('value'))}" for r in down[:2]]
    return out


def build_context(detail: dict, docs: dict | None = None) -> dict:
    """Facts ("why flagged") and candidate checks from the claim state. Pure, no LLM."""
    sc = detail.get("scores") or {}
    fired = [f for f in detail.get("rule_factors", []) if f["points"] > 0]
    fired_names = {f["factor"] for f in fired}
    facts = [f"{f['detail']} (+{f['points']} rule points)" for f in fired]
    shap = [r for r in detail.get("shap_reasons", []) if r["contribution"] > 0]
    for r in shap:
        if _SHAP_COVERED_BY.get(r["feature"]) in fired_names:
            continue
        facts.append(driver_label(r["feature"], r.get("value")))
        if len(facts) >= 6:
            break
    sev = detail.get("severity")
    claimed = (detail.get("claim") or {}).get("claim_amount")
    expected = None
    if sev and claimed is not None:
        expected = (
            f"Expected amount about {sev['severity_estimate']:,.0f} (typical range {sev['severity_low_p10']:,.0f} to "
            f"{sev['severity_high_p90']:,.0f}); claimed {float(claimed):,.0f}, which is {sev['actual_vs_estimate']}x the estimate."
        )
        if sev["actual_vs_estimate"] >= 1.5 and not any("norm" in f for f in facts):
            facts.append(f"Claimed amount is {sev['actual_vs_estimate']}x what the severity model expects")
    feats = {r["feature"]: r.get("value") for r in detail.get("shap_reasons", [])}

    checks = [_CHECK_FOR_FACTOR[f["factor"]] for f in fired if f["factor"] in _CHECK_FOR_FACTOR]
    if sev and sev["actual_vs_estimate"] >= 1.5 and _CHECK_FOR_FACTOR["AMOUNT_VS_NORM"] not in checks:
        checks.append(_CHECK_FOR_FACTOR["AMOUNT_VS_NORM"])
    if feats.get("duplicate_within_14d") == 1:
        checks.append(
            "Compare with the other claim on the same policy and procedure in the 14 days before admission"
        )
    if feats.get("is_ring_doctor") == 1:
        checks.append("Look at the treating doctor's other recent claims")
    up = detail.get("upload") or {}
    for m in (docs or {}).get("mismatches", [])[:3]:
        checks.append(
            f"Resolve the document mismatch: {P.wrap_untrusted(m.get('note') or m.get('field_name'), 160)}"
        )
    if (
        docs
        and docs.get("documents")
        and (
            docs.get("not_checked")
            or any(d.get("check_status") in ("not_checked_mock", "not_checked") for d in docs["documents"])
        )
    ):
        checks.append(
            "Open the uploaded documents and compare name, dates and bill total by hand (they were not read automatically)"
        )
    elif not (docs or {}).get("documents") and sc.get("risk_band") in ("High", "Medium"):
        checks.append("No documents are attached: request the itemized bill and the discharge summary")
    if up.get("limited_data"):
        checks.append("Look up the policy: this score used default values for the missing policy details")
    band = sc.get("risk_band")
    if not checks:
        checks.append(
            "No strong signals: routine checks only"
            if band == "Low"
            else "Review the scores and the claim details"
        )
    head = (f"{band} risk" if band else "Not scored") + (
        f": hybrid score {sc['hybrid_score']:.1f} of 100" if sc.get("hybrid_score") is not None else ""
    )
    head += f"; {len(fired)} rule factor(s) fired." if fired else "; no rule factor fired."
    return {
        "claim_id": (detail.get("claim") or {}).get("claim_id"),
        "risk_band": band,
        "headline": head,
        "facts": facts[:6],
        "checks": list(dict.fromkeys(checks))[:6],
        "expected_range": expected,
        "limited_reasons": up.get("limited_reasons") or [],
    }


def _key(ctx: dict, docs: dict | None, provider: str) -> tuple:
    dstate = tuple(
        sorted((d.get("document_id"), d.get("check_status")) for d in (docs or {}).get("documents", []))
    )
    return (ctx["claim_id"], ctx["risk_band"], tuple(ctx["facts"]), tuple(ctx["checks"]), dstate, provider)


def summarize(detail: dict, docs: dict | None = None, llm: BaseLLM | None = None) -> dict:
    """The summary dict for a claim. Falls back to the plain template (and says so) if the real LLM is unavailable."""
    ctx = build_context(detail, docs)
    note = None
    if llm is None:
        try:
            llm = get_llm()
        except RuntimeError as e:  # e.g. the provider is set but its key is empty
            log.warning("LLM provider unusable (%s); the summary uses the template", e)
            llm, note = MockLLM(), "The configured LLM provider is not usable; template text used"
    provider = getattr(llm, "name", "mock")
    key = _key(ctx, docs, provider)
    with _LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            return _CACHE[key]
    try:
        if isinstance(llm, MockLLM):
            obj, _ = llm.structured("claim_summary", ClaimSummary, P.SYSTEM_BASE, "", context=ctx)
        else:
            facts = "\n".join(f"- {t}" for t in ctx["facts"]) or "- (none)"
            checks = "\n".join(f"- {t}" for t in ctx["checks"])
            user = (
                f"Claim {ctx['claim_id']}, risk band {ctx['risk_band']}. {ctx['headline']}\n"
                f"FACTS (the only reasons you may give):\n{facts}\n"
                f"CHECKS (candidate next steps; reword, do not add new facts):\n{checks}\n"
                f"{ctx['expected_range'] or ''}\n"
                "Write for a fraud analyst in plain language: a one or two sentence headline, why_flagged (use only the "
                "FACTS), check_next (use the CHECKS). Never decide the claim."
            )
            obj, _ = llm.structured("claim_summary", ClaimSummary, P.SYSTEM_BASE, user, context=ctx)
    except (LLMOutputError, RuntimeError) as e:
        log.warning("summary LLM failed (%s); using the template", type(e).__name__)
        note, provider = f"LLM unavailable ({type(e).__name__}); template text used", "mock (fallback)"
        obj = ClaimSummary(headline=ctx["headline"], why_flagged=ctx["facts"], check_next=ctx["checks"])
    out = {
        "headline": obj.headline,
        "why_flagged": obj.why_flagged,
        "check_next": obj.check_next,
        "expected_range": ctx["expected_range"],
        "limited_data": ctx["limited_reasons"],
        "documents": docs_note(docs, provider),
        "provider": provider,
        "note": note,
        "generated_at": datetime.now(UTC).replace(tzinfo=None).isoformat(timespec="seconds"),
    }
    with _LOCK:
        _CACHE[key] = out
        while len(_CACHE) > 500:
            _CACHE.popitem(last=False)
    return out
