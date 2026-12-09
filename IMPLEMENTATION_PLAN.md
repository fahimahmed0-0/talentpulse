# Structural & Implementation Plan: TalentPulse (Job Market Intelligence Platform)

> [!NOTE]
> **Target Location:** `c:\FAHIM\job-market-intelligence`
> **Target Resume Positioning:** Full-Stack / AI Engineer & Data/Analytics Engineer
> **Market Scope:** India (`INR`) + Global Remote (`USD`) across **SWE / Full-Stack**, **AI / ML**, and **Data / Cloud** roles
> **Zero-Cost Guarantee:** `$0/month` via GitHub Actions (public repo) + Vercel Hobby + Hugging Face (Spaces + Datasets) + free API tiers. Local runs need **no keys at all** (history kept on disk, Adzuna skipped, LLM replaced by templates).
> **Revised:** 2026-12-09. Fixes persistent history, backend hosting, salary data coverage, data rights and API abuse protection; cuts duplicate tooling; reorders phases so the daily ingest job starts in week 1.

---

## 1. Verified Local Environment & Tooling Strategy

Verified on your Windows workstation:
* **Node.js `v24.14.0` / `npm 11.9.0`**: used for the Next.js TypeScript frontend.
* **`uv 0.11.7`**: manages an isolated **Python 3.12** virtual environment (`.venv`) instead of system Python `3.14.3`, so `duckdb`, `dbt-duckdb`, `lightgbm`, `shap`, `fastembed` and `networkx` install from pre-built wheels. `gliner` (pulls in PyTorch) sits in an optional `discovery` dependency group and is never installed in CI or the backend image.
* **Git `2.53.0`**: source control & GitHub Actions automation.
* **No local Docker runtime:** local development runs natively (`uvicorn` + `next dev` + local DuckDB/Parquet). The only Dockerfile is `backend/Dockerfile`, which Hugging Face Spaces builds remotely. No `docker-compose.yml` (no Postgres to run).

---

## 2. System Architecture

```mermaid
flowchart TB
    subgraph Sources["1. Free Data Sources (keyless unless marked)"]
        S1["6 ATS JSON Feeds<br/>(Greenhouse, Lever, Ashby,<br/>SmartRecruiters, Workable, Recruitee)"]
        S2["Job Board APIs<br/>(Himalayas, Remotive,<br/>Adzuna IN/US - free key)"]
        S3["Enrichment<br/>(Frankfurter FX, favicon service,<br/>O*NET/ESCO one-time download)"]
    end

    subgraph Pipeline["2. Daily Pipeline (GitHub Actions cron / uv)"]
        P0["Job History State<br/>(private HF Dataset;<br/>local disk fallback)"]
        P1["dlt Ingestion<br/>(today's Bronze Parquet)"]
        P2["DuckDB + dbt Core<br/>(history merge, dedupe, seniority/location,<br/>salary + FX, taxonomy skills, dbt tests)"]
        P3["ML & Graph Workers<br/>(Ridge / LightGBM, staleness score,<br/>NetworkX NPMI + Louvain, FastEmbed)"]
        P4["Public Gold Exports<br/>(derived JSON/Parquet, no JD text)"]
        P5["Private Artifacts<br/>(embeddings, model, JD snippets)"]
    end

    subgraph Serving["3. Zero-Cost Serving"]
        B1["Static Gold JSON<br/>+ DuckDB-Wasm job table (lazy-loaded)"]
        B2["FastAPI on HF Spaces<br/>(salary simulator, posting checker,<br/>NumPy cosine + BM25, SSE copilot)"]
        B3["Optional LLM<br/>(one OpenAI-compatible client,<br/>Groq default; template fallback)"]
    end

    subgraph Frontend["4. Next.js App Router UI (Vercel Hobby)"]
        UI1["Market Pulse + Dual INR/USD"]
        UI2["Salary Simulator"]
        UI3["Skill Constellation (ECharts graph)"]
        UI4["Hiring Velocity & Stale Roles"]
        UI5["Resume-to-Market Copilot"]
    end

    Sources --> P1 --> P2
    P0 <--> P2
    P2 --> P3
    P3 --> P4 --> B1 --> Frontend
    P3 --> P5 --> B2 --> Frontend
    B3 <--> B2
```

