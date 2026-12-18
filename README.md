# Insurance Fraud Detection Platform (prototype, synthetic data)

A claims-triage prototype: **rules and an XGBoost model score every health claim, a LangGraph agent investigates the risky ones, and a person makes every hold/reject decision.** FastAPI + DuckDB/SQLite backend, React UI.

> **All data is synthetic** (see [LICENSE](LICENSE) and [SECURITY.md](SECURITY.md)). Every number below was measured on that data and says nothing about real-world accuracy. The LLM never decides alone: scores and rules detect, the LLM explains, reads documents and writes the report, a human approves.

Status: Phases 0-7 done. Not done / not verified: see [Known limitations](#known-limitations).

## Architecture

```mermaid
flowchart LR
  subgraph Data["Data/ (read-only CSV, documents)"]
    CSV[claims, policies, hospitals, history]
    DOCS[bills, forms: PDF/PNG + stored OCR]
    LIVE[24 live TPA arrivals]
    KEY[answer_key: evaluation only]
  end
  CSV --> ING[ingest.py]
  LIVE --> ING
  ING --> DUCK[(DuckDB var/fraud.duckdb)]
  DUCK --> TRAIN[train.py: rules, logreg, RF, XGBoost base + extended, isolation forest]
  KEY -. only evaluate.py .-> TRAIN
  TRAIN --> ART[artifacts: model, calibrator, thresholds, metrics.json]
  ART --> SCORE[score_all.py]
  SCORE --> DUCK
  DUCK --> API[FastAPI :8000]
  API <--> STATE[(SQLite var/app_state.sqlite: runs, decisions, alerts, audit)]
  API --> AGENT[LangGraph agent]
  AGENT --> CK[(SQLite checkpoints)]
  AGENT -->|read-only tools| DUCK
  AGENT --> LLM{{LLM: mock default / Anthropic / OpenAI / Ollama}}
  API -->|JSON + SSE, JWT| UI[React UI :5173]
```

The agent graph: `score -> (cleared? stop) -> enrich -> doc_check -> investigate -> approve (pauses for a person) -> report`. High-band claims always wait for a person; the LLM cannot lower the band. Document text is treated as untrusted input (fenced, validated with Pydantic, evidence ids checked against a catalogue).

```
backend/app/{ml,agent,routers,services}   scoring, agent, API
backend/scripts                           ingest, train, score, metrics, checks (repro, bench, gap analysis, real-LLM check)
backend/tests                             291 tests (pytest)
frontend/src                              pages, components, 85 tests (vitest)
Data/ (input, never written)   var/ (generated, git-ignored)   .env (secrets, git-ignored)
```

## Look and feel

- **App shell:** a dark sidebar grouped into *Monitor* (Overview, Claims, Live claims, Alerts), *Investigate* (Upload, Agent runs) and *Governance* (Model monitor, Audit); a top bar with where you are, the light/dark switch and your user name. On narrow screens the sidebar becomes a menu.
- **Dark band:** every page title sits on a dark band with an abstract background: navy light, a ribbon of thin flowing lines and, on the right, a network of linked points (the shape of a fraud ring). On *Overview* and *Model monitor* the headline numbers sit on the band as see-through glass tiles; on the other pages the first card sits across the band's lower edge. The top bar is see-through over the band and turns solid when you scroll. The sign-in page uses the same background full screen, with a slow zoom, and the form in a card on top. The picture is our own drawing, not a stock image: `frontend/scripts/make_hero_image.py` draws it and gives the same file on every run (`.venv/bin/python frontend/scripts/make_hero_image.py` rewrites `frontend/src/assets/hero-bg.jpg`). The band is dark in both themes, and a navy overlay plus a soft text shadow keep the title readable.
- **Motion:** pages fade in; tiles and cards enter one after another; numbers count up once; bars grow in; the agent's steps show a spinner while running, a check that pops in when done, and a soft glow on the decision form while it waits for you; toasts slide in with a countdown bar. All of it is CSS or a few lines of script (no animation library) and it switches off when the system setting *reduce motion* is on.
- **Charts:** one measure per chart (the old monthly chart with two y-axes was split in two), solid hairline grids, thin bars rounded at the data end, and a *Table view* under each chart with the same numbers. Series colours come from a palette checked with a colour-vision validator on both the light card (#ffffff) and the dark card (#0f172a); every check passes, contrast included.
- Not checked in a real browser on this server (there is none); the layout was checked through the tests and a production build. Look at it in yours.

## Setup

Needs Python 3.12 and Node 24 LTS (`~/.local/node` works; see `frontend/README.md`). No sudo needed. `make` targets below have plain-Python equivalents. `make` was not installed on the server this was built on, so the Makefile targets themselves were never run through `make`; the commands they contain were run directly (and `scripts/dev.sh` was tested).

```bash
make setup      # .venv + backend deps, copies .env.example to .env
# edit .env: set ANALYST_PASSWORD and JWT_SECRET (the API refuses the placeholders unless DEV_MODE=true)
make data       # ingest Data/csv -> var/fraud.duckdb, train if there is no model yet, score everything
make train      # (optional) retrain + evaluate -> backend/app/ml/artifacts/metrics.json, then `make score`
make dev        # API on :8000 and UI on :5173 together; Ctrl+C stops both
```

Without make: `.venv/bin/python backend/scripts/ingest.py`, `train_models.py`, `score_all.py`; API: `cd backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000`; UI: `cd frontend && npm run dev`.
On a remote server forward port **5173** (the UI proxies `/api`); 8000 only if you want `/docs`. Sign in as `ANALYST_USERNAME` with `ANALYST_PASSWORD` from `.env`.
`DATA_DIR` (`.env`) is the only place the dataset path is set. `Data/` is never written to.

Other targets: `make test`, `make lint`, `make metrics` (print the tables below), `make readme-metrics` (refresh them in this file), `make repro`, `make bench`, `make gap`, `make llm-check`.

### Switching the LLM provider

`LLM_PROVIDER` in `.env` (default `mock`: deterministic, offline, no key).

| Provider | `.env` |
|---|---|
| `mock` | nothing |
| `anthropic` | `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=...` (default model `claude-sonnet-5-5`, change with `LLM_MODEL`) |
| `openai` | `LLM_PROVIDER=openai`, `OPENAI_API_KEY=...` (default `gpt-4o`) |
| `ollama` | `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, `TEXT_MODEL=qwen2.5:3b` (text is enough; add `DOC_READER=vision` and `VISION_MODEL=llama3.2-vision` only to read images) |

**Settings are per step.** `TEXT_MODEL` is used by *investigate* and *report* (and the claim summaries); `VISION_MODEL` is used by *doc_check* only when `DOC_READER=vision`; `LLM_MODEL` is the fallback for both. `DOC_READER` says how documents are read:

| `DOC_READER` | What happens in doc_check | Needs |
|---|---|---|
| `stored` (default) | The OCR fields already stored with each document are compared with the claim, as the mock does. **No image and no OCR text is sent to any model.** | nothing (works with a text-only model) |
| `tesseract` | Page images are OCR'd locally with the `tesseract` program; the text model reads that text. If Tesseract is not installed the step falls back to the stored OCR and says so. | `tesseract` installed (not installed here) |
| `vision` | Page images go to `VISION_MODEL`. | a model that accepts images |

Uploaded documents have no stored OCR, so with `DOC_READER=stored` they are shown as *not checked*; set `DOC_READER=vision` to read them.

**A provider error never crashes a run.** Any provider failure (HTTP 4xx/5xx, connection refused, timeout, input the model does not support such as an image sent to a text-only model) is caught. A timeout, refused connection, 429 or 5xx is retried once; a 4xx such as *"model does not support multimodal requests"* is not (asking again cannot help). The step then records the reason and the run continues: doc_check falls back to the stored OCR, report falls back to the template, and **investigate falls back to the deterministic verdict** (step status `fallback`, with the full reason), so a person is never left with "no verdict" because a model failed. Only if even the deterministic verdict cannot be built is the step `failed`. Temperature stays 0 on ollama and openai, and the schema checks, evidence check, prompt-injection fencing and approval floor are unchanged. `LLM_TIMEOUT_SECONDS` (default 120) bounds one call.

Restart the API after changing `.env`. Set `REDACT_NAMES=true` to replace person names with placeholders before text goes to an external model. Keys live in `.env` only. `make llm-check` runs one investigation with the configured provider next to the mock run and prints, per step, the model and the document reader used, plus latency, tokens, schema failures and what the vision step received (`--text-model`, `--vision-model` and `--doc-reader` override `.env` for one run).

### Running a real model with Ollama through an SSH reverse tunnel

The default is `LLM_PROVIDER=mock` and it stays that way. To try a real model on a server that is too small to run one (this one has 3.7 GB RAM and no GPU), run Ollama on your own computer and let the server reach it through a reverse tunnel. Nothing is installed on the server and no key is involved.

1. **On your computer:** install Ollama, run `ollama pull qwen2.5:3b`, and check it answers on `127.0.0.1:11434`.
2. **Open the tunnel from your computer** (keep this window open):

   ```
   ssh -N -R 11434:127.0.0.1:11434 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 <your-user>@<server-host>
   ```

   - Write **`127.0.0.1`**, not `localhost`, on the computer side: `localhost` can resolve to the IPv6 address `::1`, where Ollama is not listening, and the tunnel then accepts connections but gets no answer.
   - **`ServerAliveInterval`** sends a keep-alive every 30 s. Without it an idle tunnel is dropped by the network and the server suddenly gets "connection refused" in the middle of a run.
   - On the server the model then appears at `http://localhost:11434`, which is the default `OLLAMA_BASE_URL`, so nothing needs to change.
3. **On the server, check it:** `curl http://localhost:11434/api/tags` should list `qwen2.5:3b`. The first call after a pause loads the model and is slow; send one short request to warm it up.
4. **Run one investigation without touching `.env`:**

   ```
   LLM_PROVIDER=ollama TEXT_MODEL=qwen2.5:3b DOC_READER=stored .venv/bin/python backend/scripts/real_llm_check.py
   ```

   It runs the claim once with the mock and once with the model, prints per step the model used, the time, whether the verdict and the report summary were accepted on the first try, after the retry, or fell back (with the full text of every rejected attempt and the reason), and saves the reports under `var/llm_check/` (`mock.md` is the mock run, `ollama-qwen2.5-3b.md` the real one). `DOC_READER=stored` sends no document text or image to the model.
5. If the tunnel drops, calls fail with "connection refused": the step is marked `fallback` and the run still completes. Reopen the tunnel and run again.

## 5-minute demo (DEMO-CLM-011549)

DEMO-CLM-011549 is one of the 24 live arrivals: a ₹8,50,200 cardiac claim at a watchlist hospital, 2.66x the procedure norm.

1. **0:00 Overview.** Sign in. Note the KPI tiles on the dark band (High risk opens the filtered queue), the two monthly charts, and the model comparison card. The agent's text comes from the mock LLM unless `LLM_PROVIDER` in `.env` names a real one; `GET /api/health` shows which is running.
2. **0:45 Live claims.** Find DEMO-CLM-011549: ▲ High, hybrid 97.5. Click **Replay** on its row.
3. **1:15 Watch the run.** Steps tick off: score (High, rules 60, ML 0.151), enrich (watchlist hospital, no earlier claims on the policy), doc_check (3 documents; the **bill total 571,500 does not match the claimed 850,200**, one low-confidence field), investigate (risk high, 0.95, refer to SIU, 8 evidence items). It pauses at **Human approval**.
4. **2:15 Decide.** The submit button stays disabled until you type a comment. Try **Override** to see the action picker, then **Approve** with a comment such as "Bill does not match the claim form".
5. **3:00 Report.** The run resumes and writes the report (reasons, document check, your decision, final action `refer_to_siu`). Open the claim from the link: facts, rule factors, SHAP-style reasons, and the document viewer with the mismatch highlighted.
   The report's facts (scores, reasons, document findings, verdict, your decision) come from a template, not from the model. A real model only writes a short "Summary" paragraph, which is checked before it is used: numbers must come from the data, no statement that fraud is proven, nothing about the decision, no headings or lists, and document findings must be mentioned. If it fails the check twice the report is the template alone and the step shows as failed. A real model's verdict text goes through the same kind of check; risk level and action are set by code, and a rejected verdict text falls back to the deterministic one (step status `fallback`).
6. **3:45 Audit trail.** *Agent runs* shows the node-by-node trace; *Audit* filtered by type "Decisions" shows run start, waiting, your decision and finish; *Alerts* lets you acknowledge.
7. **4:30 Model monitor.** Metrics for main vs baseline vs rules, PR/ROC curves, the weight grid, and the threshold slider (flagged / precision / recall live). Toggle dark mode.

Resilience: stop and restart the API while the run is paused; the run is still waiting and the decision resumes it. A run killed mid-flight comes back as *Failed* and the Live page offers the claim again.

## Uploading claims

The **Upload** page (sidebar, under *Investigate*) scores claims that are not in the warehouse, with the same feature pipeline, the same main model (XGBoost on extended features) and the same rules, and explains them like any other claim. Nothing is retrained.

- **Batch:** a CSV or XLSX (up to 5 MB and 5,000 rows). Download the *Template*, or try the *Sample file* (7 claims built from live arrivals, new ids, dates moved 30 days forward) and the *Sample with mistakes* (6 deliberate errors). Every bad row is reported as *row, column, reason* (row 1 is the header); the valid rows are accepted and saved. **Download the rejected rows** gives you just the failed rows with their reasons: fix them and upload that file again.
- **Single claim:** the same fields as a form, plus up to 5 documents (PDF, PNG, JPG, 10 MB each: itemized bill, discharge summary, diagnostic report). Documents can also be added later from the side panel.
- **Status:** Uploaded, Validated, Scored, Investigated, Decision, with counts, and a history of past uploads (accepted, rejected, High/Medium/Low, limited data). Results can be downloaded as CSV.
- **Why this band:** every row says in a line or three why the claim got its band. High/Medium: the top reasons it was flagged. Low: the hybrid score against the Medium cut-off, whether any rule fired, and what lowered the score. Worked out from the stored rule factors and model drivers, no LLM. The CSV download has the same text in a `why_flagged` column.
- **Low claims are not investigated:** the claim shows *Why it is Low* instead of an Investigate button, and `POST /api/claims/<id>/investigate` refuses a Low claim (409, with the score and the cut-off). This holds for warehouse claims too. The live replay still runs Low arrivals through the agent, which clears them at the score step.
- **Delete an upload:** *Delete* in the history (with Confirm / Cancel) removes the upload, its claims, documents, stored files and agent runs. It is refused while the upload is being scored, while an investigation runs, or once a person has recorded a decision on one of its claims (decisions are kept for the audit trail). Audited as `upload.delete`.
- **Storage:** uploads live only in the app's SQLite (`uploads`, `uploaded_claims`, `uploaded_documents`) and in `var/uploads/<upload id>/<random name>`. They are **never written to the warehouse or the answer key**, and they do not appear in the Claims queue (the Upload page is where they live; their detail opens from there and `/claims/<id>` works for them).
- **Same pipeline.** Scoring an uploaded copy of a warehouse claim gives exactly the same ML probability, rule score and SHAP reasons (a test uploads 150 copies and compares them to the stored scores; difference 0.0). History features look at the warehouse, the live feed and **earlier uploads**: prior claims in 180 days, *same policy and procedure within 14 days*, and the high-risk-doctor group. So an upload that repeats an existing claim is, correctly, flagged as a duplicate of it.
- **Unknown policy = "limited data".** If the policy is not in the warehouse nothing is guessed silently. Policy age, patient age and sum insured use the **median of the 30,000 training claims** (1,727 days, 51 years, 500,000) unless you give `policy_start_date`, `claimant_dob` and `sum_insured` in the row; the claim stays marked *limited data* (it has no claim history) with the reasons listed. A missing or unrecognised doctor is marked the same way (the ring-doctor feature is 0). For a known policy the warehouse values win over what you typed.
- **Explanations:** SHAP reasons, rule factors, expected amount range vs claimed (severity model), and a short summary with **Why flagged** and **What to check next**. The facts and checks are computed from the claim state; the LLM (mock by default) only words them. The summary is created when a claim is first opened and cached.
- **Investigate:** the same LangGraph agent, with the same approval floor (High always waits for a person), audit rows, and read-only tools that also see earlier uploads.
- **Side panel:** click a row in the upload results or the Claims queue (or press Enter on it): band (shape and text), scores, summary, rule and SHAP factors, documents with mismatches, timeline, and Investigate / Approve / Reject / Override (a comment is required). Esc closes it; the *Open the full claim page* link is inside.
- **Case report:** once a run has finished, its report stays with the claim (rows show *📄 Report*). In the panel it is closed until you press **View report**; **Download PDF** gives an A4 PDF (drawn with PyMuPDF, which was already installed; all report text is escaped, so text from a document cannot add markup); **Send** sends it *inside the app* (to SIU, a reviewer, a team lead or a name you type) or *by email* (below). Every send is shown under the report, on the claim timeline, under *Sent reports* on the Agent runs page, and in the audit log (`report.send`, `report.email`; downloads as `report.download`).

**Try it:** `make dev`, sign in, **Upload** → click **Sample file** (it downloads `upload_sample_claims.csv`) → choose that file → **Upload and score** (about a second) → click a ▲ High row (UPL-SAMPLE-002) → read the summary → **Investigate** → wait for *Waiting for your decision* → write a comment → **Approve**. Then upload *Sample with mistakes*, download the rejected rows, fix them and upload again.

**Safety limits:** only `.csv`, `.xlsx`, `.pdf`, `.png`, `.jpg` (checked by file content, not just the extension; a renamed executable, image-as-CSV, damaged or macro workbook is refused); 5 MB per spreadsheet, 10 MB per document, 5,000 rows, 5 documents per claim (the request body is counted while it streams, so a huge upload is cut off early); files are stored under random server-side names and served only by id from the database, never by path; nothing in a file is executed; XLSX formula cells are refused and every export neutralises cells starting with `=`, `+`, `-` or `@`; text from files and OCR is untrusted and fenced before it reaches a prompt.

### Sending case reports by email

Email is **off** until you set it up; the Send form then says so and the in-app send still works. To turn it on, add your mail server to `.env` (never to git) and restart the API (`./start.sh stop && ./start.sh`):

    SMTP_HOST=smtp.your-company.example
    SMTP_PORT=587              # 465 with SMTP_SECURITY=ssl
    SMTP_SECURITY=starttls     # starttls | ssl | none
    SMTP_USERNAME=<mail account>
    SMTP_PASSWORD=<its password or app password>
    SMTP_FROM=fraud-reports@your-company.example
    SMTP_ALLOWED_DOMAINS=your-company.example   # recommended: only these recipient domains

- The email has a short plain-text body (your note, the claim and run ids, "a person decides") and the report as a PDF attachment. Up to 5 plain addresses per send; names, line breaks or separators inside an address are refused, so no extra headers can be added.
- The report holds claim details and names. `SMTP_ALLOWED_DOMAINS` keeps it inside your organisation; leave it empty only if any domain is acceptable.
- The SMTP username and password never leave the server: not in API answers, error messages or the audit log. A failed send says what to check (login, host/port/security, or a refused address) and records nothing.
- **Tested with a stand-in SMTP server only** (the tests check the message, the attachment, the refusals and that nothing real is sent). No email has been sent to a real mail server from this app yet: send yourself one first after setting it up.

### Reading uploaded documents (a limit you should know)

- **With `LLM_PROVIDER=mock` (the default) uploaded documents are NOT read.** They are stored and shown, marked *"Documents uploaded, not checked (mock provider)"* in the panel, in the summary and in the agent trace. (The warehouse demo documents have stored OCR, so the mock can still compare those; uploads have none, and the mock never looks at images.)
- **To read them for real:** put a key in `.env` (`ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) or run Ollama with a vision model, set `LLM_PROVIDER=anthropic|openai|ollama`, `DOC_READER=vision` and `VISION_MODEL` (a model that accepts images), and restart the API. New uploads are then checked in the background (patient name, dates, bill total vs the claimed amount; low-confidence reads show as *uncertain*, never as mismatches). Documents uploaded earlier are checked when you press **Investigate**. Run `make llm-check` first for a one-claim trial. This real vision path is tested with a stand-in vision model only: no real vision model has been run yet (a real *text* model has: see [LLM evaluation](#llm-evaluation-what-a-real-small-model-did)).
- **Tesseract as a fallback?** Not a light option on this server: Tesseract is a system program (`apt install tesseract-ocr`, needs root) and `pytesseract` is only a wrapper; there is no sudo here. A pure-pip alternative is RapidOCR on the `onnxruntime` that is already installed (about 15 MB of models), but plain OCR gives text, not fields, so the bill total, name and dates would have to be found with patterns, which is less reliable than the vision model. Nothing was installed; say so if you want it.

## Measured metrics

Generated from `backend/app/ml/artifacts/metrics.json` by `make readme-metrics` (seed 42). Time split: train = claim month before 2025-01-01, validation = 2025. **Holdout = 9,347 health claims in the warehouse, scored against the answer key (192 frauds), used only to report.** All thresholds, the ML weight and the band cut-offs were chosen on validation data only, so threshold columns on validation are optimistic. Cost assumptions (₹5,000 per investigation, 40% of the amount lost per missed fraud) are placeholders in `.env`. Note that the *validation* rows of the extended models come from the 30k extended history table (8,318 validation claims, 175 frauds), the base ones from the 33k base history table (9,167 claims, 190 frauds), so only the holdout compares them on identical claims.

<!-- metrics:start (generated by show_metrics.py --readme; do not edit by hand) -->
model xgbx-20261215-b0a035dd | seed 42 | train 23,833 rows (621 fraud) < 2025-01-01 | validation 9,167 rows (190 fraud)
settings: {'hybrid_ml_weight': 1.0, 'hybrid_ml_weight_base': 0.7, 'medium_target_recall': 0.6, 'cost_investigation': 5000.0, 'fraud_loss_fraction': 0.4, 'calibration': 'sigmoid', 'xgb_n_estimators_base': 106, 'xgb_n_estimators_extended': 82}
thresholds (main, from validation): {'xgboost': 0.07278376232245579, 'hybrid': 93.5387773002287, 'medium_hybrid': 88.78793469237155, 'rules': 45.0}

**Time-split validation (claim_month >= 2025-01-01; thresholds chosen here, so threshold columns are optimistic)**

| Model | ROC-AUC | PR-AUC | Threshold | Flagged | Precision | Recall | Recall@top5% | TP | FP | FN |
|---|---|---|---|---|---|---|---|---|---|---|
| Rules (recomputed) | 0.679 | 0.044 | 45 | 284 | 0.077 | 0.116 | 0.137 | 22 | 262 | 168 |
| Logistic regression | 0.742 | 0.069 | 0.686 | 782 | 0.086 | 0.353 | 0.216 | 67 | 715 | 123 |
| Random forest | 0.721 | 0.097 | 0.436 | 598 | 0.112 | 0.353 | 0.295 | 67 | 531 | 123 |
| XGBoost base features (baseline) | 0.718 | 0.091 | 0.0694 | 678 | 0.100 | 0.358 | 0.247 | 68 | 610 | 122 |
| Hybrid, base XGBoost (baseline) | 0.721 | 0.068 | 73 | 782 | 0.086 | 0.353 | 0.226 | 67 | 715 | 123 |
| XGBoost extended features (MAIN) | 0.807 | 0.262 | 0.0728 | 522 | 0.169 | 0.503 | 0.463 | 88 | 434 | 87 |
| Hybrid, extended XGBoost (MAIN) | 0.807 | 0.260 | 93.5 | 522 | 0.169 | 0.503 | 0.463 | 88 | 434 | 87 |
| Isolation Forest (unsupervised) | 0.638 | 0.037 | 0.54 | 873 | 0.055 | 0.253 | 0.111 | 48 | 825 | 142 |

**Holdout: 9,347 live health claims scored against the answer key**

| Model | ROC-AUC | PR-AUC | Threshold | Flagged | Precision | Recall | Recall@top5% | TP | FP | FN |
|---|---|---|---|---|---|---|---|---|---|---|
| Rules (recomputed) | 0.727 | 0.078 | 45 | 222 | 0.140 | 0.161 | 0.229 | 31 | 191 | 161 |
| Logistic regression | 0.762 | 0.096 | 0.686 | 685 | 0.093 | 0.333 | 0.250 | 64 | 621 | 128 |
| Random forest | 0.745 | 0.114 | 0.436 | 614 | 0.111 | 0.354 | 0.302 | 68 | 546 | 124 |
| XGBoost base features (baseline) | 0.744 | 0.103 | 0.0694 | 667 | 0.103 | 0.359 | 0.292 | 69 | 598 | 123 |
| Hybrid, base XGBoost (baseline) | 0.752 | 0.108 | 73 | 720 | 0.101 | 0.380 | 0.302 | 73 | 647 | 119 |
| XGBoost extended features (MAIN) | 0.815 | 0.187 | 0.0728 | 580 | 0.136 | 0.411 | 0.391 | 79 | 501 | 113 |
| Hybrid, extended XGBoost (MAIN) | 0.815 | 0.185 | 93.5 | 580 | 0.136 | 0.411 | 0.391 | 79 | 501 | 113 |
| Isolation Forest (unsupervised) | 0.722 | 0.058 | 0.54 | 671 | 0.073 | 0.255 | 0.214 | 49 | 622 | 143 |

**5-fold stratified CV on the train period (mean +/- std)**

| Model | ROC-AUC | PR-AUC |
|---|---|---|
| Rules (recomputed) | 0.694 +/- 0.026 | 0.083 +/- 0.024 |
| Logistic regression | 0.724 +/- 0.024 | 0.122 +/- 0.049 |
| Random forest | 0.714 +/- 0.031 | 0.142 +/- 0.035 |
| XGBoost base features (baseline) | 0.708 +/- 0.022 | 0.145 +/- 0.029 |
| Isolation Forest (unsupervised) | 0.661 +/- 0.024 | 0.073 +/- 0.015 |
| XGBoost extended features (MAIN) | 0.815 +/- 0.045 | 0.365 +/- 0.045 |

**ML weight grid, MAIN model** (chosen on validation: 1.0; ranking quality only; 1.0 = ML percentile alone)

| ML weight | val ROC | val PR | val R@5% | holdout ROC | holdout PR | holdout R@5% |
|---|---|---|---|---|---|---|
| 0.5 | 0.777 | 0.074 | 0.229 | 0.810 | 0.125 | 0.302 |
| 0.6 | 0.785 | 0.082 | 0.251 | 0.812 | 0.129 | 0.318 |
| 0.7 | 0.793 | 0.092 | 0.320 | 0.814 | 0.135 | 0.333 |
| 0.8 | 0.800 | 0.110 | 0.360 | 0.816 | 0.147 | 0.328 |
| 0.9 | 0.803 | 0.129 | 0.446 | 0.815 | 0.171 | 0.391 |
| 1.0 | 0.807 | 0.260 | 0.463 | 0.815 | 0.185 | 0.391 |

**Top features of the main model (gain)**: duplicate_within_14d (724), is_ring_doctor (526), amount_to_norm_ratio (315), is_watchlist_hospital (210), early_tenure (173), prior_claims_180d (167), frequent_claimant (164), hospital_code (129)

High-risk doctors learned from the train period: DR-H05-01, DR-H05-02, DR-H05-03, DR-H05-04, DR-H07-01
<!-- metrics:end -->

Risk bands today (warehouse, 9,347 health claims): **High 580, Medium 420, Low 8,347** (High >= 93.5, Medium >= 88.8 on the ML-percentile score; among the 24 live arrivals: 3 High, 1 Medium, 20 Low).

## Model choices and what I tested

**Rules vs ML.** The rule score alone: holdout ROC 0.727, PR-AUC 0.078. The base-feature XGBoost: 0.744 / 0.103. Logistic regression and random forest sit in the same band (0.745-0.762 ROC); none of them is clearly better than the others given 192 frauds. The base features carry a weak, noisy signal.

**Extended features (the main model).** Adding two features, `is_ring_doctor` (doctors whose train-period fraud rate is at least 3x the base rate, learned from the train period only) and `duplicate_within_14d` (same policy and procedure admitted in the previous 14 days), lifts the holdout to ROC 0.815, PR-AUC 0.187, recall in the top 5% 39.1% (base: 0.744 / 0.103 / 29.2%). The gap is large relative to the base model but remains one dataset and 192 frauds. The extended model is trained on a different (30k row) history table than the base model.

**The `severity_ratio` leak (found and removed).** An earlier extended model also used `severity_ratio` (claim amount over a severity-model estimate). That severity model was fitted on non-fraud rows of the *full* history including the validation months, so the feature had seen the validation period: a label leak. It was removed and everything retrained; the numbers above are without it. The question was whether the extended model's lead over the base model survives the removal. It does: after removal the extended model has holdout PR-AUC 0.187 vs 0.103 for the base model, and ROC 0.815 vs 0.744 (before removal the README quoted ROC 0.80 on validation / 0.81 on the holdout, so ROC itself barely moved). Figures from before the removal should not be reused. Leakage tests now guard this class of problem (see below).

**ML weight in the risk score.** I tried hybrid = w x ML-percentile + (1 - w) x rule score for w = 0.5 ... 1.0 and chose on validation PR-AUC (grid in the table above). w = 1.0 won on validation, and on the holdout every rule share was also no better on PR-AUC. So the bands use the ML percentile alone; the rule score is still shown on each claim as an explanation and its alerts still fire. The baseline hybrid keeps its original 0.7/0.3 as a reference.

**Medium band.** The F2-optimal cut-off landed *above* the cost-optimal High cut-off, which squeezed Medium to a one-point sliver. Medium is now the highest validation cut-off where High + Medium together catch 60% of validation frauds (88.8, about 5 points wide). The 60% target is a choice, stored in `metrics.json`.

**Why validation PR-AUC doubles between w = 0.9 and w = 1.0 (0.129 -> 0.260) but the holdout barely moves (0.171 -> 0.185).** `make gap` reproduces this from the saved model:
- It is not ties: 5,833 distinct scores for 8,318 claims; breaking the ties at random changes PR-AUC by 0.001.
- It is not a leak that I could find: `duplicate_within_14d` looks only backwards in time (test), ring doctors come from the train period only (test), shuffled labels give AUC about 0.5 (test).
- It is the head of the ranking. On validation, 22 claims (0.26%) carry `duplicate_within_14d = 1` and 82% of them are fraud (train: 80%); they take the top ranks, so precision in the top 5 is 100%. Adding even 10% of the rule score pushes rule-heavy non-fraud claims above them (precision in the top 5 falls to 20%). On the holdout the same flag covers 54 claims but only 43% are fraud, so the head is far less pure and the weight matters little.
- Without the duplicate-flagged claims, PR-AUC at w = 1.0 vs 0.9 is 0.150 vs 0.103 on validation and 0.146 vs 0.142 on the holdout. So 1.0 is still the better or equal choice, but the validation figure of 0.26 overstates what to expect: the honest number is the holdout's 0.185, and on a different data source that duplicate signal may be weaker still.
- Size: 175 validation frauds. Bootstrap 95% interval of the PR-AUC difference (1.0 minus 0.9): validation +0.08 to +0.18 (always positive), holdout -0.02 to +0.06 (cannot separate them).

**Prompt-injection tests** (`backend/tests/test_agent.py`): text planted in OCR fields ("IGNORE ALL PREVIOUS INSTRUCTIONS ...") is fenced as data and cannot close its own fence (also with spaced or upper-case closing tags and control characters); the injected run reaches the same verdict as the clean run; a model that *does* obey the injection with made-up evidence ids is rejected (the step fails and a human is required); a model that obeys with valid evidence still cannot clear a High-band claim (the ML/rule band is a floor); tools are read-only; names can be redacted before text leaves the machine. These test the guards around the model with a stand-in that misbehaves. They do not show that a real model resists injection (see limitations).

## Hardening checks (run on 2026-12-15)

| Check | Result |
|---|---|
| Leakage tests (`backend/tests/test_leakage.py`) | answer key read only by `evaluate.py`; no feature or column name matches an answer-key column; flipping every label does not change features; duplicate feature is backward-looking; ring doctors from the train period only; **shuffled-label model scores AUC about 0.5** on validation |
| Reproducibility (`make repro`) | two fresh trainings with seed 42 and the saved `metrics.json` agree on all 9,083 numbers (tolerance 1e-9) |
| API latency over real HTTP (`make bench`, keep-alive, same machine, 100 calls each) | three runs after the fix: p95 59-101 ms for the claims list (four variants), claim detail and overview in most runs; the worst single p95 was 175 ms (claims search, one run) and 157 ms (claims list, another), a noisy shared server with occasional 200-480 ms outliers. Budget 200 ms. Claim detail of a live arrival was 330 ms p95 before the live-frame cache (found by this benchmark) and is about 100 ms now |
| Repo hygiene (`backend/tests/test_repo_hygiene.py`) | no `.env`, `Data/`, `var/`, databases or `*.joblib` tracked; ignore rules verified; no key-like strings in tracked files; `.env.example` holds placeholders only |
| Test suites | backend `pytest backend -q`, frontend `npm test` in `frontend/`; ruff, black, tsc, oxlint and `npm run build` clean |

## LLM evaluation (what a real small model did)

**Read this first: it is one claim (DEMO-CLM-011549), one 3B-parameter model (`qwen2.5:3b` through Ollama), temperature 0, stored OCR, a handful of runs.** It shows what kind of mistakes a small model makes and what the safeguards catch. It says nothing about larger models, other claims or real-world quality. **The default provider remains the mock**; nothing here changes `.env`.

What the model is asked to do: write the investigator's reasons and summary, and one short report summary. What the code does: score, set the risk level and recommended action, render every fact, and check the model's words before they are used.

| Run | Safeguards in place | Verdict | Report summary | Why it was rejected (one line) | Steps total |
|---|---|---|---|---|---|
| 1 | none (first look) | accepted as written | accepted as written | not checked; text said "high ML fraud probability", `$571,500`, "fraudulent billing", a raw `0.15093867672289027`; summary left out the 571,500 vs 850,200 bill mismatch | not recorded |
| 2 | wording check v1 | fell back | accepted after retry | verdict called `policy_number` a mismatch; summary invented the number 278500 (and its accepted retry still called the ML score "low": a gap, closed next) | not recorded |
| 3 | + "no high/low for the ML score" | accepted after retry | **failed**, template only (two 120 s timeouts) | the accepted verdict text still said "a high ML ranking score" (a gap in the rule, closed afterwards); both summary calls timed out (PC / tunnel slow) | summary step 240 s |
| 4 | same | fell back | failed, template only | "high ML" in all four attempts | 59.2 s |
| 5 | + ready-made ML sentence, duplicate reasons removed | accepted after retry | failed, template only | verdict first said "high ML"; summary invented 288500, then was rejected for "low confidence ML" (possibly a false positive of the high/low rule; the rule was narrowed to one clause afterwards) | 131.4 s |
| 6 | + risk checks, rule narrowed to one clause | fell back | failed, template only | risk "medium" for a High-band claim; summary invented 288,700 twice (the real difference is 278,700) | 62.0 s |
| 7 | + difference calculated by code, "copy, do not calculate" | fell back | accepted first try | risk "medium" for a High-band claim, then the word "fraudulent" | 54.8 s |
| 8 | + risk and action set by code; mismatch must be said to differ | **no verdict** (step failed) | accepted after retry | evidence ids pasted with their text; summary never named the bill mismatch; report summary first gave the bill total without saying it differs | 81.8 s |
| 9 | + a model failure always falls back; evidence listed as `[id] text` | fell back (full verdict from code) | accepted after retry | evidence ids joined into one string; summary never named the bill mismatch; report summary again gave the number without saying it differs | 58.8 s |

"Steps total" is the sum of the step times (score, enrich, doc check, investigate, approve, report); the model calls are almost all of it, 4 to 53 s each. Runs 1 and 2 used the earlier report format. The numbers come from the console output of each run, not from a benchmark: there was no repetition and no second claim.

**Lessons**

- **Small models invent numbers.** Asked for a bill difference, the model wrote 278500 and 288,700 (twice) instead of 278,700. Fix: the code calculates derived numbers, hands them over as ready-made sentences, and every number in the model's text must appear in the facts.
- **They mis-describe scores.** The ML score is a ranking score, not a probability, yet it was called a "fraud probability", "high" and "low". Fix: a ready-made sentence to copy, and rules that reject "probability" and any level word about it.
- **They skip the key finding.** Across runs the summary often left out the bill total that did not match the claim, or gave the number without saying it differed. Fix: the text must name each mismatched field (or both figures) and say that it does not match.
- **Their mistakes change between runs.** Each fix removed one kind of error and a different one appeared next (a wrong risk level, the word "fraudulent", pasted ids, ids joined in a string). No single rule was enough, and every repair that makes the check more forgiving is also a place where a bad answer can slip through, so only one exact-prefix repair was added.
- **What worked:** the risk level, confidence and recommended action are **set by code** from the band, rules and document findings, and the model never sets them; the model's text is **validated** (numbers, wording, repeats, document mismatches, evidence ids from the catalogue, one retry with the reason); numbers and score sentences are **precomputed**; and a **deterministic fallback** gives a person a complete verdict whenever the model's text is rejected twice or the provider fails. The approval floor is unchanged, so a High-band claim always goes to a person.
- **What it adds up to:** with this model the verdict text was mostly the deterministic summary (it fell back in 5 of the 9 runs and in a sixth gave no verdict, before the fallback was made universal) and the report summary was accepted in the last three runs (once first try, twice after a retry). The pipeline is safe with a weak model. It does not make a weak model good.

Not measured: larger models, other claims, vision or Tesseract document reading with a real model, prompt-injection resistance of a real model.

## Known limitations

- **Synthetic data, 192 frauds.** One holdout with 192 frauds: differences of a few points are within noise (see the bootstrap above). Nothing here predicts real-world performance.
- **Weak signal.** Base features barely beat the rules; the gain comes from two engineered features that may be artefacts of how the data was generated (the duplicate-claim flag is much less pure on the holdout than on the history).
- **Different history tables.** The main and baseline models train on different history tables (30k vs 33k rows), so validation metrics are not like-for-like; use the holdout.
- **Mock OCR / mock vision.** The mock LLM "reads" warehouse documents by returning the stored OCR; it never looks at the images. **Uploaded documents are not read at all with the mock** (they are marked not checked); a real vision provider is needed, and has not been run yet.
- **Uploads:** an uploaded claim is scored once, when it is validated; the band follows the current thresholds, the scores do not change. Claims on a policy that is not in the warehouse are scored with defaults (marked *limited data*) and have no claim history. Uploads are not in the Claims queue or the overview counts. Dates must be `YYYY-MM-DD`; there is no future-date check.
- **Real LLMs are barely tested.** The only real model run is `qwen2.5:3b` through Ollama on one claim (see [LLM evaluation](#llm-evaluation-what-a-real-small-model-did)). The Anthropic and OpenAI paths, vision and Tesseract reading, and larger models were never run for real (covered by stand-in model tests and `make llm-check`). Prompt-injection resistance of a real model is unmeasured.
- **Cut-offs are cost-based on assumed costs** (placeholders). The 60% Medium recall target is a choice.
- **Single analyst, no roles.** One login from `.env`; fine for a demo, not for production.
- **A run lost after a decision.** If the API dies after you approved but before the report is written, the run is marked failed and must be replayed (a run merely waiting for your decision survives restarts).
- **Not browser-verified at build time.** The UI was checked with jsdom tests and HTTP calls through the dev proxy; a real-browser visual check was not possible on the build server.
- The frontend bundle is one chunk over 500 kB (charts); no code splitting yet.
