# TalentPulse: Phased Task Breakdown

> [!NOTE]
> Companion to [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md). Every task from the plan is listed here once, in the phase where it gets built, with a checkbox and an ID (`1.4`, `3.7`, …) you can reference in commits.
> **Rule:** finish a phase's gate before starting the next phase, except where "Can overlap" says otherwise.

---

## Overview

| Phase | Goal | Main outputs | Depends on | Can overlap |
|---|---|---|---|---|
| **1. Thin slice** | Data flowing daily, one page live | 3 ATS clients, history state, 1 mart, Market Pulse page, CI + cron | – | – |
| **2. Sources & Silver** | All sources, clean and deduped data | 9 sources, normalization seeds, dedupe, salaries + FX, dbt tests | 1 | – |
| **3. Skills & ML** | Skills, salary model, graph, embeddings | taxonomy, `salary_model.json`, graph JSON, embeddings, RAG eval | 2 | – |
| **4. Backend** | Public API on HF Spaces | FastAPI endpoints, rate limits, PII redaction, Space deploy | 3 | Phase 5 static views (5.1-5.7) |
| **5. Frontend** | All 5 views | Simulator, Constellation, Velocity, Copilot, job table, E2E tests | 3 (static views), 4 (API views) | Phase 4 |
| **6. Docs** | Recruiter-ready | README, architecture.md, LICENSE, screenshots | 5 | – |
| **7. Stretch** | Extras | Hype vs Hiring, more sources | 6 | – |

Start Phase 1 now: velocity, reposts and stale-role scores need about 30 days of history, which builds up while you work on Phases 2-5.

---

## Gaps Found While Breaking Down the Plan

These aren't covered in the plan. Each is handled by the task listed next to it.

1. The folder isn't a git repo yet, and `data/` (private state, full job descriptions) must never be committed. **(1.1)**
2. If dbt reads `job_history.parquet` and overwrites the same file in one run, it can corrupt it. Use separate `prev/` and `next/` folders. **(1.9)**
3. The daily workflow needs `permissions: contents: write` to commit Gold files, and a concurrency group. **(1.19)**
4. The plan doesn't say when skill extraction runs relative to dbt, yet the Gold marts need skills. Make `int_job_skills` a dbt Python model. **(3.3)**
5. Short aliases (`C`, `R`, `Go`, `Spark`, `.NET`) produce false skill matches without context rules. **(3.3)**
6. Live jobs close, so hand-labeled RAG pairs go stale. Freeze an eval snapshot. **(3.11)**
7. The backend lives in a separate HF Space git repo, and the plan has no deploy step. **(4.10)**
8. CORS origins and `NEXT_PUBLIC_API_URL` aren't specified. **(4.2, 5.1)**
9. A sleeping Space takes about 1-2 min to wake up. The UI needs a "waking up" state, and E2E tests should mock the API. **(5.9, 5.11)**
10. The O*NET data license (CC BY 4.0) requires attribution, and the repo has no LICENSE. **(6.3)**
11. The "fail if rows < 50% of the 7-day median" rule needs daily totals stored somewhere. **(2.6)**

---

## Phase 1: Thin End-to-End Slice + Daily Job Live (target: first week)

**Goal:** 3 ATS sources -> history state -> 1 mart -> 1 page on Vercel, refreshed by a daily cron.

### 1A. Repo & accounts
- [ ] **1.1** `git init`; `.gitignore` with `.venv/`, `data/`, `.env`, `node_modules/`, `.next/`, `__pycache__/`, `*.duckdb`. Create a **public** GitHub repo and push.
- [ ] **1.2** Create a Hugging Face account and a **private** dataset (e.g. `<you>/talentpulse-state`) plus a write token. Link Vercel to GitHub. Add GitHub secret `HF_TOKEN` and variable `HF_STATE_REPO`.
- [x] **1.3** Root `pyproject.toml` (uv workspace, Python 3.12) with dependency groups `pipeline` (dlt, duckdb, dbt-duckdb, httpx, huggingface_hub, pydantic-settings) and `dev` (pytest, ruff). Add other groups in the phase that needs them. Ruff + pytest config. `uv sync`.
- [x] **1.4** `config/settings.py` (pydantic-settings; every key optional; `DATA_DIR`, `HF_STATE_REPO`, `MIN_SEGMENT_N=30`) and `.env.example`.

