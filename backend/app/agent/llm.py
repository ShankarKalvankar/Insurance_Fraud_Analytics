"""LLM layer. `get_llm()` returns a mock (default, offline, deterministic) or a LangChain chat model wrapper.

Every structured call is validated with Pydantic and retried once; a second failure raises LLMOutputError,
which the nodes turn into a failed step instead of crashing the run.
"""

import base64
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import BaseModel

from ..config import Settings, get_settings
from .report_check import round_long_floats
from .schemas import ClaimSummary, DocExtraction, ExtractedField, ReportNarrative, Verdict, VerdictText

log = logging.getLogger("fraud.agent.llm")

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4o",
    "ollama": "llama3.2-vision",
}  # can read images
DEFAULT_TEXT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4o",
    "ollama": "llama3.2",
}  # text only is enough


class LLMOutputError(RuntimeError):
    """The model did not return a valid answer after one retry."""


class LLMProviderError(LLMOutputError):
    """The provider itself failed (HTTP 4xx/5xx, connection refused, timeout, input it does not support).
    A subclass of LLMOutputError so every step that already turns a bad answer into a failed step handles it too.
    """

    def __init__(self, message: str, *, retryable: bool, kind: str):
        super().__init__(message)
        self.retryable, self.kind = retryable, kind


def classify_provider_error(e: BaseException) -> LLMProviderError:
    """Turn any exception from a provider call into a clear message, and say whether one retry can help.
    4xx (except 408 timeout / 429 rate limit) is the request being refused, e.g. a text-only model sent an image:
    asking again changes nothing. Timeouts, refused connections, 5xx and 429 are worth one more try."""
    name = type(e).__name__
    status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
    text = str(getattr(e, "error", None) or e).replace("\n", " ")[:200]
    low = f"{name} {text}".lower()
    if "multimodal" in low or "does not support image" in low or "image input" in low:
        return LLMProviderError(
            f"the model does not accept images ({text}); use a vision model or DOC_READER=stored",
            retryable=False,
            kind="unsupported_input",
        )
    if isinstance(e, TimeoutError) or "timeout" in low or "timed out" in low:
        return LLMProviderError(f"the provider timed out ({name})", retryable=True, kind="timeout")
    if status is not None:
        retry = status in (408, 409, 429) or status >= 500
        return LLMProviderError(
            f"provider error HTTP {status}: {text}", retryable=retry, kind=f"http_{status}"
        )
    if isinstance(e, ConnectionError | OSError) or "connect" in low:
        return LLMProviderError(f"cannot reach the provider ({name})", retryable=True, kind="connection")
    return LLMProviderError(f"provider call failed ({name}: {text})", retryable=False, kind="error")


@dataclass
class Usage:
    model: str
    tokens: int | None = None


