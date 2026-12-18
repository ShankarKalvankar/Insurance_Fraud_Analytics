"""The graph nodes. Each takes the state and returns a partial update plus one trace record.

score -> (route: cleared?) -> enrich -> doc_check -> investigate -> approve (human) -> report
"""

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from langgraph.types import interrupt

from ..config import Settings
from ..db import duck, sqlite_session
from ..services import claims_service as cs
from ..services import docs_service as ds
from ..services import settings_service as st
from . import prompts as P
from .docs_render import ocr_text, render_pages
from .llm import BaseLLM, LLMOutputError, LLMProviderError, MockLLM, render_report
from .report_check import (
    COPY_ONLY,
    check_narrative,
    check_verdict,
    dedupe_reasons,
    derived_facts,
    doc_fact_lists,
    ml_score_text,
    round_floats,
)
from .schemas import DocExtraction, ReportNarrative, Verdict, VerdictText
from .state import AgentState, jsonable, now_iso, step_record
from .tools import make_tools

log = logging.getLogger("fraud.agent")

FIELDS_PER_DOC = list(DocExtraction.model_fields)


# ------------------------------------------------------------------------------------------ helpers
def evidence_catalog(state: AgentState) -> dict[str, str]:
    """Everything the investigator may cite, as {evidence id: text}. The verdict is validated against these ids."""
    cat: dict[str, str] = {}
    cat["score:hybrid"] = f"Hybrid score {state.get('hybrid_score')} (band {state.get('risk_band')})"
    cat["score:rules"] = f"Rule score {state.get('rule_score')}"
    cat["score:ml"] = ml_score_text(state.get("ml_score"))
    for f in state.get("rule_factors", []):
        if f["points"] > 0:
            cat[f"rule:{f['factor']}"] = f"{f['detail']} (+{f['points']})"
    for r in [r for r in state.get("shap_reasons", []) if r["contribution"] > 0][:5]:
        cat[f"shap:{r['feature']}"] = r["text"]
    sev = state.get("severity")
    if sev and sev.get("actual_vs_estimate", 0) >= 1.5:
        cat["severity:ratio"] = f"Claim is {sev['actual_vs_estimate']}x the severity-model estimate"
    en = state.get("enrichment", {})
    hosp = en.get("hospital") or {}
    if hosp.get("fraud_watchlist"):
        cat["hospital:watchlist"] = (
            f"{hosp.get('hospital_name')} is on the fraud watchlist: {hosp.get('watchlist_reason')}"
        )
    sim = en.get("similar_claims") or {}
    n_sim = len(sim.get("same_policy", [])) + len(sim.get("same_doctor", []))
    if n_sim:
        cat["enrich:similar_claims"] = (
            f"{len(sim.get('same_policy', []))} other claim(s) on the same policy and {len(sim.get('same_doctor', []))} "
            f"by the same doctor within {sim.get('window_days')} days"
        )
    if (en.get("policy_history") or {}).get("n_claims", 0) > 1:
        cat["enrich:policy_history"] = f"{en['policy_history']['n_claims']} claims on this policy"
    cv = en.get("claimant_check") or {}
    if cv.get("name_match") is False:
        cat["enrich:claimant_mismatch"] = "Claimant name differs from the policyholder"
    if en.get("procedure_norm", {}).get("norm_amount"):
        cat["enrich:procedure_norm"] = f"Procedure norm amount {en['procedure_norm']['norm_amount']:,.0f}"
    df = state.get("doc_findings") or {}
    for m in df.get("mismatches", []):
        cat[f"doc:{m['document_id']}:{m['field_name']}"] = f"{m['doc_type']}: {m.get('note') or 'mismatch'}"
    for u in df.get("uncertain", []):
        cat[f"doc:{u['document_id']}:{u['field_name']}"] = f"{u['doc_type']}: {u.get('note') or 'uncertain'}"
    if df.get("skipped"):
        cat["doc:none"] = "No documents were uploaded for this claim"
    if df.get("not_checked"):
        cat["doc:not_checked"] = (
            f"{df['summary']['documents']} document(s) uploaded but not checked (mock provider)"
        )
    return cat


_ID_TAIL = re.compile(r"(?::\s+|\s+)\S")


