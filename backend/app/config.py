"""All settings come from env vars / .env. DATA_DIR is the only place the dataset path lives."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]  # project root (Fraud_Analytics/)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    data_dir: Path = ROOT / "Data"  # read-only dataset (Data/csv, Data/demo_docs, Data/stream)
    var_dir: Path = ROOT / "var"  # generated files: DuckDB, SQLite, writeback CSV
    random_seed: int = 42

    llm_provider: str = "mock"  # mock | anthropic | openai | ollama
    llm_model: str = ""  # fallback for TEXT_MODEL (and VISION_MODEL); empty = a sensible default per provider
    text_model: str = (
        ""  # model for the investigate and report steps (and summaries); empty = LLM_MODEL, then the default
    )
    vision_model: str = ""  # model that reads document images; used only when DOC_READER=vision
    doc_reader: str = (
        "stored"  # how doc_check reads documents: stored (OCR already in the data) | tesseract | vision
    )
    llm_timeout_seconds: float = 120.0  # one provider call; a slower answer counts as a timeout
    anthropic_api_key: str = ""  # keys live in .env only
    openai_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    redact_names: bool = False  # replace person names with placeholders before text goes to an external LLM
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # ML decision settings
    hybrid_ml_weight: float = 0.7  # hybrid = w * ML percentile + (1 - w) * rule score
    cost_investigation: float = 5000.0  # cost of investigating one flagged claim (assumption)
    fraud_loss_fraction: float = 0.4  # share of claim amount lost if a fraud is missed (assumption)
    calibration_method: str = "sigmoid"  # sigmoid (Platt) | isotonic
    risk_medium_hybrid: float = (
        63.0  # hybrid score where "Medium" starts (= 90th ML percentile with rule score 0)
    )

    # API auth: one analyst login. Set real values in .env. The API refuses to start with the placeholders
    # below unless DEV_MODE=true.
    dev_mode: bool = False
    analyst_username: str = "analyst"
    analyst_password: str = "change-me"
    jwt_secret: str = "change-me-change-me-change-me-32-bytes-min"
    jwt_hours: int = 12
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Email for case reports (optional). Empty SMTP_HOST or SMTP_FROM = email is off; the app still sends inside the app.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: str = "starttls"  # starttls | ssl | none
    smtp_username: str = ""  # keys/passwords live in .env only
    smtp_password: str = ""
    smtp_from: str = ""  # the From address, e.g. fraud-reports@your-company.example
    smtp_allowed_domains: str = ""  # comma list, e.g. your-company.example; empty = any domain
    smtp_timeout_seconds: float = 20.0

    @property
    def doc_reader_mode(self) -> str:
        """stored | tesseract | vision. The mock provider never reads images, so it always uses the stored OCR."""
        mode = self.doc_reader.strip().lower()
        if mode not in ("stored", "tesseract", "vision"):
            raise ValueError(f"Unknown DOC_READER '{self.doc_reader}' (stored | tesseract | vision)")
        return "stored" if self.llm_provider.lower() == "mock" else mode

    def insecure_defaults(self) -> list[str]:
        bad = []
        if self.analyst_password == "change-me":
            bad.append("ANALYST_PASSWORD")
        if self.jwt_secret.startswith("change-me") or len(self.jwt_secret) < 32:
            bad.append("JWT_SECRET (needs 32+ random characters)")
        return bad

    @property
    def csv_dir(self) -> Path:
        return self.data_dir / "csv"

    @property
    def duckdb_path(self) -> Path:
        return self.var_dir / "fraud.duckdb"

    @property
    def sqlite_path(self) -> Path:
        return self.var_dir / "app_state.sqlite"

    @property
    def artifacts_dir(self) -> Path:
        return ROOT / "backend" / "app" / "ml" / "artifacts"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    # relative paths in .env (./Data, ./var) are relative to the project root, wherever the process starts
    s.data_dir = (ROOT / Path(s.data_dir).expanduser()).resolve()
    s.var_dir = (ROOT / Path(s.var_dir).expanduser()).resolve()
    return s