class BaseLLM:
    name = "base"

    # -- to implement
    def _structured(self, task, schema, system, user, context, images):  # -> (raw, Usage)
        raise NotImplementedError

    def _text(self, task, system, user, context):  # -> (str, Usage)
        raise NotImplementedError

    # -- shared behaviour
    def structured(
        self,
        task: str,
        schema: type[BaseModel],
        system: str,
        user: str,
        *,
        context: dict | None = None,
        images: list[tuple[str, bytes]] | None = None,
        validate: Callable[[BaseModel], None] | None = None,
    ) -> tuple[BaseModel, Usage]:
        """Call, validate against `schema` (and the optional extra `validate`), retry once with the error appended."""
        err = None
        for attempt in (1, 2):
            prompt = (
                user if err is None else f"{user}\n\nYour previous answer was invalid ({err}). Answer again."
            )
            t0 = time.perf_counter()
            rec = {
                "task": task,
                "attempt": attempt,
                "images": len(images or []),
                "image_bytes": sum(len(b) for _, b in images or []),
            }
            raw = obj = None
            try:
                raw, usage = self._structured(task, schema, system, prompt, context or {}, images)
                obj = raw if isinstance(raw, schema) else schema.model_validate(raw)
                if validate:
                    validate(obj)
            except ValueError as e:  # pydantic.ValidationError (and a parser's complaint) are ValueErrors
                full = str(e).replace("\n", " ")
                err = full[:300]  # what the model is told
                rec["text"] = str(obj.model_dump() if isinstance(obj, BaseModel) else raw)[
                    :3000
                ]  # for the audit
                self._record(rec, t0, ok=False, error=full[:2000])  # the log keeps the whole reason
                log.warning("llm task=%s attempt=%d invalid: %s", task, attempt, err)
                continue
            except Exception as e:
                pe = e if isinstance(e, LLMProviderError) else classify_provider_error(e)
                self._record(rec, t0, ok=False, error=f"{pe.kind}: {pe}")
                log.warning("llm task=%s attempt=%d provider error (%s): %s", task, attempt, pe.kind, pe)
                if pe.retryable and attempt == 1:
                    continue  # once, and only where asking again can help
                raise LLMProviderError(f"{task}: {pe}", retryable=pe.retryable, kind=pe.kind) from e
            self._record(rec, t0, ok=True, usage=usage)
            log.info("llm %s task=%s attempt=%d tokens=%s", usage.model, task, attempt, usage.tokens)
            return obj, usage
        raise LLMOutputError(f"{task}: invalid output after retry: {err}")

    def _record(self, rec: dict, t0: float, ok: bool, usage: "Usage | None" = None, error: str | None = None):
        """Keep a small call log (latency, tokens, images sent, schema failures) so a run can be audited and compared."""
        rec.update(seconds=round(time.perf_counter() - t0, 3), ok=ok, error=error)
        if usage is not None:
            rec.update(model=usage.model, tokens=usage.tokens)
        self.__dict__.setdefault("call_log", []).append(rec)

    def text(self, task: str, system: str, user: str, *, context: dict | None = None) -> tuple[str, Usage]:
        for attempt in (1, 2):
            t0 = time.perf_counter()
            rec = {"task": task, "attempt": attempt, "images": 0, "image_bytes": 0}
            try:
                out, usage = self._text(task, system, user, context or {})
            except Exception as e:
                pe = e if isinstance(e, LLMProviderError) else classify_provider_error(e)
                self._record(rec, t0, ok=False, error=f"{pe.kind}: {pe}")
                log.warning("llm task=%s attempt=%d provider error (%s): %s", task, attempt, pe.kind, pe)
                if pe.retryable and attempt == 1:
                    continue
                raise LLMProviderError(f"{task}: {pe}", retryable=pe.retryable, kind=pe.kind) from e
            self._record(rec, t0, ok=True, usage=usage)
            return out, usage
        raise AssertionError("unreachable")


