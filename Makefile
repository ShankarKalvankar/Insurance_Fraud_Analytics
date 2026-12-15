# Run from the project root.  make setup && make data && make train (optional retrain; then make score) && make test
PY := .venv/bin/python

setup:            ## create .venv and install backend deps (uses an existing pip to bootstrap if the system has none)
	python3 -m venv .venv || python3 -m venv --without-pip .venv
	@[ -x .venv/bin/pip ] || ~/hcs-venv/bin/pip --python .venv/bin/python install -q pip
	.venv/bin/python -m pip install -q -r backend/requirements.txt
	@[ -f .env ] || cp .env.example .env

data:             ## ingest Data/csv -> var/fraud.duckdb, then score everything (trains first only if no model exists)
	$(PY) backend/scripts/ingest.py
	@[ -f backend/app/ml/artifacts/bundle.joblib ] || $(PY) backend/scripts/train_models.py
	$(PY) backend/scripts/score_all.py

train:            ## train + evaluate all models -> backend/app/ml/artifacts/metrics.json
	$(PY) backend/scripts/train_models.py

score:            ## score all health claims + live arrivals, write the writeback table/CSV
	$(PY) backend/scripts/score_all.py

api:              ## start the API on 0.0.0.0:8000 (reads .env; refuses default credentials unless DEV_MODE=true)
	cd backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

dev:              ## API + UI together (Ctrl+C stops both)
	./scripts/dev.sh

ui:               ## start the UI dev server on 0.0.0.0:5173 (proxies /api to the API)
	cd frontend && PATH=$$HOME/.local/node/bin:$$PATH npm run dev

test:
	$(PY) -m pytest backend -q
	cd frontend && PATH=$$HOME/.local/node/bin:$$PATH npm test

lint:
	.venv/bin/ruff check backend && .venv/bin/black --check backend

readme-metrics:   ## rewrite the metrics block in README.md from metrics.json
	$(PY) backend/scripts/show_metrics.py --readme

repro:            ## retrain twice with the fixed seed and compare every metric (a few minutes)
	$(PY) backend/scripts/check_reproducibility.py

bench:            ## API latency over real HTTP (needs `make api` running)
	$(PY) backend/scripts/bench_http.py

sample:           ## rebuild samples/upload_sample_*.csv from the live arrivals
	$(PY) backend/scripts/make_upload_sample.py

gap:              ## why validation PR-AUC moves more than holdout PR-AUC (uses the saved model)
	$(PY) backend/scripts/explain_val_holdout_gap.py

llm-check:        ## one investigation with the provider set in .env, next to the mock run
	$(PY) backend/scripts/real_llm_check.py

metrics:          ## print the metrics tables from metrics.json
	$(PY) backend/scripts/show_metrics.py

.PHONY: sample readme-metrics setup data train score api dev ui test lint metrics repro bench gap llm-check
