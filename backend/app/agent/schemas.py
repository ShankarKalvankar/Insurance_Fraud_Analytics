"""Pydantic schemas for everything the LLM returns, and for the human decision."""

from typing import Literal

from pydantic import BaseModel, Field

RISKS = ("low", "medium", "high")
ACTIONS = ("clear", "request_documents", "hold", "refer_to_siu")


class ExtractedField(BaseModel):
    value: str | None = None
    confidence: float = Field(ge=0, le=1)


class DocExtraction(BaseModel):
    """Fields read from one document page set. A field that is not on the document is null."""

    patient_name: ExtractedField | None = None
    policy_number: ExtractedField | None = None
    admission_date: ExtractedField | None = None
    discharge_date: ExtractedField | None = None
    procedure_code: ExtractedField | None = None
    diagnosis_code: ExtractedField | None = None
    bill_total: ExtractedField | None = None


class Verdict(BaseModel):
    risk: Literal["low", "medium", "high"]
    confidence: float = Field(ge=0, le=1)
    reasons: list[str] = Field(min_length=1, max_length=8)
    evidence: list[str] = Field(min_length=1, max_length=20)  # ids from the evidence catalogue only
    recommended_action: Literal["clear", "request_documents", "hold", "refer_to_siu"]
    summary: str = Field(min_length=1, max_length=1500)


class HumanDecision(BaseModel):
    decision: Literal["approve", "reject", "override"]
    comment: str = Field(min_length=3, max_length=2000)
    override_action: Literal["clear", "request_documents", "hold", "refer_to_siu"] | None = None
    user: str = "analyst"


class ClaimSummary(BaseModel):
    """Short plain-language note for an analyst, written from the claim state only."""

    headline: str = Field(min_length=1, max_length=500)
    why_flagged: list[str] = Field(max_length=6)
    check_next: list[str] = Field(min_length=1, max_length=6)