---

## 3. Repository Structure

```text
job-market-intelligence/
├── .github/
│   └── workflows/
│       ├── ci.yml                        # ruff, pytest, dbt build on fixture data, tsc, lint, next build
│       └── daily_ingest.yml              # Cron: pull state -> ingest -> dbt -> ML -> push state/artifacts -> commit Gold
├── config/
│   ├── companies_registry.json           # India & global ATS tokens + company_domain (the company key)
│   ├── skills_taxonomy.json              # Canonical skills & aliases, built once from O*NET/ESCO
│   └── settings.py                       # Pydantic settings (.env optional, safe local defaults, MIN_SEGMENT_N=30)
├── pipeline/
│   ├── ingestion/
│   │   ├── ats_clients.py                # Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee
│   │   ├── board_clients.py              # Himalayas, Remotive, Adzuna (skipped when no key)
│   │   ├── enrichment_clients.py         # Frankfurter FX
│   │   ├── state_store.py                # Pull/push history state: private HF Dataset, or data/state/ locally
│   │   ├── check_registry.py             # Flags ATS tokens that now 404 or return 0 jobs
│   │   ├── run_ingestion.py              # dlt orchestrator -> today's Bronze Parquet + per-source counts
│   │   └── local_jobspy_enrich.py        # Optional local-only exploration; output never enters published Gold
│   ├── dbt_project/
│   │   ├── dbt_project.yml
│   │   ├── profiles.yml
│   │   ├── seeds/                        # role_family_patterns, seniority_patterns, location_aliases, fx_fallback
│   │   ├── models/
│   │   │   ├── bronze/                   # External Parquet source views (today's pull + previous state)
│   │   │   ├── silver/                   # stg_jobs, int_job_history, int_deduped_jobs, int_salaries_fx, int_job_skills
│   │   │   └── gold/                     # mart_market_pulse, mart_skill_demand, mart_company_velocity
│   │   └── tests/                        # Singular data-quality tests (salary bounds, nulls, history invariants)
│   ├── ml/
│   │   ├── build_taxonomy.py             # One-time: O*NET/ESCO downloads -> config/skills_taxonomy.json
│   │   ├── skill_extractor.py            # Taxonomy alias matcher (daily path)
│   │   ├── discover_skills.py            # Optional local GLiNER run that proposes new aliases for manual review
│   │   ├── salary_model.py               # Ridge on log(salary) vs LightGBM + SHAP, GroupKFold by company
│   │   ├── ghost_scorer.py               # Staleness heuristic: days open, repost count, vagueness (0-100)
│   │   ├── skill_graph.py                # NetworkX NPMI co-occurrence + Louvain clusters + centrality
│   │   ├── embedder.py                   # FastEmbed (BAAI/bge-small-en-v1.5) -> private artifacts
│   │   └── run_ml.py                     # ML + export runner -> frontend/public/data/ and private artifacts
│   └── run_all.py                        # Single CLI entrypoint: pull state -> ingest -> dbt -> ML -> export -> push
├── backend/
│   ├── app/
│   │   ├── main.py                       # FastAPI, CORS, per-IP rate limits (slowapi), body-size caps, artifact load
│   │   ├── routers/
│   │   │   ├── market.py                 # Health, sync metadata, search/filter endpoints
│   │   │   ├── salary.py                 # What-if salary simulator endpoint
│   │   │   ├── ghost.py                  # Paste-a-JD posting checker (vagueness + "seen before?" lookup)
│   │   │   └── copilot.py                # Resume PDF/text parser, hybrid matcher & SSE stream
│   │   └── services/
│   │       ├── vector_store.py           # Hybrid NumPy cosine + BM25 (bm25s) over in-memory artifacts
│   │       ├── pii_redactor.py           # Strips name, email, phone, address, links before any LLM call
│   │       └── llm_client.py             # One OpenAI-compatible client (LLM_BASE_URL) + template fallback
│   ├── Dockerfile                        # Hugging Face Spaces image (no torch / GLiNER)
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── app/                          # Next.js App Router pages (5 tabs + layout)
│   │   ├── components/
│   │   │   ├── layout/                   # Top nav, Global Filter Bar (Role/Region/INR-USD/Sync Badge)
│   │   │   ├── pulse/                    # shadcn KPI cards, ECharts trends, lazy TanStack + DuckDB-Wasm job table
│   │   │   ├── salary/                   # Skill-association simulator & boxplots (with n shown)
│   │   │   ├── graph/                    # ECharts graph Skill Constellation & bridge-skill explorer
│   │   │   ├── radar/                    # Stale & reposted roles (with evidence) + paste-a-JD checker
│   │   │   └── copilot/                  # Resume uploader, 1-click Demo Personas, gap roadmap & streaming chat
│   │   ├── lib/
│   │   │   ├── duckdb.ts                 # @duckdb/duckdb-wasm, dynamically imported by the job table only
│   │   │   ├── api.ts                    # Typed FastAPI client
│   │   │   └── formatters.ts             # INR (LPA/₹) & USD ($k) formatters
│   │   └── types/                        # Shared TypeScript interfaces
│   ├── public/data/                      # Daily derived Gold exports + sync_meta.json (no JD text)
│   ├── e2e/                              # Playwright E2E smoke tests
│   └── package.json
├── tests/
│   ├── unit/                             # Ingestion parsers, salary parser, seniority/location rules, FX, PII redactor
│   ├── integration/                      # Pipeline contract tests & FastAPI TestClient suite (incl. rate limits)
│   ├── fixtures/rag_labels.jsonl         # 20-30 hand-labeled resume -> relevant job pairs
│   └── eval_rag.py                       # Recall@10 / MRR on the labeled set
├── docs/
│   ├── architecture.md                   # Design decisions, trade-offs, coverage limits & data-rights notes
│   └── assets/                           # Screenshots & demo GIF placeholders
├── .env.example                          # ADZUNA_APP_ID/KEY, HF_TOKEN, HF_STATE_REPO, LLM_BASE_URL/API_KEY/MODEL
├── pyproject.toml                        # uv workspace, Python 3.12; groups: pipeline, ml, api, discovery, dev
└── README.md
```