### 1B. Ingestion
- [x] **1.5** `config/companies_registry.json`: ~30 companies with live boards on Greenhouse, Lever or Ashby, each with `name`, `ats`, `token`, `company_domain`, `region`. Find tokens in careers URLs (`boards.greenhouse.io/<token>`, `jobs.lever.co/<token>`, `jobs.ashbyhq.com/<token>`). Mix India-hiring and global-remote companies.
- [x] **1.6** `pipeline/ingestion/ats_clients.py`: Greenhouse (`?content=true`), Lever (`?mode=json`), Ashby (`includeCompensation=true`), all mapped to the Bronze schema. `content_hash` = hash of title + location + description + salary. httpx with timeouts, retries with backoff, bounded concurrency, generic User-Agent.
- [x] **1.7** `pipeline/ingestion/run_ingestion.py`: dlt -> `data/bronze/<source>/<date>/*.parquet`. Each source in its own try/except; per-source row counts and errors written to `data/run_meta.json`.
- [x] **1.8** `tests/unit/test_ingestion.py` with saved payloads in `tests/fixtures/ats/`: field mapping, `content_hash` stable across runs, one failing source doesn't stop the others.

### 1C. State & dbt
- [x] **1.9** `pipeline/ingestion/state_store.py`: `pull()` downloads state into `data/state/prev/` (empty on the first run); `push()` uploads `data/state/next/`. Without `HF_TOKEN` it just copies `next/` -> `prev/` on disk.
- [x] **1.10** `pipeline/dbt_project/` with `dbt_project.yml`, `profiles.yml` (DuckDB file under `data/`), and sources for today's Bronze + `data/state/prev/`.
- [x] **1.11** `stg_jobs`: strip HTML, standardize timestamps, join `company_domain` from the registry, simple title regex for the 3 role families (full seeds come in 2.7).
- [x] **1.12** `int_job_history` -> `data/state/next/job_history.parquet` (`first_seen_at`, `last_seen_at`), plus `job_descriptions.parquet` holding only new `content_hash` rows. Running it twice on the same day must give identical output.
- [x] **1.13** `mart_market_pulse` (volume by date / role family / region), exported to `frontend/public/data/mart_market_pulse.json`, plus `sync_meta.json` (run time, per-source counts, history start date).
- [x] **1.14** `pipeline/run_all.py`: pull state -> ingest -> `dbt build` -> export -> push state.

### 1D. Frontend
- [x] **1.15** Scaffold `frontend/` (create-next-app: TypeScript, App Router, Tailwind, ESLint), init shadcn/ui, add ECharts.
- [x] **1.16** Market Pulse page: KPI cards + volume trend from `mart_market_pulse.json`; Sync Badge from `sync_meta.json`.
- [ ] **1.17** Vercel project with root directory `frontend/`; first deploy.

### 1E. Automation
- [x] **1.18** `.github/workflows/ci.yml`: ruff, pytest, `dbt build` on fixture Bronze (`tests/fixtures/bronze/`), `npm ci`, `tsc --noEmit`, lint, `next build`.
- [x] **1.19** `.github/workflows/daily_ingest.yml`: `schedule` + `workflow_dispatch`; `permissions: contents: write`; `concurrency: daily-ingest`; uv with cache; `run_all.py`; commit `frontend/public/data/` only when it changed (each commit also triggers a Vercel deploy).
- [x] **1.20** Minimal `README.md`: what it is, how to run locally.

### Gate 1
- [x] `pytest tests/unit/test_ingestion.py` passes.
- [x] Two manual runs on the same day produce identical state.
- [ ] The cron ran on 2 consecutive days: `first_seen_at` was kept and `last_seen_at` advanced.
- [ ] The Vercel page shows live data; `git status` never shows `data/`.

---

## Phase 2: All Sources & Silver Quality

**Goal:** every source ingested, normalized, deduped, salaries in USD and INR, dbt tests green.

