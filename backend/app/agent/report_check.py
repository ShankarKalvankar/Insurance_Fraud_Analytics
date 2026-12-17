"""Checks on the one piece of the case report that a model writes (a short summary).

The report's facts come from a template. The model's summary is accepted only if it adds nothing the data does not
contain: numbers must come from the data, no verdict on guilt, no statement about the human decision, no formatting
that could break the report, and document problems must be mentioned when there are any."""

import re

from .schemas import ReportNarrative

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_LONG_FLOAT = re.compile(r"\d+\.\d{4,}")
# Safe wording: a score or a rule flags a claim for review; it never proves fraud, and only a person decides.
_UNSAFE = re.compile(
    r"\b(fraudulent|committed fraud|confirmed fraud|is (?:a )?fraud|proves?|proven|proof|guilty|criminal|"
    r"liar|lying|forged|forgery|scam(?:mer)?)\b",
    re.IGNORECASE,
)
_DECISION = re.compile(
    r"\b(approv\w*|reject\w*|den(?:y|ied|ial)|declin\w*|pay(?:ment|out)?|settle\w*|"
    r"human decision|automated provider check)\b",
    re.IGNORECASE,
)
_FORMAT = re.compile(r"```|^\s*#{1,6}\s|^\s*[-*]\s|^\s*\d+\.\s", re.MULTILINE)
_DOC_WORDS = re.compile(r"document|bill|discharge|mismatch|low.confidence|ocr", re.IGNORECASE)


def round_long_floats(text: str, places: int = 2) -> str:
    """0.15093867672289027 -> 0.15. Numbers that are already short are left alone."""
    return _LONG_FLOAT.sub(lambda m: f"{float(m.group()):.{places}f}", str(text))


def _numbers(text: str) -> list[float]:
    out = []
    for m in _NUM.findall(str(text)):
        try:
            out.append(float(m.replace(",", "").rstrip(".")))
        except ValueError:
            pass
    return out


def allowed_numbers(ctx: dict) -> list[float]:
    """Every number the data contains, plus the same number rounded to 2, 1 and 0 places."""
    texts = [
        ctx.get("claim_summary", ""),
        *ctx.get("reason_texts", []),
        *ctx.get("doc_lines", []),
        ctx.get("hybrid_score"),
        ctx.get("rule_score"),
        ctx.get("ml_score"),
        (ctx.get("verdict") or {}).get("confidence"),
    ]
    base = [n for t in texts if t is not None for n in _numbers(t)]
    return [x for n in base for x in (n, round(n, 2), round(n, 1), float(round(n)))]


def check_narrative(n: ReportNarrative, ctx: dict) -> None:
    """Raise ValueError (the LLM layer then asks again once) if the summary is not safe to put in the report."""
    text = n.summary
    if _FORMAT.search(text):
        raise ValueError("write plain prose: no code fences, headings or lists")
    if m := _UNSAFE.search(text):
        raise ValueError(
            f"do not use '{m.group()}': say the claim is flagged for review, never that fraud is proven"
        )
    if m := _DECISION.search(text):
        raise ValueError(f"do not mention '{m.group()}': the decision section is written separately")
    if _LONG_FLOAT.search(text):
        raise ValueError("round numbers to at most 2 decimals")
    ok = allowed_numbers(ctx)
    for num in _numbers(text):
        if not any(abs(num - a) < 1e-9 for a in ok):
            raise ValueError(f"the number {num:g} is not in the data; use only numbers from the data")
    if ctx.get("doc_has_findings") and not _DOC_WORDS.search(text):
        raise ValueError("mention the document findings")
