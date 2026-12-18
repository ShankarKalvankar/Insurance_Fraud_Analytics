"""Checks on the text a model writes for the case report: the report summary and the investigator verdict.

The facts come from the data (scores, rules, document findings). A model's wording is accepted only if it adds
nothing the data does not contain: numbers must come from the facts, no currency the data does not have, no verdict
on guilt, no wrong description of the ML score, low-confidence fields never called mismatches, and (in the summary)
every document mismatch named or given with both figures. On failure the LLM layer asks once more, with the reason.
"""

import re

from .schemas import ReportNarrative, Verdict

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_LONG_FLOAT = re.compile(r"\d+\.\d{4,}")
# Safe wording: a score or a rule flags a claim for review; it never proves fraud, and only a person decides.
_UNSAFE = re.compile(
    r"\b(fraudulent|fraudulently|committed fraud|confirmed fraud|is (?:a )?fraud|proves?|proven|proof|guilty|"
    r"criminal|liar|lying|forged|forgery|scam(?:mer)?)\b",
    re.IGNORECASE,
)
_DECISION = re.compile(
    r"\b(approv\w*|reject\w*|den(?:y|ied|ial)|declin\w*|pay(?:ment|out)?|settle\w*|"
    r"human decision|automated provider check)\b",
    re.IGNORECASE,
)
_FORMAT = re.compile(r"```|^\s*#{1,6}\s|^\s*[-*]\s|^\s*\d+\.\s", re.MULTILINE)
_FENCE = re.compile(r"```")
_CURRENCY = re.compile(r"[$€£₹¥]|\b(?:USD|INR|EUR|GBP|Rs\.?|dollars?|rupees?)(?![a-z])", re.IGNORECASE)
# The ML score ranks claims. It is not a probability of fraud, so no wording that says it is one.
_ML_PROB = re.compile(
    r"fraud\s+probabilit|probabilit\w*\s+of\s+fraud|(?:chance|likelihood)\s+of\s+fraud|"
    r"\b(?:ML|model|machine[- ]learning)\b[^.;]{0,40}\bprobabilit",
    re.IGNORECASE,
)
# Nor is the raw ML value "high" or "low": it only ranks claims, so a level judgement about it has no basis.
_LEVEL = r"(?:low|high|strong|weak|elevated|small|large|modest)"
_GAP = r"(?:[^.;,]|\.(?=\d)){0,40}"  # up to 40 characters, not crossing a sentence or clause (a decimal point is fine)
_ML_JUDGE = re.compile(
    rf"\b(?:ML|machine[- ]learning)\b{_GAP}?\b{_LEVEL}\b"
    rf"|\b(?:ML|machine[- ]learning)\b{_GAP},\s*(?:which|that)\s+(?:is|are|seems?|looks?)\s+(?:\w+\s+)?{_LEVEL}\b",
    re.IGNORECASE,
)
# "high ML score": the level word sits right in front of "ML" ("low confidence ML ..." is about something else).
_ML_JUDGE_BEFORE = re.compile(
    rf"\b{_LEVEL}\s+(?:(?:very|fairly|quite|relatively|overall)\s+)?(?:ML|machine[- ]learning)\b",
    re.IGNORECASE,
)
# A judgement counts only when it is in the same clause as "ML": "policy_number is low confidence and the ML
# ranking score is 0.151" is two statements.
_ML_CLAUSE = re.compile(r"[;!?\n]|\.(?!\d)|\b(?:and|but|while|whereas|although)\b", re.IGNORECASE)
_MISMATCH_WORDS = re.compile(
    r"mismatch|discrepan|differ|inconsisten|conflict|does(?:n't| not) match", re.IGNORECASE
)
_LOW_CONF = re.compile(r"low[- ]confidence|uncertain", re.IGNORECASE)
_CLAUSE = re.compile(r"[.;!?\n,]|\band\b|\bbut\b|\bwhile\b|\bwhereas\b", re.IGNORECASE)


def ml_score_text(x) -> str:
    """The ML score as a ready-made sentence for a model to copy. The check lets exactly this sentence through
    (see `_check_common`); any other wording about the ML score is judged by the usual rules."""
    return f"ML ranking score: {None if x is None else round(x, 3)} (a ranking score, not a probability)"


def derived_facts(mismatches: list[dict]) -> list[str]:
    """Ready-made sentences for numbers a model would otherwise work out itself (and often get wrong).
    Calculated here, rounded, with thousands separators as in the data. These numbers count as facts."""
    out = []
    for m in mismatches:
        if len(m.get("figures", [])) == 2:
            a, b = m["figures"]
            if m["field"] == "bill_total":
                out.append(f"Difference between the claimed amount and the bill total: {abs(a - b):,.0f}")
            else:
                label = m["field"].replace("_", " ")
                out.append(
                    f"Difference between the claimed value and the document {label}: {abs(a - b):,.0f}"
                )
    return out


