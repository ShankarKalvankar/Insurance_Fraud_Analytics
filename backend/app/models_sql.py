"""SQLAlchemy tables for app state (SQLite). The dataset itself stays in DuckDB."""

from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class AgentRun(Base):  # used from Phase 4
    __tablename__ = "agent_runs"
    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(
        String, default="running"
    )  # running|waiting_for_approval|completed|failed|cleared
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    started_by: Mapped[str | None] = mapped_column(String, nullable=True)
    verdict: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    report: Mapped[str | None] = mapped_column(Text, nullable=True)


class RunStep(Base):  # used from Phase 4
    __tablename__ = "run_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    node: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)


class Decision(Base):  # used from Phase 4
    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    decision: Mapped[str] = mapped_column(String)  # approve|reject|override
    comment: Mapped[str] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String)
    decided_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ReportHandoff(Base):
    """A case report sent to a person or team: inside the app, or by email (`channel`). Also in the audit log."""

    __tablename__ = "report_handoffs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String, index=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    sent_to: Mapped[str] = mapped_column(String)
    channel: Mapped[str | None] = mapped_column(String, nullable=True, default="app")  # app | email
    note: Mapped[str] = mapped_column(Text, default="")
    sent_by: Mapped[str] = mapped_column(String)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    user: Mapped[str] = mapped_column(String, index=True)
    action: Mapped[str] = mapped_column(String, index=True)  # e.g. alert.ack, setting.change, auth.login
    entity_type: Mapped[str] = mapped_column(String)
    entity_id: Mapped[str | None] = mapped_column(String, nullable=True)
    claim_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class AlertAck(Base):
    __tablename__ = "alert_acks"
    alert_id: Mapped[str] = mapped_column(String, primary_key=True)
    acked_by: Mapped[str] = mapped_column(String)
    acked_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)  # {"v": <value>}
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_by: Mapped[str | None] = mapped_column(String, nullable=True)


# ---------------------------------------------------------------- user uploads (Phase 8)
# Uploaded claims live ONLY here (SQLite app state). They are never written to the warehouse (DuckDB) or the answer key.
class Upload(Base):
    __tablename__ = "uploads"
    upload_id: Mapped[str] = mapped_column(String, primary_key=True)
    kind: Mapped[str] = mapped_column(String)  # batch | single
    file_name: Mapped[str | None] = mapped_column(String, nullable=True)  # display name only (sanitised)
    file_sha256: Mapped[str | None] = mapped_column(String, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="uploaded")  # uploaded | validated | scored | failed
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)  # failure reason / progress note
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    created_by: Mapped[str] = mapped_column(String)
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    rows_accepted: Mapped[int] = mapped_column(Integer, default=0)
    rows_rejected: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{row, column, reason}] (capped)
    errors_total: Mapped[int] = mapped_column(Integer, default=0)
    rejected_rows: Mapped[list | None] = mapped_column(
        JSON, nullable=True
    )  # the rows that failed, as typed (capped), to fix and re-upload
    scored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class UploadedClaim(Base):
    __tablename__ = "uploaded_claims"
    claim_id: Mapped[str] = mapped_column(String, primary_key=True)
    upload_id: Mapped[str] = mapped_column(String, index=True)
    row_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    policy_number: Mapped[str] = mapped_column(String, index=True)
    submission_ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    data: Mapped[dict] = mapped_column(JSON)  # the validated, normalised input row
    canon: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )  # the canonical feature row actually scored
    limited_data: Mapped[bool] = mapped_column(Boolean, default=False)
    limited_reasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    rule_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    ml_prob: Mapped[float | None] = mapped_column(Float, nullable=True)
    ml_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)
    isolation_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String, nullable=True)
    scored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    shap_reasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    rule_factors: Mapped[list | None] = mapped_column(JSON, nullable=True)
    severity: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class UploadedDocument(Base):
    __tablename__ = "uploaded_documents"
    document_id: Mapped[str] = mapped_column(String, primary_key=True)
    claim_id: Mapped[str] = mapped_column(String, index=True)
    upload_id: Mapped[str] = mapped_column(String, index=True)
    doc_type: Mapped[str] = mapped_column(
        String
    )  # Itemized bill | Discharge summary | Diagnostic report | Other
    file_name: Mapped[str] = mapped_column(String)  # display name only
    stored_name: Mapped[str] = mapped_column(String)  # random server-side name under var/uploads/<upload_id>/
    mime_type: Mapped[str] = mapped_column(String)  # decided from the content, not from the client
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    uploaded_by: Mapped[str] = mapped_column(String)
    check_status: Mapped[str] = mapped_column(
        String, default="pending"
    )  # pending | not_checked_mock | checked | failed
    checked_with: Mapped[str | None] = mapped_column(String, nullable=True)
    findings: Mapped[dict | None] = mapped_column(JSON, nullable=True)