# ---------------------------------------------------------------------------------------------- mock
class MockLLM(BaseLLM):
    """Deterministic, offline. Builds schema-valid answers from `context` (data prepared by the nodes); ignores prompt text,
    so it cannot be steered by document content."""

    name = "mock"

    def _usage(self):
        return Usage(model="mock", tokens=None)

    def _structured(self, task, schema, system, user, context, images):
        if task == "doc_extract":
            return self._doc_extract(context), self._usage()
        if task == "investigate":
            v = self._investigate(context)
            return VerdictText(reasons=v.reasons, evidence=v.evidence, summary=v.summary), self._usage()
        if task == "report_summary":
            return self._report_summary(context), self._usage()
        if (
            task == "claim_summary"
        ):  # the facts and checks were computed from the claim state; the mock just words them
            return (
                ClaimSummary(
                    headline=context["headline"],
                    why_flagged=context["facts"][:6],
                    check_next=context["checks"][:6],
                ),
                self._usage(),
            )
        raise ValueError(f"mock has no handler for task {task}")

    def _text(self, task, system, user, context):
        if task == "report":
            return render_report(context), self._usage()
        raise ValueError(f"mock has no handler for task {task}")

    @staticmethod
    def _report_summary(ctx: dict) -> ReportNarrative:
        top = [r.rstrip(".") + "." for r in ctx.get("reason_texts", [])[:2]]
        doc = (
            (" Document check found a mismatch: " if ctx.get("doc_mismatches") else " Document check: ")
            + "; ".join(ctx.get("doc_lines", []))
            + "."
            if ctx.get("doc_has_findings")
            else ""
        )
        return ReportNarrative(
            summary=(
                f"This claim is in the {ctx.get('risk_band')} risk band (hybrid score {ctx.get('hybrid_score')}), "
                f"so it is flagged for review. " + " ".join(top) + doc
            )[:900]
        )

    @staticmethod
    def _doc_extract(ctx: dict) -> DocExtraction:
        """The mock 'reads' the document from the OCR fields already stored for it."""
        out = {}
        for f in ctx.get("ocr_fields", []):
            if f["field_name"] in DocExtraction.model_fields:
                out[f["field_name"]] = ExtractedField(
                    value=None if f["value"] is None else str(f["value"]),
                    confidence=float(f["confidence"] or 0.0),
                )
        return DocExtraction(**out)

    @staticmethod
    def _investigate(ctx: dict) -> Verdict:
        band = ctx.get("risk_band")
        ids = ctx["evidence_ids"]
        high_doc = ctx.get("high_doc_mismatch", False)
        risk = "high" if band == "High" else "medium" if band == "Medium" else "low"
        if high_doc and risk != "high":
            risk = "high" if band == "Medium" else "medium"
        cited = [i for i in ids if i.startswith(("score:hybrid", "rule:", "hospital:", "doc:", "enrich:"))]
        cited = cited[:12] or ids[:1]
        if risk == "high":
            action = "refer_to_siu" if (ctx.get("watchlist") and high_doc) else "hold"
        elif risk == "medium":
            action = "request_documents" if (ctx.get("doc_issues") or ctx.get("no_docs")) else "clear"
        else:
            action = "clear"
        reasons = ctx["reason_texts"][:6] or ["No strong risk signals in the available data."]
        return Verdict(
            risk=risk,
            confidence=round(min(0.95, 0.5 + 0.07 * len(cited)), 2),
            reasons=reasons,
            evidence=cited,
            recommended_action=action,
            summary=(
                f"{risk.capitalize()} risk (hybrid score {ctx.get('hybrid_score')}, band {band}). "
                + " ".join(r.rstrip(".") + "." for r in reasons[:3])
                + (
                    " Document check found a mismatch: " + "; ".join(ctx["doc_lines"]) + "."
                    if ctx.get("doc_lines")
                    else ""
                )
                + f" Recommended action: {action.replace('_', ' ')}."
            ),
        )


