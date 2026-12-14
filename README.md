# Insurance Fraud Detection Platform (prototype, synthetic data)

All data is synthetic. Numbers below are measured on that data and say nothing about real-world accuracy.
Status: **Phases 0-5 done** (data, models, API, agent, UI incl. agent panel, runs, alerts, audit, live claims). Model monitor page, dark mode and hardening come next (PROJECT_SPEC.md section 12).

## Run

    make setup && make data && make test      # data = ingest, then (train if no model yet), then score
    make api                                  # terminal 1: API on :8000 (docs at /docs)
    make ui                                   # terminal 2: UI on :5173 (needs Node, see frontend/README.md)
    make metrics        # prints the tables below from backend/app/ml/artifacts/metrics.json

Login: set `ANALYST_USERNAME`, `ANALYST_PASSWORD` and `JWT_SECRET` in `.env` (copy `.env.example`). The API refuses to start with the placeholder values unless `DEV_MODE=true`.
Without `make`: `.venv/bin/python backend/scripts/ingest.py`, then `score_all.py`; `cd backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000`.

`DATA_DIR` (in `.env`, default `./Data`) is the only place the dataset path is set. `Data/` is never written to.
Generated files: `var/fraud.duckdb`, `var/model_scores_writeback.csv`, `backend/app/ml/artifacts/`.

## Agent (Phases 4-5)

LangGraph: `score -> route -> enrich -> doc_check -> investigate -> approve (human) -> report`, SQLite checkpointer
(`var/agent_checkpoints.sqlite`), mock LLM by default (`LLM_PROVIDER=mock`; real providers need a key in `.env`).
Try it from `http://localhost:8000/docs`: Authorize (login first), then
`POST /api/claims/DEMO-CLM-011549/investigate` -> `GET /api/runs/{run_id}/stream` (closes when it waits for you) ->
`POST /api/runs/{run_id}/decision` `{"decision":"approve","comment":"..."}` -> `GET /api/runs/{run_id}`.
`POST /api/claims/live/replay` runs the next of the 24 live arrivals. Real providers have not been run (no keys here). In the UI the same flow is on the Claim detail page (agent panel), Agent runs, Live claims, Alerts and Audit pages; a banner shows while the mock LLM is active.

## Main model

XGBoost on the extended features (ring doctor, duplicate within 14 days; no severity_ratio). The base-feature XGBoost, logistic regression, random forest and rules are baselines. Hybrid thresholds and band cut-offs (High = cost-optimal, Medium = F2-optimal) are chosen on validation data only. `make metrics` prints the tables from `metrics.json`.

## Measured metrics (seed 42; the older tables below predate the switch to the extended model, run `make metrics` for current numbers)

Time split: train = claim_month < 2025-01-01 (23,833 rows, 621 fraud), validation = rest (9,167 rows, 190 fraud). Holdout = 9,347 health
claims in `silver/claims` (192 fraud per the answer key). Thresholds are chosen on out-of-fold train scores by cost
(5,000 per investigation, 40% of the claim amount lost per missed fraud: both are assumptions, change them in `.env`).

See the tables printed by `make metrics`. Short version: rules ROC 0.68 (val) / 0.73 (holdout); XGBoost on base features 0.72 / 0.74;
XGBoost with extended features (ring doctor, duplicate within 14 days, severity ratio) 0.80 / 0.81.

## Known limitations
- The fraud signal in the base features is weak and noisy; ML gains over the rules are modest. Extended features help much more.
- `severity_ratio` uses a severity model fitted on non-fraud rows of the full history (including the validation months): a small label leak.
- The hybrid blend (0.7 ML percentile + 0.3 rule score) does not beat XGBoost alone on validation PR-AUC.
- The cost settings are placeholders, not business facts.
