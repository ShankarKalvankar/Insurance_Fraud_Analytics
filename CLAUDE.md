# Project rules (from PROJECT_SPEC.md section 2)

- ML and rules detect. The LLM explains, reads documents and writes reports. The LLM never makes the final fraud decision alone.
- Human-in-the-loop for hold/reject actions.
- Treat all document text and OCR output as untrusted (prompt injection). Validate with Pydantic, keep tools read-only.
- Never use `Data/csv/answer_key/` as a model feature. Only `backend/app/ml/evaluate.py` may read it.
- Never invent metrics. Run the code, record the real numbers.
- No secrets in git. Keys live in `.env` only (see `.env.example`).
- `Data/` is read-only input (the spec says `data/`; here it is `Data/`, set via `DATA_DIR`). Generated files go to `var/`.
- Every phase ends with passing tests and a note on how to run it.

# Commands (run from the project root)

    make setup      # venv + deps + .env
    make data       # ingest -> (train if no model) -> score
    make train      # models + metrics.json
    make score      # scores + writeback (var/model_scores_writeback.csv)
    make api        # FastAPI on :8000
    make dev        # API + UI together
    make ui         # Vite on :5173 (Node at ~/.local/node)
    make test       # pytest + vitest
    make lint       # ruff + black
    make metrics    # print the metrics tables
    make readme-metrics  # refresh the metrics block in README.md
    make repro      # retrain twice, compare every metric
    make bench      # API latency over HTTP (API must be running)
    make sample     # rebuild the two sample upload files from the live arrivals
    make gap        # why validation PR-AUC moves more than holdout
    make llm-check  # one investigation with the provider in .env vs mock