def render_report(c: dict) -> str:
    """Markdown case report built from the prepared state: every fact here comes from the data, none from a model.
    The only model-written part is the optional "Summary" paragraph (`narrative`), checked before it gets here.
    Used by the mock, by the real providers and as the fallback when the summary is missing."""
    r = round_long_floats
    v = c.get("verdict") or {}
    hd = c.get("human_decision")
    lines = [
        f"# Case report: {c['claim_id']}",
        "",
        f"**Risk band:** {c.get('risk_band')} (hybrid {c.get('hybrid_score')}, rules {c.get('rule_score')}, ML {c.get('ml_score')})  ",
        f"**Claim:** {c.get('claim_summary', '')}",
        "",
    ]
    if c.get("narrative"):
        lines += ["## Summary", r(c["narrative"]), ""]
    lines += [
        "## Why it was flagged",
        *[f"- {r(t)}" for t in c.get("reason_texts", [])],
        "",
        "## Document check",
        *[f"- {r(t)}" for t in c.get("doc_lines", ["No document findings."])],
        "",
        "## Investigator verdict",
        f"- Risk: **{v.get('risk', 'n/a')}** (confidence {v.get('confidence', 'n/a')})",
        f"- Recommended action: **{str(v.get('recommended_action', 'n/a')).replace('_', ' ')}**",
        f"- Summary: {r(v.get('summary', 'No verdict (the investigation step failed).'))}",
        "",
        "## Human decision",
    ]
    if hd:
        lines += [
            f"- {hd['decision'].capitalize()} by {hd.get('user', 'analyst')}: {hd['comment']}",
            f"- Final action: **{str(c.get('final_action')).replace('_', ' ')}**",
        ]
    else:
        lines.append(
            f"- No approval needed. Final action: **{str(c.get('final_action')).replace('_', ' ')}**"
        )
    by = c.get("narrative_by")
    lines += [
        "",
        "_Facts come from model scores, rules and document checks on synthetic data"
        + (f"; the summary was written by {by} and checked against them" if c.get("narrative") else "")
        + ". A person decides._",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- real providers
class LangChainLLM(BaseLLM):
    """Wraps a LangChain chat model (anthropic / openai / ollama). Uses `with_structured_output`."""

    def __init__(self, model, name: str):
        self.model, self.name = model, name

    def _messages(self, system, user, images):
        from langchain_core.messages import HumanMessage, SystemMessage

        content: list = [{"type": "text", "text": user}]
        for mime, img in images or []:  # images are (mime type, bytes)
            b64 = base64.b64encode(img).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        return [SystemMessage(system), HumanMessage(content)]

    @staticmethod
    def _tokens(msg) -> int | None:
        um = getattr(msg, "usage_metadata", None) or {}
        return um.get("total_tokens")

    def _structured(self, task, schema, system, user, context, images):
        res = self.model.with_structured_output(schema, include_raw=True).invoke(
            self._messages(system, user, images)
        )
        usage = Usage(self.name, self._tokens(res.get("raw")))
        if res.get("parsing_error"):
            raise ValueError(str(res["parsing_error"]))
        return res["parsed"], usage

    def _text(self, task, system, user, context):
        msg = self.model.invoke(self._messages(system, user, None))
        content = (
            msg.content
            if isinstance(msg.content, str)
            else "".join(b.get("text", "") for b in msg.content if isinstance(b, dict))
        )
        return content, Usage(self.name, self._tokens(msg))


def get_llm(settings: Settings | None = None, role: str = "text") -> BaseLLM:
    """role "text": investigate, report, summaries (TEXT_MODEL, else LLM_MODEL, else a default).
    role "vision": reads document images, only used when DOC_READER=vision (VISION_MODEL, else LLM_MODEL, else a default).
    """
    s = settings or get_settings()
    provider = s.llm_provider.lower()
    if provider == "mock":
        return MockLLM()
    if role == "vision":
        model = s.vision_model or s.llm_model or DEFAULT_MODELS.get(provider)
    else:
        model = s.text_model or s.llm_model or DEFAULT_TEXT_MODELS.get(provider)
    if provider == "anthropic":
        if not s.anthropic_api_key:
            raise RuntimeError("LLM_PROVIDER=anthropic but ANTHROPIC_API_KEY is empty (set it in .env)")
        from langchain_anthropic import ChatAnthropic

        return LangChainLLM(
            ChatAnthropic(model=model, api_key=s.anthropic_api_key, timeout=s.llm_timeout_seconds),
            f"anthropic:{model}",
        )
    if provider == "openai":
        if not s.openai_api_key:
            raise RuntimeError("LLM_PROVIDER=openai but OPENAI_API_KEY is empty (set it in .env)")
        from langchain_openai import ChatOpenAI

        return LangChainLLM(
            ChatOpenAI(model=model, api_key=s.openai_api_key, temperature=0, timeout=s.llm_timeout_seconds),
            f"openai:{model}",
        )
    if provider == "ollama":
        from langchain_ollama import ChatOllama

        return LangChainLLM(
            ChatOllama(
                model=model,
                base_url=s.ollama_base_url,
                temperature=0,
                client_kwargs={"timeout": s.llm_timeout_seconds},
            ),
            f"ollama:{model}",
        )
    raise RuntimeError(f"Unknown LLM_PROVIDER '{provider}' (mock | anthropic | openai | ollama)")