def normalize_evidence(evidence: list[str], catalog: dict[str, str]) -> list[str]:
    """Accept an entry that is a catalogue id followed by pasted text ("score:hybrid: Hybrid score 97.55") as that
    id. Exact prefix matching only, taking the longest known id the entry starts with (ids contain colons), and the
    id must be followed by whitespace or a colon and whitespace, then some text. So "score:hybrid:fake" (no
    space), "score:hyb" (only a prefix of an id) and any invented id are left as they are and then fail
    `check_evidence`. No fuzzy matching."""
    out: list[str] = []
    for e in evidence:
        e = e.strip()
        if e not in catalog:
            known = [k for k in catalog if e.startswith(k) and _ID_TAIL.match(e, len(k))]
            if known:
                e = max(known, key=len)
        if e not in out:
            out.append(e)
    return out


def check_evidence(v: Verdict | VerdictText, catalog: dict[str, str]) -> None:
    bad = [e for e in v.evidence if e not in catalog]
    if bad:
        raise ValueError(f"evidence ids not in the catalogue: {bad}")


def _claim_summary(state: AgentState) -> str:
    core = state["claim"]["core"]
    return f"{core.get('procedure_code')} at {core.get('hospital_id')}, amount {core.get('claim_amount'):,.0f}, status {core.get('claim_status')}"


def _doc_counts(df: dict) -> list[str]:
    sm = df.get("summary") or {}
    return [f"{k}: {v}" for k, v in sm.items() if isinstance(v, int)]


def needs_human(state: AgentState) -> tuple[bool, str]:
    """Hold/refer or high risk needs a person. The ML/rule band is a floor the LLM cannot lower."""
    v = state.get("verdict")
    if v is None:
        return True, "The investigation step failed, so a person must decide"
    if v["risk"] == "high" or v["recommended_action"] in ("hold", "refer_to_siu"):
        return True, f"Recommended action '{v['recommended_action']}' (risk {v['risk']}) needs approval"
    if state.get("risk_band") == "High":
        return True, f"Hybrid band is High but the verdict says risk {v['risk']}; a person must confirm"
    return False, ""


def _doc_path(base: Path, rel: str) -> Path | None:
    p = (base / rel).resolve()
    root = (base / "demo_docs").resolve()
    return p if p.is_file() and p.is_relative_to(root) else None


def _norm(x) -> str:
    return " ".join(str(x or "").casefold().split())


