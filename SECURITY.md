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

## Uploads
- Only analysts who are signed in can upload. Accepted types are `.csv`, `.xlsx`, `.pdf`, `.png`, `.jpg`, decided from the file's
  content (magic bytes) and not only its name; limits are 5 MB per spreadsheet, 10 MB per document, 5,000 rows and 5 documents
  per claim, enforced while the body streams in. Damaged, macro-enabled or zip-bomb workbooks, password-protected or oversized
  PDFs and undecodable images are refused.
- Files are stored under `var/uploads/<upload id>/` with random names; the path is rebuilt from the database and must stay
  inside that folder. Nothing in a file is executed. XLSX formula cells are refused; every CSV export neutralises cells that
  start with `=`, `+`, `-` or `@`.
- Text from files and OCR is untrusted: fenced in `<document_data>` before it reaches a model, never used as an instruction, and
  the mock LLM ignores it. Uploaded claims are stored only in the app-state SQLite, never in the warehouse or the answer key.
- Do not upload real claims or real documents: with a non-mock provider the page images and field text are sent to that provider.

## Reporting
Open an issue or contact the repository owner. There is no bug bounty.