COPY_ONLY = (
    "Do not add, subtract, multiply or calculate anything: copy only numbers that appear in the facts "
    "(a difference is given ready-made where one is needed)."
)


def dedupe_reasons(reasons: list[str]) -> list[str]:
    """Drop a reason whose text repeats an earlier one (ignoring case, spacing and a final full stop)."""
    seen, out = set(), []
    for r in reasons:
        key = re.sub(r"\s+", " ", r.strip().rstrip(".")).casefold()
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def dedupe_sentences(text: str) -> str:
    """Drop a sentence that repeats an earlier one (ignoring case, spacing and the final full stop)."""
    seen, out = set(), []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        key = re.sub(r"\s+", " ", sent.strip().rstrip(".!?")).casefold()
        if key and key not in seen:
            seen.add(key)
            out.append(sent)
    return " ".join(out)


def round_long_floats(text: str, places: int = 2) -> str:
    """0.15093867672289027 -> 0.15. Numbers that are already short are left alone."""
    return _LONG_FLOAT.sub(lambda m: f"{float(m.group()):.{places}f}", str(text))


def round_floats(obj, places: int = 3):
    """Round every float in nested dicts/lists, so no raw long decimal reaches a prompt or the stored state."""
    if isinstance(obj, float):
        return round(obj, places)
    if isinstance(obj, dict):
        return {k: round_floats(v, places) for k, v in obj.items()}
    if isinstance(obj, list):
        return [round_floats(v, places) for v in obj]
    return obj


def _numbers(text) -> list[float]:
    out = []
    for m in _NUM.findall(str(text)):
        try:
            out.append(float(m.replace(",", "").rstrip(".")))
        except ValueError:
            pass
    return out


def _try_float(x) -> float | None:
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def fact_texts(ctx: dict) -> list[str]:
    """Every string whose numbers the model may use."""
    t = [
        ctx.get("claim_id"),
        ctx.get("claim_summary"),
        ctx.get("hybrid_score"),
        ctx.get("rule_score"),
        ctx.get("ml_score"),
        *ctx.get("reason_texts", []),
        *ctx.get("doc_lines", []),
        *ctx.get("fact_texts", []),
    ]
    return [str(x) for x in t if x is not None]


def allowed_numbers(ctx: dict) -> list[float]:
    """Every number in the facts, plus the same number rounded to 2, 1 and 0 places."""
    base = [n for t in fact_texts(ctx) for n in _numbers(t)]
    return [x for n in base for x in (n, round(n, 2), round(n, 1), float(round(n)))]


def doc_fact_lists(df: dict) -> tuple[list[dict], list[str]]:
    """(mismatches with the names and figures a text must give, uncertain field names)."""
    mism = []
    for m in df.get("mismatches", []):
        f = m["field_name"]
        names = ["identical file", "duplicate", "same file"] if f == "file" else [f, f.replace("_", " ")]
        figs = [x for x in (_try_float(m.get("value")), _try_float(m.get("expected"))) if x is not None]
        mism.append({"field": f, "names": names, "figures": figs if len(figs) == 2 else []})
    mism_fields = {m["field"] for m in mism}
    unc = sorted({u["field_name"] for u in df.get("uncertain", []) if u["field_name"] not in mism_fields})
    return mism, unc


def _check_common(text: str, ctx: dict, what: str) -> None:
    """Rules shared by the summary and the verdict. Raises ValueError with the reason (the model sees it)."""
    pre = f"{what}: " if what else ""
    # The exact ready-made ML sentence is fine. It is swapped for a neutral "ML score" so that a judgement placed
    # next to it ("a high ML ranking score: 0.151 (...)") is still seen and rejected.
    sentence = ml_score_text(ctx.get("ml_score"))
    text = text.replace(sentence, "ML score")
    if _FENCE.search(text):
        raise ValueError(pre + "write plain text: no code fences")
    if m := _UNSAFE.search(text):
        raise ValueError(
            pre + f"do not use '{m.group()}': say the claim is flagged for review, never that fraud is proven"
        )
    if (m := _CURRENCY.search(text)) and not any(m.group().lower() in t.lower() for t in fact_texts(ctx)):
        raise ValueError(
            pre + f"do not use the currency '{m.group()}': the data has no currency, write plain numbers"
        )
    if _ML_PROB.search(text):
        raise ValueError(
            pre + "the ML score is a ranking score, not a probability of fraud: describe it neutrally, "
            "for example 'the ML score is 0.15'"
        )
    if m := next(
        (
            m
            for clause in _ML_CLAUSE.split(text)
            if (m := _ML_JUDGE.search(clause) or _ML_JUDGE_BEFORE.search(clause))
        ),
        None,
    ):
        raise ValueError(
            pre
            + f"do not call the ML score high or low ('{m.group()}'): it only ranks claims; state its value"
        )
    if _LONG_FLOAT.search(text):
        raise ValueError(pre + "round numbers to at most 2 decimals")
    ok = allowed_numbers(ctx)
    for num in _numbers(text):
        if not any(abs(num - a) < 1e-9 for a in ok):
            raise ValueError(pre + f"the number {num:g} is not in the facts; use only numbers from the facts")
    for field in ctx.get("doc_uncertain", []):
        pat = re.compile(re.escape(field).replace("_", "[_ ]"), re.IGNORECASE)
        for clause in _CLAUSE.split(text):
            if pat.search(clause):
                if _MISMATCH_WORDS.search(clause):
                    raise ValueError(
                        pre
                        + f"{field} is low confidence (uncertain OCR), not a mismatch or discrepancy: say 'low confidence'"
                    )
                if not _LOW_CONF.search(clause):
                    raise ValueError(pre + f"describe {field} as 'low confidence' or 'uncertain'")