### 2A. Sources
- [x] **2.1** `ats_clients.py`: add SmartRecruiters, Workable, Recruitee, with fixtures and tests.
- [x] **2.2** `board_clients.py`: Himalayas, Remotive (one call a day, keep attribution data), Adzuna IN/US (skipped when there's no key; keep `salary_is_predicted`). Get an Adzuna key and add `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` secrets. Fixtures and tests.
- [x] **2.3** Pay fields into `salary_raw` (JSON): Greenhouse `pay_transparency=true` (check which endpoint accepts it; if it's per job, fetch only target-role postings), Lever `salaryRange`, Ashby compensation.
- [x] **2.4** Grow the registry to ~120+ companies, prioritizing ones that hire in India.
- [x] **2.5** `pipeline/ingestion/check_registry.py`: flag tokens returning 404 or 0 jobs; write the result into `sync_meta.json`.
- [x] **2.6** Run-failure rule: store daily totals in state; fail only if every source failed or total rows < 50% of the trailing 7-day median.

### 2B. Normalization
- [x] **2.7** dbt seeds: `role_family_patterns.csv`, `seniority_patterns.csv`, `location_aliases.csv`, `fx_fallback.csv`.
- [x] **2.8** `stg_jobs` adds `role_family`, `seniority`, `country`, `city`, `work_mode`, `remote_eligible_india`. Unit tests on ~50 real titles and locations taken from Bronze (e.g. "Remote - US only" -> false, "Remote (APAC)" -> true, "Bangalore" -> Bengaluru).

### 2C. History, dedupe, salary
- [x] **2.9** `int_job_history`: add `closed_at`, `is_open`, `days_open`, `edit_count`; `first_seen_at` uses `source_posted_at` when it's earlier.
- [x] **2.10** `int_deduped_jobs`: `cross_source_key`; drop board copies of ATS jobs (ATS wins); repost = new `source_job_id` with the same key within 60 days of a previous close.
- [x] **2.11** `int_salaries_fx` as a dbt Python model; the parser is a plain function so `tests/unit/test_salary_parser.py` can test it: structured pay first, then text (`12-18 LPA`, `₹15,00,000`, `$120k-$150k`, hourly, monthly). Drop Adzuna predicted salaries; add `salary_source`.
- [x] **2.12** `enrichment_clients.py`: Frankfurter daily rates, falling back to the `fx_fallback` seed. Compute `salary_mid_usd`, `salary_mid_inr`; outlier bounds `<$3k` / `>$1.5M`.

### 2D. Quality & marts
- [x] **2.13** dbt tests: unique + not_null on the job key, accepted_values for `role_family` / `seniority` / `work_mode`, history invariants (`first_seen_at <= last_seen_at`, one row per job), salary bounds.
- [x] **2.14** `mart_market_pulse`: add median USD/INR, `n_salaries`, `disclosure_rate`, `remote_eligible_india` share; mask segments below `MIN_SEGMENT_N`.
- [x] **2.15** Measure the salary disclosure rate by region and record it in a new `docs/architecture.md`.
- [x] **2.16** Attribution: `source` + `apply_url` on every exported row; list of sources that need a link back (Himalayas, Remotive) for the UI footer.

### Gate 2
- [x] `dbt build` passes with zero errors or warnings.
- [x] Parser, seniority and location unit tests pass.
- [x] `sync_meta.json` shows per-source counts for all 9 sources (Adzuna may be skipped locally).
- [x] Disclosure rate by region is written in `docs/architecture.md`.

---

## Phase 3: Skills, Salary Model, Skill Graph & Embeddings

**Goal:** all ML outputs generated daily; offline evaluation in place.

### 3A. Skills
- [x] **3.1** Add uv group `ml`: scikit-learn, lightgbm, shap, networkx, fastembed.
- [x] **3.2** `pipeline/ml/build_taxonomy.py`: O*NET Technology Skills (database download) + ESCO -> ~300-500 canonical tech skills with aliases and categories. Review by hand once, then commit `config/skills_taxonomy.json`.
- [x] **3.3** `pipeline/ml/skill_extractor.py`: word-boundary alias matching, with context rules for short or ambiguous aliases (`C`, `R`, `Go`, `Spark`, `.NET`, `C++`). Called from `int_job_skills` as a dbt Python model, so the Gold marts can use skills in the same `dbt build`.
- [x] **3.4** `mart_skill_demand`: frequency, median salary with n, region split, 30-day delta (hidden until 30 days of history).

### 3B. Models & graph
- [x] **3.5** `pipeline/ml/salary_model.py`: features = skills (multi-hot), seniority, role family, region, work mode; target `log(salary_mid_usd)`; Ridge vs LightGBM under `GroupKFold` by `company_domain`. Write `salary_model.json` (metrics for both, the chosen model, per-skill association %) and save the model to private artifacts.
- [x] **3.6** `pipeline/ml/ghost_scorer.py`: score 0-100 from days open, repost count, edit count and vagueness (no salary, few concrete skills, generic text). Write `mart_company_velocity.json` with evidence columns. Unit tests.
- [x] **3.7** `pipeline/ml/skill_graph.py`: co-occurrence per job, keep pairs with at least 5 co-occurrences, NPMI weights, `networkx.community.louvain_communities` (fixed seed), betweenness centrality for bridge skills. Cap at ~300 nodes and write `mart_skill_graph.json`.

### 3C. Embeddings & exports
- [x] **3.8** `pipeline/ml/embedder.py`: FastEmbed `bge-small-en-v1.5` on title + skills + trimmed description; embed only new `content_hash` values; write `job_embeddings.parquet` + JD snippets to the private HF Dataset.
- [x] **3.9** `pipeline/ml/run_ml.py`, wired into `run_all.py` and the daily workflow; cache the FastEmbed model in Actions.
- [x] **3.10** Export `jobs.parquet` (derived fields only, no descriptions) for the job table.

### 3D. Evaluation
- [x] **3.11** Freeze `tests/fixtures/eval_jobs.parquet` (~500 jobs). Write 3 fictional demo persona resumes in `frontend/public/demo/`. Hand-label 20-30 persona -> relevant job pairs in `tests/fixtures/rag_labels.jsonl` against the frozen snapshot. `tests/eval_rag.py` reports Recall@10 and MRR.
- [x] **3.12** `tests/unit/test_ml.py`: skill extraction cases, ghost score cases, graph JSON shape, model JSON schema.
- [x] **3.13** *(Optional, local only)* uv group `discovery` + `pipeline/ml/discover_skills.py` (GLiNER), which proposes new aliases for manual review.

### Gate 3
- [x] `pytest tests/unit/test_ml.py` passes.
- [x] `salary_model.json` contains grouped-CV `RMSE`, `MAE`, `R²` for Ridge and LightGBM and names the chosen one.
- [x] Graph JSON, `jobs.parquet` and embeddings are non-empty after a daily run.
- [x] `tests/eval_rag.py` prints a Recall@10 / MRR baseline.

---

## Phase 4: FastAPI Backend on Hugging Face Spaces

**Goal:** public, rate-limited API serving the simulator, posting checker and copilot.

### 4A. App
- [x] **4.1** `backend/pyproject.toml` (workspace member): fastapi, uvicorn, pydantic, pypdf, slowapi, openai, bm25s, numpy, duckdb, huggingface_hub, plus the library of the chosen salary model.
- [x] **4.2** `backend/app/main.py`: lifespan downloads artifacts from the HF Dataset (`data/artifacts/` locally); CORS for the Vercel domain + localhost; slowapi limits; request body cap.
- [x] **4.3** `routers/market.py`: `/api/health` (includes artifact date), `/api/market/summary`, search/filter.
- [x] **4.4** `routers/salary.py`: `/api/salary/simulate` (skills, seniority, region, role family -> predicted range, per-skill contributions, sample-size note).
- [x] **4.5** `routers/ghost.py`: `/api/ghost/analyze`, which scores the vagueness of a pasted JD and looks up whether the company + title is already in history.

### 4B. Copilot & privacy
- [x] **4.6** `services/pii_redactor.py` + tests: name (first-line heuristic), email, phone (incl. `+91`), URLs, best-effort addresses.
- [x] **4.7** `services/vector_store.py`: NumPy cosine + bm25s, merged with reciprocal rank fusion.
- [x] **4.8** `routers/copilot.py`: `/api/resume/match` (pypdf, page and size caps, processed in memory, text never logged) -> top jobs + skill gaps vs market; `/api/copilot/stream` (SSE).
- [x] **4.9** `services/llm_client.py`: `openai` SDK with `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`; `max_tokens` cap; sends redacted text only; template answer when there's no key.

### 4C. Deploy & tests
- [x] **4.10** `backend/Dockerfile` (python:3.12-slim + uv, port 7860, no torch) + `render.yaml` (`$0/mo` Docker deploy). Workflow `deploy_backend.yml` triggers Render deploy hook / syncs `backend/` when `backend/**` changes *(live cloud deploy deferred until local build complete)*.
- [x] **4.11** `daily_ingest.yml`: refresh Render deploy hook / restart Space after pushing artifacts, so it loads new data.
- [x] **4.12** `tests/integration/test_api.py`: every endpoint, requests over the limit get 429, PII redaction, SSE with and without an LLM key.

### Gate 4
- [x] `pytest tests/integration/test_api.py` passes.
- [x] `/api/health` verified locally returning today's artifact date (`2026-12-09`) across `5,775` loaded jobs *(public Space/Render deploy deferred)*.
- [x] `/api/copilot/stream` streams valid SSE with and without `LLM_API_KEY`.

---

## Phase 5: Remaining Frontend Views

**Goal:** all 5 tabs working against live data, tested end to end.
**Can overlap with Phase 4:** 5.1-5.7 only need static JSON from Phase 3.

### 5A. Shared & static views
- [x] **5.1** Global filter bar (role, region, INR/USD) stored in URL search params; `NEXT_PUBLIC_API_URL` env var; `lib/formatters.ts` (LPA, ₹, `$k`).
- [x] **5.2** Market Pulse: salary medians with n and disclosure rate, "not enough data" states, attribution footer (Himalayas, Remotive, O*NET).
- [x] **5.3** Job table: TanStack Table + DuckDB-Wasm reading `jobs.parquet`, loaded with a dynamic import only when the table opens; favicons via `google.com/s2/favicons?domain=`.
- [x] **5.4** Skill Constellation: ECharts `graph` (force layout, color = Louvain cluster, size = frequency) + bridge-skill list.
- [x] **5.5** Hiring Velocity & Stale Roles: company table with evidence columns; "collecting history since <date>" until 30 days exist.
- [x] **5.6** Salary boxplots from marts, with an "association, not cause" note.
- [x] **5.7** Dark/light theme, responsive layout, accessibility (labels, keyboard navigation, contrast).

### 5B. API views
- [x] **5.8** Salary Simulator form -> `/api/salary/simulate`. Paste-a-JD checker -> `/api/ghost/analyze`. Resume Copilot: upload, 1-click demo personas, matches, gap roadmap, SSE chat.
- [x] **5.9** Cold-start handling: if `/api/health` is slow, show "Waking up the backend (about 1-2 min)…" and retry.

### 5C. Tests
- [x] **5.10** Confirm in the `next build` output that Market Pulse first-load JS doesn't include DuckDB-Wasm.
- [x] **5.11** Playwright E2E for all 5 tabs, with no console or page errors. Mock API routes with `page.route` so CI doesn't depend on the Space waking up.
- [x] **5.12** Add Playwright to `ci.yml`.

### Gate 5
- [x] `npx tsc --noEmit`, `npm run lint`, `npm run build` pass.
- [x] Playwright passes for all 5 tabs.
- [ ] The live Vercel site works against the live Space, cold start included. *(Live deploy deferred until local code complete.)*

---

## Phase 6: Recruiter-Ready Documentation

- [ ] **6.1** `docs/architecture.md`: storage layout, trade-offs, India coverage limits, disclosure rates, data rights, why Ridge or LightGBM won.
- [ ] **6.2** `README.md`: Live Demo link, Mermaid diagram, verified metrics, how to run locally (no keys needed), resume bullets.
- [ ] **6.3** `LICENSE` (e.g. MIT) + a data attribution section (O*NET CC BY 4.0, ESCO, Himalayas, Remotive, Frankfurter/ECB).
- [ ] **6.4** Screenshots and a demo GIF in `docs/assets/`.

### Gate 6
- [ ] A clean local run (`pipeline/run_all.py` -> backend tests -> frontend build -> Playwright) passes.
- [ ] Every number in the README matches `salary_model.json` and `tests/eval_rag.py` output.

---

## Phase 7: Stretch Goals

- [ ] **7.1** Hype vs Hiring: hand-built skill -> npm/PyPI/GitHub mapping; `GITHUB_TOKEN`; `mart_hype_vs_hiring.json` + chart.
- [ ] **7.2** More sources: Arbeitnow (mostly EU jobs), HN "Who is Hiring" via Algolia (free text, needs parsing).
- [ ] **7.3** If repo history passes ~500 MB: move Gold exports to a public HF Dataset and keep only `sync_meta.json` in git (it keeps the cron alive).