---

## 4. Data Model & Medallion Architecture (`Bronze -> Silver -> Gold`)

### 4.0 Where Data Lives

| Data | Location | Public? |
|---|---|---|
| Today's raw pull (Bronze) | `data/bronze/<source>/YYYY-MM-DD/` on the runner or local disk; discarded in CI after the run | No |
| History state: `job_history.parquet` (one row per job) + `job_descriptions.parquet` (one row per `content_hash`) | Private HF Dataset (`HF_STATE_REPO`); `data/state/` locally | No |
| Embeddings, salary model, JD snippets for RAG | Same private HF Dataset; backend downloads at startup with a read token | No |
| Derived Gold exports (JSON marts, `jobs.parquet`, `sync_meta.json`) | `frontend/public/data/`, committed by the daily job (also keeps the repo active so GitHub doesn't disable the cron after 60 idle days) | Yes |

Descriptions are stored only when their `content_hash` is new, so the state grows by new postings, not by daily copies.

### 4.1 Bronze Layer (`data/bronze/<source>/YYYY-MM-DD/*.parquet`)
Today's snapshot written by **`dlt`**:
* Fields: `source`, `source_job_id`, `company_raw`, `company_domain`, `title_raw`, `location_raw`, `remote_flag`, `description_html`, `salary_raw` (structured fields kept as JSON when the source provides them), `source_posted_at`, `apply_url`, `ingested_at`, `content_hash`.
* Request pay fields explicitly: Greenhouse `pay_transparency=true`, Ashby `includeCompensation=true`, Lever `salaryRange`; Adzuna `salary_is_predicted` is kept so predicted salaries can be dropped.

### 4.2 Silver Layer (`dbt-duckdb` Models)
* **`stg_jobs`:** Strips HTML, standardizes timestamps, joins `company_domain` from the registry (the company key), and adds from dbt seeds:
  * `role_family` (`SWE / Full-Stack`, `AI / ML`, `Data / Cloud`; others filtered out)
  * `seniority` (Intern, Junior / SDE-1, Mid / SDE-2, Senior, Staff+, Lead/Manager, unknown)
  * `country`, `city` (Bengaluru/Bangalore etc. merged), `work_mode` (remote/hybrid/onsite)
  * `remote_eligible_india` (true / false / unknown): separates "Remote, worldwide/APAC/India" from "Remote, US only"
* **`int_job_history` (idempotent, rerun-safe):** merges the previous state with today's pull, keyed by `(source, source_job_id)`:
  * `first_seen_at` (earliest of previous state and source posting date), `last_seen_at`, `closed_at`, `is_open`, `days_open`
  * `edit_count` (increments when `content_hash` changes for the same job)
* **`int_deduped_jobs`:** `cross_source_key = hash(company_domain, normalized_title, location_bucket)` is used only to:
  * drop board copies of ATS jobs (ATS row wins)
  * detect reposts: a new `source_job_id` with the same key appearing within 60 days after a previous one closed
  * Separate concurrent openings with the same title stay separate jobs.
* **`int_salaries_fx`:** Structured pay fields first, then text parsing (annual/monthly/hourly, `LPA`, `$k`). Drops Adzuna predicted salaries. Converts via daily **Frankfurter FX** (ECB rates include INR; seed table fallback) into `salary_mid_usd` and `salary_mid_inr` (nominal FX, not PPP; the UI says so). Drops outliers (`<$3k` or `>$1.5M` annualized USD). Adds `salary_source` (structured/parsed).
* **`int_job_skills`:** Taxonomy alias matching against `skills_taxonomy.json` -> (`job_key`, `canonical_skill`, `skill_category`). GLiNER is not in the daily path; `discover_skills.py` proposes new aliases offline.

### 4.3 Gold Layer (`dbt` Marts + ML Outputs)
Every salary figure carries `n_salaries` and `disclosure_rate`; segments below `MIN_SEGMENT_N` (30) show "not enough data" instead of a number. Time-based metrics stay hidden until 30 days of history exist (`sync_meta.json` records the history start date).
* **`mart_market_pulse.json`:** Daily/weekly volume, median USD & INR comp, work-mode share, `remote_eligible_india` share, by role family and region; stale-role rate once history allows.
* **`mart_skill_demand.json`:** Frequency, 30-day delta, median salary by skill (with n), region split.
* **`salary_model.json`:** Grouped-CV metrics for Ridge and LightGBM, the chosen model, and per-skill salary association (`+X%`, controlled for seniority & region) for the simulator.
* **`mart_skill_graph.json`:** Nodes (frequency, centrality, Louvain cluster, median salary) & edges (co-occurrence count, NPMI), keeping only pairs that co-occur at least 5 times. Rendered with the ECharts `graph` chart.
* **`mart_company_velocity.json`:** Active roles, average days open, repost rate, staleness score, with the evidence columns behind the score.
* **`jobs.parquet`:** One row per open job with derived fields only (title, company, location, role family, seniority, salary, skills, `apply_url`, source, days open). No description text. Read by DuckDB-Wasm in the job table.
* **`sync_meta.json`:** Run time, per-source row counts and failures, history start date. Feeds the Sync Badge.
* **Private:** `job_embeddings.parquet` (384-dim FastEmbed vectors + metadata) and JD snippets, in the HF Dataset only.

---

## 5. Key Engineering Differentiators & Guardrails

1. **Reliable CI Ingestion:** Only official public ATS and board APIs (no LinkedIn/Indeed scraping in CI). Each source fails on its own without stopping the run; bounded concurrency, timeouts, retries with backoff. The run fails only if every source fails or total rows fall below 50% of the trailing 7-day median. `concurrency:` group so two runs never write state at once. `check_registry.py` flags dead ATS tokens (companies switch ATS often).
2. **Data Rights:** Public files contain derived fields, `apply_url` and source attribution only. Himalayas and Remotive are credited with a link back, and Remotive is called once a day. Full descriptions live only in private state. `local_jobspy_enrich.py` output never reaches published Gold.
3. **Honest Numbers:**
   * Every salary shows its sample size and disclosure rate.
   * The README states that India coverage means global companies' Indian offices plus VC-funded startups, and that Indian postings rarely disclose pay.
   * Model outputs are described as association ("associated with +X%"), never as causal "premium" or "lift".
   * The staleness score is a heuristic with no ground truth, so the UI labels it "Stale & reposted roles" (not "ghost jobs") and shows days open and repost count next to every company.
4. **Works With or Without Keys:**
   * *Local default:* taxonomy skills + FastEmbed + NumPy/BM25 hybrid search + template summaries, zero API keys.
   * *Optional:* one OpenAI-compatible LLM client (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`). Groq by default; Gemini works by changing the base URL.
5. **Privacy-First Resume Handling:** Resumes are processed in memory, never written to disk or logs. `pii_redactor.py` removes the candidate's name (first-line heuristic), email, phone, address and personal links before any LLM call. PDF size and page caps.
6. **Abuse Protection:** Per-IP rate limits (`slowapi`) on `/api/copilot/stream`, `/api/resume/match` and `/api/ghost/analyze`; request body caps; LLM `max_tokens` cap. Without this, bots drain the free LLM quota in hours.
7. **Zero-Friction Recruiter Demo Mode:** 3 pre-loaded **Demo Persona Resumes** (*MERN Full-Stack Dev*, *Junior Data Analyst*, *AI/ML Engineer*) and sample JDs in the posting checker, so recruiters get a working demo in 1 click without uploading personal files.

---

## 6. Phased Execution Roadmap & Verification Gates

### Phase 1: Thin End-to-End Slice + Daily Job Live (target: first week)
The goal is to start accumulating history immediately, because velocity, reposts and staleness all need weeks of data.
* Scaffold `pyproject.toml` (uv, **Python 3.12**, dependency groups), `.env.example`, `config/settings.py`, and a first `companies_registry.json` (~30 verified companies on Greenhouse, Lever, Ashby).
* Implement those 3 ATS clients, `state_store.py`, `run_ingestion.py`, and minimal dbt: `stg_jobs`, `int_job_history`, `mart_market_pulse`.
* Scaffold `frontend/` (Next.js App Router, TypeScript, Tailwind, shadcn/ui, ECharts) with a Market Pulse page reading `mart_market_pulse.json`; deploy to Vercel.
* Add `ci.yml` and `daily_ingest.yml` (public repo, private HF Dataset for state).
* **Verification Gate 1:** `pytest tests/unit/test_ingestion.py` passes with fixture payloads; the cron has run on 2 consecutive days, `first_seen_at` was kept and `last_seen_at` advanced; the Vercel page shows live data.

### Phase 2: All Sources & Silver Quality (`DuckDB` + `dbt`)
* Add SmartRecruiters, Workable, Recruitee, Himalayas, Remotive, Adzuna IN/US; grow the registry to ~120+ companies; add `check_registry.py`.
* Add dbt seeds and logic for role family, seniority, location, `remote_eligible_india`; `int_deduped_jobs` (cross-source dedupe + repost detection); `int_salaries_fx` (structured pay first, LPA/`$k`/hourly/monthly parser, Frankfurter + fallback).
* dbt generic + singular tests, including history invariants (`first_seen_at <= last_seen_at`, one row per job).
* **Verification Gate 2:** `dbt build` passes with zero errors; unit tests cover the salary parser, seniority and location rules; `sync_meta.json` reports per-source counts; salary disclosure rate by region is measured and written into `docs/architecture.md`.

### Phase 3: Skills, Salary Model, Skill Graph & Embeddings
* `build_taxonomy.py` (one-time, O*NET database is CC BY 4.0; ESCO download), `skill_extractor.py` (taxonomy matching).
* `salary_model.py`: Ridge on `log(salary)` first; LightGBM + SHAP kept only if it beats Ridge under `GroupKFold` by company (otherwise near-identical postings from one company leak across folds and inflate R²).
* `ghost_scorer.py`, `skill_graph.py` (NPMI, min co-occurrence 5, Louvain), `embedder.py` (FastEmbed -> private HF Dataset).
* Optional, local only: `discover_skills.py` (GLiNER) to propose taxonomy additions.
* **Verification Gate 3:** `pytest tests/unit/test_ml.py` passes; `salary_model.json` holds grouped-CV `RMSE`, `MAE`, `R²` for both models and the chosen one; graph JSON and embeddings are non-empty; `tests/eval_rag.py` reports Recall@10 and MRR on `rag_labels.jsonl`.

### Phase 4: FastAPI Backend on Hugging Face Spaces
* Build `backend/app` with typed Pydantic schemas: `/api/health`, `/api/market/summary`, `/api/salary/simulate`, `/api/ghost/analyze`, `/api/resume/match` (PDF via `pypdf` + hybrid cosine/BM25), `/api/copilot/stream` (SSE).
* Rate limits, body caps, PII redaction, one LLM client with template fallback; artifacts loaded at startup from the HF Dataset. The daily job restarts the Space so it picks up new artifacts.
* **Verification Gate 4:** `pytest tests/integration/test_api.py` passes, including a rate-limit test (requests beyond the limit get 429) and PII redaction tests; the Space serves `/api/health` publicly; `/api/copilot/stream` streams valid SSE with and without an LLM key.

### Phase 5: Remaining Frontend Views
* Build the other 4 views (`Salary Simulator`, `Skill Constellation`, `Hiring Velocity & Stale Roles`, `Resume Copilot`), the Market Pulse job table (TanStack Table + DuckDB-Wasm, loaded only when opened), INR/USD switcher, 1-click Demo Personas, dark/light styling.
* Time-based views show a "collecting history since <date>" state until 30 days exist.
* **Verification Gate 5:** `npx tsc --noEmit`, `npm run lint`, `npm run build` pass; Market Pulse first-load JS does not include DuckDB-Wasm (check `next build` output); Playwright verifies all 5 tabs render live data with zero console/page errors.

### Phase 6: Recruiter-Ready Documentation
* `docs/architecture.md` (trade-offs, coverage limits, data rights, why Ridge/LightGBM won) and a flagship `README.md` (Live Demo link, Mermaid diagram, verified metrics, Resume bullets).
* **Verification Gate 6:** Full local run (`pipeline/run_all.py` -> backend tests -> frontend build -> Playwright E2E) passes after the final edit; every metric in the README matches `salary_model.json` and `eval_rag.py` output.

---

## 7. Stretch Goals (after Phase 6)

* **Hype vs Hiring:** npm / PyPI / GitHub growth vs job demand (needs a hand-built skill -> package mapping; `GITHUB_TOKEN` for rate limits).
* **More sources:** Arbeitnow (mostly EU jobs), HN "Who is Hiring" via Algolia (free text, needs parsing).
* **Move Gold off git:** if repo history passes ~500 MB, publish Gold exports to a public HF Dataset and keep only `sync_meta.json` in the repo (it keeps the cron alive).
