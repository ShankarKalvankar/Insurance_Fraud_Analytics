# Security notes

This is a prototype built on **synthetic data**. It is not hardened for production use.

## Data and PII
- No real personal data. Every name, policy number, hospital and document in `Data/` is synthetic. Do not load real
  claims into this prototype: documents and OCR text are sent to the configured LLM provider when it is not `mock`.
- With `REDACT_NAMES=true`, person names are replaced by placeholders before text is sent to an external model.
  Other identifiers (policy numbers, amounts) are not redacted.
- `Data/` is read-only input and is git-ignored, as are `var/` (databases, checkpoints, score exports) and `*.joblib`.

## Secrets
- Keys and credentials live in `.env` only (git-ignored). `.env.example` contains placeholders and empty key fields.
- The API refuses to start while `ANALYST_PASSWORD` or `JWT_SECRET` still hold the placeholder values, unless
  `DEV_MODE=true` (local development only). Generate a secret with
  `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`.
- A test (`backend/tests/test_repo_hygiene.py`) fails if `.env`, data, databases or model bundles become tracked, or if
  key-like strings appear in tracked files. If you ever commit a secret, rotate it; deleting the commit is not enough.

## Application
- One analyst login (JWT bearer tokens, 12 hours by default (`JWT_HOURS`)), no roles or per-user rate limiting. CORS origins come from
  `CORS_ORIGINS`. Do not expose the API to the internet as is.
- The agent never decides alone: High-band claims always need a person; every decision, run and setting change is written
  to the audit log. Agent tools are read-only; document text is treated as untrusted (fenced, validated, evidence ids
  checked).
- `Data/csv/answer_key` is evaluation-only and is read by `backend/app/ml/evaluate.py` alone (tested).

## Reporting
Open an issue or contact the repository owner. There is no bug bounty.