def check_narrative(n: ReportNarrative, ctx: dict) -> None:
    """The report summary. Raise ValueError (the LLM layer then asks again once) if it is not safe to print."""
    n.summary = dedupe_sentences(n.summary)  # a repeated sentence is shown once
    text = n.summary
    if _FORMAT.search(text):
        raise ValueError("write plain prose: no code fences, headings or lists")
    if m := _DECISION.search(text):
        raise ValueError(f"do not mention '{m.group()}': the decision section is written separately")
    _check_common(text, ctx, "")
    _check_mismatches_named(text, ctx, "")


# A mismatch must be said to be one: "does not match", "differs from", "mismatch"... Naming the field or giving its
# number is not enough ("the bill total is 571,500" does not tell a reader the bill and the claim disagree).
_DIFFERS = re.compile(
    r"mismatch|differ|(?:does|do|did)(?:n't| not) match|not match|discrepan|disagree|inconsisten|conflict",
    re.IGNORECASE,
)


def _says_it_differs(text: str, mm: dict) -> bool:
    """Some sentence that names the field (or gives one of its figures) also says the values differ."""
    for sent in re.split(r"(?<=[.!?])\s+|\n", text):
        low = sent.lower()
        nums = _numbers(sent)
        about = any(a in low for a in mm["names"]) or any(
            abs(x - y) < 1e-9 for x in mm["figures"] for y in nums
        )
        if about and _DIFFERS.search(sent):
            return True
    return False


def _check_mismatches_named(text: str, ctx: dict, what: str) -> None:
    """Every document mismatch is named (or both figures given) and said to differ."""
    pre = f"{what}: " if what else ""
    nums = _numbers(text)
    low = text.lower()
    for mm in ctx.get("doc_mismatches", []):
        named = any(a in low for a in mm["names"])
        both = bool(mm["figures"]) and all(any(abs(x - y) < 1e-9 for y in nums) for x in mm["figures"])
        if not (named or both):
            hint = " and ".join(f"{x:,.0f}" for x in mm["figures"]) if mm["figures"] else ""
            raise ValueError(
                pre
                + f"name the mismatched field '{mm['field']}'"
                + (f" or give both figures ({hint})" if hint else "")
                + ": a document word alone is not enough"
            )
        if mm["field"] != "file" and not _says_it_differs(text, mm):
            raise ValueError(
                pre + f"say that the {mm['field'].replace('_', ' ')} does not match the claim "
                "(for example 'does not match', 'differs from' or 'mismatch'): "
                "giving the number alone does not say so"
            )


_RANK = {"low": 0, "medium": 1, "high": 2}
_RISK_WORD = re.compile(r"\b(low|medium|moderate|high)[- ]risk\b(?!\s+band)", re.IGNORECASE)


def check_verdict(v: Verdict, ctx: dict) -> None:
    """The investigator verdict: its summary and every reason. Evidence ids are checked separately and unchanged.
    Also: the risk level in the text agrees with the structured risk, the structured risk is not below the claim's
    band, a repeated sentence is dropped, and the summary names every document mismatch."""
    band = str(ctx.get("risk_band") or "").lower()
    if band in _RANK and _RANK[v.risk] < _RANK[band]:
        raise ValueError(
            f"the claim is in the {band.capitalize()} band, so the risk cannot be {v.risk}: "
            f"set risk to {band} or higher"
        )
    v.summary = dedupe_sentences(v.summary)
    for where, text in [("summary", v.summary), *[(f"reason {i}", r) for i, r in enumerate(v.reasons, 1)]]:
        for m in _RISK_WORD.finditer(text):
            said = "medium" if m.group(1).lower() == "moderate" else m.group(1).lower()
            if said != v.risk:
                raise ValueError(
                    f"{where}: the text says '{m.group()}' but the risk field is {v.risk}: make them agree"
                )
    _check_common(v.summary, ctx, "summary")
    _check_mismatches_named(v.summary, ctx, "summary")
    for i, r in enumerate(v.reasons, 1):
        _check_common(r, ctx, f"reason {i}")