# ------------------------------------------------------------------------------------------ nodes
@dataclass
class Nodes:
    llm: BaseLLM  # TEXT_MODEL: investigate and report
    settings: Settings
    vision_llm: BaseLLM | None = None  # VISION_MODEL: only used when DOC_READER=vision (else the text model)

    def _effective(self) -> dict:
        with sqlite_session() as s:
            return st.effective(s)

    def _prep(self, text: str, state: AgentState) -> str:
        """Privacy flag: swap person names for placeholders before text leaves for an external LLM."""
        if not self.settings.redact_names:
            return text
        c = state.get("claim", {})
        names = [(c.get("core") or {}).get("tpa_claimant_name"), (c.get("customer") or {}).get("full_name")]
        return P.redact_names(text, [n for n in names if n])

    # 1 ------------------------------------------------------------------------------- score
    def score(self, state: AgentState) -> dict:
        t0 = now_iso()
        con = duck()
        try:
            eff = self._effective()
            d = cs.get_claim_detail(con, eff, state["claim_id"])
        finally:
            con.close()
        if d is None:
            raise ValueError(f"claim {state['claim_id']} not found")
        sc = d["scores"] or {}
        hybrid = sc.get("hybrid_score")
        cleared = hybrid is None or hybrid < eff["risk_medium_hybrid"]
        upd = {
            "claim": jsonable(
                {k: d[k] for k in ("claim", "policy", "customer", "hospital", "procedure_norm")}
                | {
                    "core": d["claim"],
                    "is_live_arrival": d["is_live_arrival"],
                    "is_upload": d.get("is_upload", False),
                }
            ),
            "rule_score": sc.get("rule_score"),
            "ml_score": None if sc.get("ml_prob") is None else round(sc["ml_prob"], 3),
            "hybrid_score": None if hybrid is None else round(hybrid, 2),
            "risk_band": sc.get("risk_band"),
            "cleared": cleared,
            "rule_factors": jsonable(d["rule_factors"]),
            "shap_reasons": round_floats(jsonable(d["shap_reasons"])),
            "severity": round_floats(jsonable(d["severity"])),
        }
        if hybrid is None:
            msg = "Not scored (only health claims are scored): run ends as cleared"
        elif cleared:
            msg = f"Hybrid {hybrid:.1f} is below the investigation threshold {eff['risk_medium_hybrid']:.0f}: cleared"
        else:
            msg = f"Hybrid {hybrid:.1f} ({sc.get('risk_band')}), rules {sc.get('rule_score')}, ML {sc.get('ml_prob'):.3f}"
        return {**upd, "trace": [step_record("score", t0, "ok", msg)]}

    # 3 ------------------------------------------------------------------------------- enrich
    def enrich(self, state: AgentState) -> dict:
        t0 = now_iso()
        core = state["claim"]["core"]
        con = duck()
        try:
            tools = make_tools(con)
            calls = {
                "hospital": ("get_hospital_info", {"hospital_id": core["hospital_id"]}),
                "policy_history": ("get_policy_history", {"policy_number": core["policy_number"]}),
                "similar_claims": ("find_similar_claims", {"claim_id": state["claim_id"]}),
                "procedure_norm": ("get_procedure_norm", {"procedure_code": core["procedure_code"]}),
                "events": ("get_claim_events", {"claim_id": state["claim_id"]}),
                "claimant_check": ("get_claimant_vs_policyholder", {"claim_id": state["claim_id"]}),
            }
            out, errors = {}, []
            for key, (tool, args) in calls.items():
                try:
                    out[key] = jsonable(tools[tool].invoke(args))
                except Exception as e:  # noqa: BLE001 - one failing lookup must not stop the run
                    out[key] = {"error": str(e)[:200]}
                    errors.append(tool)
        finally:
            con.close()
        sim = out.get("similar_claims") or {}
        bits = [
            (
                "hospital on watchlist"
                if (out["hospital"] or {}).get("fraud_watchlist")
                else "hospital not on watchlist"
            ),
            "{} claim(s) on policy incl. this one ({} live)".format(
                (out["policy_history"] or {}).get("n_claims", "?"),
                (out["policy_history"] or {}).get("n_live", "?"),
            ),
            f"{len(sim.get('same_policy', []))} similar on policy, {len(sim.get('same_doctor', []))} same doctor",
            (
                "claimant matches policyholder"
                if (out["claimant_check"] or {}).get("name_match")
                else "claimant differs from policyholder"
            ),
        ]
        status = "failed" if errors else "ok"
        return {
            "enrichment": out,
            "trace": [
                step_record(
                    "enrich", t0, status, "; ".join(bits) + (f" (tools failed: {errors})" if errors else "")
                )
            ],
        }

    # 4 ------------------------------------------------------------------------------- doc_check
    def _doc_check_upload(self, state: AgentState, t0: str) -> dict:
        """Documents of an uploaded claim. With the mock provider nothing is read: they are reported as not checked."""
        from ..services import upload_service as US

        claim_id = state["claim_id"]
        if getattr(self.llm, "name", "") != "mock":
            # re-uses results that are already stored; reads nothing unless DOC_READER allows it
            US.run_document_checks(claim_id, llm=self.vision_llm or self.llm, text_llm=self.llm)
        docs = US.documents_response(claim_id) or {"documents": [], "mismatches": []}
        if not docs["documents"]:
            findings = {
                "documents": [],
                "mismatches": [],
                "uncertain": [],
                "skipped": True,
                "summary": {"documents": 0},
            }
            return {
                "doc_findings": findings,
                "trace": [
                    step_record("doc_check", t0, "skipped", "No documents for this claim: step skipped")
                ],
            }
        n = len(docs["documents"])
        uncertain = [
            {"document_id": d["document_id"], "doc_type": d["doc_type"], **f}
            for d in docs["documents"]
            for f in d["fields"]
            if f["status"] == "uncertain"
        ]
        out_docs = [
            {
                k: d.get(k)
                for k in (
                    "document_id",
                    "doc_type",
                    "file_name",
                    "duplicate_of",
                    "note",
                    "fields",
                    "check_status",
                )
            }
            for d in docs["documents"]
        ]
        if docs["not_checked"]:
            findings = {
                "documents": out_docs,
                "mismatches": [],
                "uncertain": [],
                "skipped": False,
                "not_checked": True,
                "summary": {"documents": n, "not_checked": n},
            }
            why = (
                "mock provider"
                if self.settings.llm_provider.lower() == "mock"
                else f"DOC_READER={self.settings.doc_reader_mode}"
            )
            msg = f"{n} document(s) uploaded, not checked ({why}): files were not read"
            return {
                "doc_findings": jsonable(findings),
                "trace": [step_record("doc_check", t0, "skipped", msg)],
            }
        failed = [d["document_id"] for d in docs["documents"] if d["check_status"] == "failed"]
        findings = jsonable(
            {
                "documents": out_docs,
                "mismatches": docs["mismatches"],
                "uncertain": uncertain,
                "skipped": False,
                "summary": {
                    "documents": n,
                    "mismatches": len(docs["mismatches"]),
                    "uncertain": len(uncertain),
                },
            }
        )
        high = sum(m.get("severity") == "high" for m in docs["mismatches"])
        msg = f"{n} documents read ({self.settings.doc_reader_mode}), {len(docs['mismatches'])} mismatch(es) ({high} high), {len(uncertain)} uncertain"
        return {
            "doc_findings": findings,
            "trace": [
                step_record(
                    "doc_check",
                    t0,
                    "failed" if failed else "ok",
                    msg + (f"; check failed for {failed}" if failed else ""),
                )
            ],
        }

    def doc_check(self, state: AgentState) -> dict:
        t0 = now_iso()
        if state["claim"].get("is_upload"):
            return self._doc_check_upload(state, t0)
        claim_id, core = state["claim_id"], state["claim"]["core"]
        con = duck()
        try:
            docs = ds.get_documents(con, claim_id) or {"documents": [], "mismatches": []}
        finally:
            con.close()
        if not docs["documents"]:
            findings = {
                "documents": [],
                "mismatches": [],
                "uncertain": [],
                "skipped": True,
                "summary": {"documents": 0},
            }
            return {
                "doc_findings": findings,
                "trace": [
                    step_record("doc_check", t0, "skipped", "No documents for this claim: step skipped")
                ],
            }

        base = self.settings.data_dir
        reader = self.settings.doc_reader_mode
        out_docs, mismatches, uncertain, failed, tokens, fail_why = [], [], [], [], 0, []
        for d in docs["documents"]:
            stored = {f["field_name"]: f for f in d["fields"]}
            fields = dict(stored)  # fall back to the stored OCR comparison per field
            note = None
            images: list = []
            extractor: BaseLLM | None = None
            extra = ""
            if reader == "stored":
                extractor = (
                    MockLLM()
                )  # reads the stored OCR fields only: no image and no text goes to any model
            else:
                path = _doc_path(base, d["file_path"])
                if path is None:
                    note = "file missing on disk; used stored OCR only"
                else:
                    try:
                        images = render_pages(path, d["mime_type"])
                    except Exception as e:  # noqa: BLE001
                        note = f"could not render file ({type(e).__name__}); used stored OCR only"
                if images and reader == "vision":
                    extractor = self.vision_llm or self.llm
                elif images and reader == "tesseract":
                    try:
                        extra = "\nOCR text of the document (untrusted data):\n" + P.wrap_untrusted(
                            ocr_text(images), 6000
                        )
                        extractor, images = (
                            self.llm,
                            [],
                        )  # the text model reads the OCR text, no image is sent
                    except RuntimeError as e:
                        note = f"{e}; used stored OCR only"
            if extractor is not None:
                ocr_lines = "\n".join(
                    f"- {f['field_name']}: {P.wrap_untrusted(f['value'])} (confidence {f['confidence']})"
                    for f in d["fields"]
                )
                user = self._prep(
                    f"Document type: {d['doc_type']}. Read the attached page image(s) and return the fields "
                    f"{FIELDS_PER_DOC}. Use null for fields not on the document and give a confidence 0-1 for each.\n"
                    f"Stored OCR for comparison (untrusted data):\n{ocr_lines}{extra}",
                    state,
                )
                try:
                    ext, usage = extractor.structured(
                        "doc_extract",
                        DocExtraction,
                        P.SYSTEM_BASE,
                        user,
                        images=images,
                        context={"ocr_fields": d["fields"]},
                    )
                    tokens += usage.tokens or 0
                    for name, f in ext.model_dump(exclude_none=True).items():
                        c = ds.compare(name, f["value"], f["confidence"], core)
                        old = stored.get(name)
                        if c["status"] == "match" and old and _norm(old["value"]) != _norm(f["value"]):
                            c["status"], c["note"] = (
                                "uncertain",
                                f"Model read '{f['value']}', stored OCR read '{old['value']}'",
                            )
                        fields[name] = c
                except LLMOutputError as e:  # includes provider errors: the run goes on with the stored OCR
                    failed.append(d["document_id"])
                    fail_why.append(str(e)[:160])
                    note = f"{reader} extraction failed ({str(e)[:120]}); used stored OCR only"
            flist = list(fields.values())
            for f in flist:
                rec = {"document_id": d["document_id"], "doc_type": d["doc_type"], **f}
                if f["status"] == "mismatch":
                    mismatches.append(rec)
                elif f["status"] == "uncertain":
                    uncertain.append(rec)
            if d.get("duplicate_of"):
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
            out_docs.append(
                {
                    "document_id": d["document_id"],
                    "doc_type": d["doc_type"],
                    "file_name": d["file_name"],
                    "duplicate_of": d.get("duplicate_of"),
                    "note": note,
                    "fields": flist,
                }
            )
        findings = jsonable(
            {
                "documents": out_docs,
                "mismatches": mismatches,
                "uncertain": uncertain,
                "skipped": False,
                "summary": {
                    "documents": len(out_docs),
                    "mismatches": len(mismatches),
                    "uncertain": len(uncertain),
                },
            }
        )
        high = sum(m.get("severity") == "high" for m in mismatches)
        msg = f"{len(out_docs)} documents, {len(mismatches)} mismatch(es) ({high} high), {len(uncertain)} uncertain"
        rec = step_record(
            "doc_check",
            t0,
            "failed" if failed else "ok",
            f"[doc reader: {reader}] {msg}"
            + (
                f"; {reader} failed for {len(failed)} document(s) ({fail_why[0]}); stored OCR used for them"
                if failed
                else ""
            ),
        )
        rec["tokens"] = tokens or None
        return {"doc_findings": findings, "trace": [rec]}

    # 5 ------------------------------------------------------------------------------- investigate
    def investigate(self, state: AgentState) -> dict:
        t0 = now_iso()
        cat = evidence_catalog(state)
        df = state.get("doc_findings") or {}
        reasons = [
            t for i, t in cat.items() if i.startswith(("rule:", "hospital:", "enrich:", "doc:", "severity:"))
        ]
        ctx = {
            "risk_band": state.get("risk_band"),
            "hybrid_score": state.get("hybrid_score"),
            "evidence_ids": list(cat),
            "reason_texts": reasons,
            "watchlist": "hospital:watchlist" in cat,
            "high_doc_mismatch": any(m.get("severity") == "high" for m in df.get("mismatches", [])),
            "doc_issues": bool(df.get("mismatches") or df.get("uncertain")),
            "no_docs": bool(df.get("skipped")),
        }
        mism, unc = doc_fact_lists(df)
        ctx["doc_lines"] = [m.get("note") or f"{m['field_name']} mismatch" for m in df.get("mismatches", [])]
        vctx = {  # what the verdict's wording is checked against
            "claim_id": state["claim_id"],
            "risk_band": state.get("risk_band"),
            "doc_mismatches": mism,
            "doc_lines": ctx["doc_lines"],
            "claim_summary": _claim_summary(state),
            "hybrid_score": state.get("hybrid_score"),
            "rule_score": state.get("rule_score"),
            "ml_score": state.get("ml_score"),
            "fact_texts": [*cat.values(), *cat, *_doc_counts(df), *derived_facts(mism)],
            "doc_uncertain": unc,
        }
        listing = "\n".join(
            f"[{i}] {P.wrap_untrusted(t) if i.startswith('doc:') else t}" for i, t in cat.items()
        )
        try:
            base = MockLLM._investigate(ctx)  # risk, confidence and action: from code, never from the model
        except Exception as e:  # noqa: BLE001 the one case with no verdict: even the deterministic one failed
            return {
                "verdict": None,
                "trace": [
                    step_record("investigate", t0, "failed", f"Could not build a verdict: {str(e)[:400]}")
                ],
            }
        user = self._prep(
            f"Claim {state['claim_id']}. Band {state.get('risk_band')}, hybrid {state.get('hybrid_score')}, "
            f"rules {state.get('rule_score')}.\n"
            f"Evidence catalogue, one entry per line as [id] text (cite ids only from this list):\n{listing}\n"
            + "".join(f"Calculated by code, copy as written: {d}\n" for d in derived_facts(mism))
            + "\n"
            f"The risk level ({base.risk}) and the recommended action ({base.recommended_action.replace('_', ' ')}) "
            "are decided by code from the band, rules and document findings: do not set or change them, and "
            f"do not write any other risk level in your text. Return: reasons (a list), evidence (a list of ids) and a short "
            "summary. In evidence write only what is inside the brackets, for example score:hybrid, never the text "
            "after it. "
            "Do not cite anything outside the catalogue. "
            f"Wording rules: {COPY_ONLY} Copy facts from the list above; do not evaluate or describe any score as high or low; use "
            "only numbers that appear above, rounded to at most 2 decimals; write no currency symbol; when you "
            f"mention the ML score copy this sentence exactly: \"{ml_score_text(state.get('ml_score'))}\"; say a claim is "
            "flagged or needs review, never that it is fraudulent or that fraud is proven; a low-confidence or "
            "uncertain document field is not a mismatch.",
            state,
        )
        seen: dict = {}

        def _validate(t: VerdictText) -> None:
            seen.clear()
            t.reasons = dedupe_reasons(t.reasons)  # the same reason twice is shown once
            t.evidence = normalize_evidence(
                t.evidence, cat
            )  # "id: pasted text" -> "id"; nothing else is changed
            try:
                check_evidence(t, cat)  # unchanged: every id must be in the catalogue
            except ValueError as e:
                seen["reason"] = str(e)
                raise
            # the model's text is checked as part of the verdict the code decided (so "low risk" for a High
            # claim contradicts it), with every wording, number, repetition and document-mismatch check
            cand = base.model_copy(
                update={"reasons": t.reasons, "evidence": t.evidence, "summary": t.summary}
            )
            try:
                check_verdict(cand, vctx)
            except ValueError as e:
                seen["reason"] = str(e)
                raise
            t.summary = cand.summary  # a repeated sentence has been dropped

        try:
            t, usage = self.llm.structured(
                "investigate", VerdictText, P.SYSTEM_BASE, user, context=ctx, validate=_validate
            )
        except Exception as e:  # noqa: BLE001 - any failure here is reported, never raised
            # Whatever went wrong with the model (wording or evidence rejected twice, bad JSON, the provider down),
            # a person still gets the deterministic verdict built from the same data: risk and action from code, text
            # from the data. The step says why. The approval floor still applies.
            full = str(e)
            if not isinstance(e, LLMProviderError) and seen.get("reason") and seen["reason"][:80] in full:
                full = seen[
                    "reason"
                ]  # the whole rejection reason, not the 300 characters sent back to the model
            what = (
                "the model call failed" if isinstance(e, LLMProviderError) else "model output rejected twice"
            )
            msg = f"Fallback: {what} ({full[:1500]}); risk and action from code, text from the deterministic summary"
            return {"verdict": base.model_dump(), "trace": [step_record("investigate", t0, "fallback", msg)]}
        v = base.model_copy(update={"reasons": t.reasons, "evidence": t.evidence, "summary": t.summary})
        msg = (
            f"Risk {v.risk} ({v.confidence:.2f}) and action {v.recommended_action}: set by code; "
            f"summary and {len(v.reasons)} reason(s) written by the model; {len(v.evidence)} evidence item(s)"
        )
        return {"verdict": v.model_dump(), "trace": [step_record("investigate", t0, "ok", msg, usage)]}

    # 6 ------------------------------------------------------------------------------- approve (human in the loop)
    def approve(self, state: AgentState) -> dict:
        t0 = now_iso()
        v = state.get("verdict")
        need, why = needs_human(state)
        if not need:
            return {
                "human_decision": None,
                "final_action": v["recommended_action"],
                "trace": [
                    step_record(
                        "approve", t0, "skipped", "No approval needed (risk below high, no hold/refer)"
                    )
                ],
            }
        # Pauses the graph here. The value passed to Command(resume=...) comes back as `decision`.
        decision = interrupt(
            {
                "claim_id": state["claim_id"],
                "reason": why,
                "risk_band": state.get("risk_band"),
                "recommended_action": v["recommended_action"] if v else None,
                "verdict_summary": v["summary"] if v else None,
            }
        )
        if decision["decision"] == "approve":
            final = v["recommended_action"] if v else decision.get("override_action")
        elif decision["decision"] == "reject":
            final = "no_action"  # the recommendation is rejected; the claim continues the normal process
        else:
            final = decision["override_action"]
        msg = f"{decision['decision'].capitalize()} by {decision.get('user', 'analyst')}: final action '{final}'"
        return {
            "human_decision": decision,
            "final_action": final,
            "trace": [step_record("approve", t0, "ok", msg)],
        }

    # 7 ------------------------------------------------------------------------------- report
    def report(self, state: AgentState) -> dict:
        t0 = now_iso()
        df = state.get("doc_findings") or {}
        cat = evidence_catalog(state)
        doc_lines = [m.get("note") or f"{m['field_name']} mismatch" for m in df.get("mismatches", [])] + [
            f"Low confidence: {u['field_name']} in {u['doc_type']}" for u in df.get("uncertain", [])
        ] or (
            ["No documents uploaded."]
            if df.get("skipped")
            else (
                ["Documents uploaded, not checked (mock provider)."]
                if df.get("not_checked")
                else ["All document fields match the claim."]
            )
        )
        has_doc_findings = bool(df.get("mismatches") or df.get("uncertain"))
        mism, unc = doc_fact_lists(df)
        ctx = {
            "claim_id": state["claim_id"],
            "risk_band": state.get("risk_band"),
            "hybrid_score": None if state.get("hybrid_score") is None else round(state["hybrid_score"], 2),
            "rule_score": None if state.get("rule_score") is None else round(state["rule_score"], 2),
            "ml_score": None if state.get("ml_score") is None else round(state["ml_score"], 3),
            "claim_summary": _claim_summary(state),
            "reason_texts": [
                t for i, t in cat.items() if i.startswith(("rule:", "hospital:", "enrich:", "severity:"))
            ],
            "doc_lines": doc_lines,
            "doc_has_findings": has_doc_findings,
            "doc_mismatches": mism,
            "doc_uncertain": unc,
            "fact_texts": [*_doc_counts(df), *derived_facts(mism)],
            "verdict": state.get("verdict"),
            "human_decision": state.get("human_decision"),
            "final_action": state.get("final_action"),
        }
        # Facts are rendered from the template. The model only writes a short summary, which must pass check_narrative.
        facts = {
            "claim_id": ctx["claim_id"],
            "risk_band": ctx["risk_band"],
            "hybrid_score": ctx["hybrid_score"],
            "rule_score": ctx["rule_score"],
            "ml_score_sentence": ml_score_text(ctx["ml_score"]),
            "claim": ctx["claim_summary"],
            "why_flagged": ctx["reason_texts"],
            "document_findings": doc_lines,
            "calculated_by_code": derived_facts(mism),
        }
        user = self._prep(
            "Write the summary paragraph of a case report: 3 to 5 plain sentences, no headings, no lists, no code "
            "fences. Use only the facts below; copy numbers exactly or round them to at most 2 decimals. "
            + COPY_ONLY
            + " Say the "
            "claim is flagged for review; never say fraud is proven or certain, and never write 'fraudulent'. Copy the "
            "facts; do not evaluate or describe any score as high or low. Write no currency symbol. When you mention "
            f"the ML score copy this sentence exactly: \"{ml_score_text(ctx['ml_score'])}\". Do "
            "not mention approval, rejection or any decision. For every document mismatch, name the field (for "
            "example 'bill total') or give both figures (for example 'bill total 571,500 vs claimed 850,200'). A "
            "low-confidence or uncertain field must be called 'low confidence' or 'uncertain', never a mismatch or "
            "discrepancy.\n"
            f"{P.wrap_untrusted(str(facts), 6000)}",
            state,
        )
        try:
            narrative, usage = self.llm.structured(
                "report_summary",
                ReportNarrative,
                P.SYSTEM_BASE,
                user,
                context=ctx,
                validate=lambda n: check_narrative(n, ctx),
            )
            text = render_report({**ctx, "narrative": narrative.summary, "narrative_by": usage.model})
            return {
                "report": text,
                "trace": [
                    step_record(
                        "report",
                        t0,
                        "ok",
                        f"Report written ({len(text)} chars): template facts + checked summary",
                        usage,
                    )
                ],
            }
        except Exception as e:  # noqa: BLE001
            return {
                "report": render_report(ctx),
                "trace": [
                    step_record(
                        "report",
                        t0,
                        "failed",
                        f"LLM summary failed ({type(e).__name__}: {str(e)[:400]}); used the template",
                    )
                ],
            }
