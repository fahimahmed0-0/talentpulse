# TalentPulse — Job Market Intelligence & Privacy-First Career Copilot

[![Pipeline & CI Checks](https://img.shields.io/badge/dbt_Tests-55_PASS-10b981?style=flat-square)](#verified-metrics)
[![Zero-Cost Stack](https://img.shields.io/badge/Infra_Cost-%240%2Fmo-0ea5e9?style=flat-square)](#architecture)
[![Python 3.12](https://img.shields.io/badge/Python-3.12%20%7C%20uv-3b82f6?style=flat-square)](#quickstart-no-api-keys-required)
[![Next.js 16](https://img.shields.io/badge/Frontend-Next.js%2016%20%2B%20ECharts-111827?style=flat-square)](#quickstart-no-api-keys-required)
[![License: MIT](https://img.shields.io/badge/License-MIT-a855f7?style=flat-square)](LICENSE)

> **Live Demo & Architecture:** Pre-configured for **`$0/month` split hosting** on **Vercel** (Next.js frontend + static Gold JSONs + lazy DuckDB-Wasm SQL explorer) and **Render Free Tier** (FastAPI `512 MB` container defined in [`render.yaml`](render.yaml) & [`backend/Dockerfile`](backend/Dockerfile)), paired with a private Hugging Face Dataset for raw Parquet state and vector artifacts. **Runs 100% locally with zero API keys.**

![TalentPulse Demo Walkthrough](docs/assets/talentpulse_demo.gif)

---

## Why TalentPulse Stands Out

1. **Statistical Honesty Over Hype (`MIN_SEGMENT_N = 30` & `"Association, Not Cause"`):**
   - Explicitly flags regional pay-disclosure bias (`71.28%` disclosed across `5,327` Global roles vs **`3.35%`** across `448` India roles) and **masks any slice with `n < 30`** instead of hallucinating averages from sparse listings.
   - Evaluates salary predictors under **company-grouped cross-validation (`GroupKFold` by `company_domain`)** so decision trees cannot cheat by memorizing a single employer's pay band.
2. **Real Lakehouse Separation & `$0/mo` Budget Engineering:**
   - Git stores only lightweight aggregated JSON marts and a sanitized, text-stripped explorer file (`talentpulse_public.duckdb`). Copyrighted descriptions stay out of git and public bundles.
   - Semantic retrieval uses **`FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-dim ONNX CPU)** rather than heavy PyTorch containers, fitting comfortably inside Render Free Tier's `512 MB RAM` ceiling.
3. **Zero-Hit Lazy DuckDB-Wasm Explorer & Privacy-First RAG Copilot:**
   - Initial dashboard paint hits **`0` DuckDB requests** (`FIRST_LOAD_SCRIPTS: 11`); clicking **Explore Open Jobs** dynamically downloads DuckDB-Wasm in-browser for ad-hoc SQL slicing.
   - Uploads and pastes are scrubbed in RAM (`name`, `email`, `phone`, `url`, `address`) **before** scoring or optional LLM SSE streaming, with a full template fallback when `LLM_API_KEY` is unset.

---

## Architecture

```mermaid
flowchart LR
    A["8 Live ATS & Job Feeds\nGreenhouse · Ashby · Lever\nHimalayas · SmartRecruiters\nRecruitee · Workable · Remotive\n+ Frankfurter/ECB FX"] -->|Daily ELT| B["DuckDB + dbt Lakehouse\nBronze -> Silver -> Gold\n(55 dbt checks)"]
    B -->|SCD Lifecycle & Vectors| C["Private HF Dataset\nRaw Parquet + Embeddings\n(Zero full-JD leaks in git)"]
    B -->|GroupKFold ML + NPMI Graph| D["Git Gold Exports\nfrontend/public/data/*.json\n+ sanitized public DuckDB"]
    C --> E["FastAPI Runtime\nRender 512MB Free Tier\nLightGBM · Hybrid RRF · PII Scrub"]
    D --> F["Next.js 16 UI (Vercel)\n5 Tabs · Apache ECharts\nLazy DuckDB-Wasm Explorer"]
    E <-->|REST + SSE| F
```

Deep dive on storage boundaries, employer confounding, and `$0/mo` memory constraints: **[`docs/architecture.md`](docs/architecture.md)**.

---

## Verified Metrics

Every number below is measured directly from committed outputs (`frontend/public/data/*.json`, `salary_model.json`, `tests/eval_rag.py`, and CI checks):

| Metric Area | Measured Value | Evidence Source |
| :--- | :--- | :--- |
| **Ingestion Volume** | **`17,267` Bronze rows** across `8` active public sources (`120/123` boards healthy) | [`sync_meta.json`](frontend/public/data/sync_meta.json) |
| **Normalized Active Roles** | **`5,775` open roles** (`1,821` remote) across `196`–`200` companies (`234` skills) | [`mart_market_pulse.json`](frontend/public/data/mart_market_pulse.json) |
| **Compensation Disclosure** | **`3,812` salaried rows (`66.01%`)** · Global `71.28%` vs India `3.35%` (`n=15`, masked) | [`mart_market_pulse.json`](frontend/public/data/mart_market_pulse.json) |
| **Disclosed Median Comp** | **`$217,292.91 USD`** (`₹20,108,285.84 INR` at `1 USD = ₹92.54` ECB/Frankfurter) | [`mart_market_pulse.json`](frontend/public/data/mart_market_pulse.json) |
| **Salary Model (`GroupKFold`)** | **`LightGBM` selected** (`RMSE_log = 0.4445`, `MAE = $67,308.36`, `R² = 0.1009`) over `Ridge` (`RMSE_log = 0.4620`, `R² = 0.0290`) on `133` company groups | [`salary_model.json`](frontend/public/data/salary_model.json) |
| **Skill Co-Occurrence Graph** | **`204` nodes · `4,506` NPMI edges · `5` Louvain communities** (`Python`: `2,660` roles / `46.06%`) | [`mart_skill_graph.json`](frontend/public/data/mart_skill_graph.json) |
| **Velocity & Staleness** | **`2,256` fresh · `3,492` watch · `27` stale** (`avg_staleness_score = 27.98`) | [`mart_company_velocity.json`](frontend/public/data/mart_company_velocity.json) |
| **Hybrid RAG Evaluation** | **Hybrid RRF `MRR = 1.0000`, `Recall@10 = 0.3333`** vs Dense (`0.1852`) & BM25 (`0.2963`) on `500` jobs / `27` pairs | [`tests/eval_rag.py`](tests/eval_rag.py) |
| **Warehouse & UI Tests** | **`55` dbt tests PASS** (`0` errors) · **Lazy DuckDB-Wasm `DUCKDB_HITS: 0`** on first load | CI + Playwright E2E |

---

## Product Tour

| Market Pulse (`/` + Lazy DuckDB Explorer) | Salary Studio (`/salary` + LightGBM SHAP) |
| :---: | :---: |
| ![Market Pulse](docs/assets/market_pulse.png) | ![Salary Simulator](docs/assets/salary_simulator.png) |
| **Skill Constellation (`/skills` + Louvain Graph)** | **Velocity & Stale Roles (`/velocity`)** |
| ![Skill Constellation](docs/assets/skill_constellation.png) | ![Velocity Radar](docs/assets/velocity_radar.png) |

**Privacy-First Resume Copilot (`/copilot` — Zero-Key Template SSE & PII Scrubbing)**

![Resume Copilot](docs/assets/resume_copilot.png)

---

## Quickstart (No API Keys Required)

Prerequisites: **Python 3.12**, **[`uv`](https://docs.astral.sh/uv/)**, and **Node.js 20+**.

### 1. Clone & Install Dependencies
```bash
git clone <your-repo-url> job-market-intelligence
cd job-market-intelligence
uv sync
cd frontend && npm ci && cd ..
```

### 2. Run the Full Local API + Frontend (Using Included Snapshot & Local Artifacts)
Start the FastAPI backend:
```bash
uv run uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```
In a second terminal, start the Next.js frontend:
```bash
cd frontend
npm run dev
```
Open **[`http://localhost:3000`](http://localhost:3000)** — all 5 pages, live LightGBM salary simulation, JD staleness checker, lazy SQL Job Explorer, and SSE Resume Copilot work locally without any API keys.

### 3. Re-Run the Daily ELT + ML + Verification Pipeline (Optional)
```bash
# Re-ingest live public ATS feeds -> dbt build (55 tests) -> ML & embeddings -> Gold JSON exports
uv run python -m pipeline.run_all

# Code quality & test suite
uv run ruff check .
uv run pytest -v
uv run python tests/eval_rag.py

# Frontend checks & Playwright E2E
cd frontend
npx tsc --noEmit && npm run lint && npm run build && npm run test:e2e
```

---

## Data Attribution & Compliance

TalentPulse never commits full third-party job description text to git or public analytics bundles. External taxonomies and public sources are credited across the UI and [`LICENSE`](LICENSE):

- **O\*NET 31.0:** U.S. Department of Labor, Employment and Training Administration ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) — occupational taxonomy alignment.
- **ESCO:** European Commission — skill classification alignment.
- **Himalayas** (`himalayas.app`) & **Remotive** (`remotive.com`): Public remote job feeds linked back to original listings.
- **Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Workable:** Public ATS board endpoints queried respectfully.
- **Frankfurter / European Central Bank:** Reference USD/INR exchange rates.

---

## Resume-Ready Bullet Points

- **Architected an end-to-end `$0/month` job market lakehouse** (`DuckDB`, `dbt-duckdb`, Python, `Next.js 16`, `FastAPI`), ingesting `17,267` multi-source ATS postings (`120/123` boards healthy) into `5,775` deduplicated roles with `55` automated dbt quality checks and zero copyrighted text leakage in git.
- **Engineered a leakage-safe compensation simulator** (`LightGBM` vs `Ridge` under `GroupKFold` across `133` company groups / `3,812` disclosed rows, reducing log RMSE to `0.4445` vs `0.4620`), exposing sample-size masking (`MIN_SEGMENT_N = 30`) and SHAP partial associations across skills.
- **Built a privacy-first Hybrid RAG Career Copilot** fusing `FastEmbed` (`BAAI/bge-small-en-v1.5` ONNX CPU), `bm25s`, and O\*NET/ESCO skill-cosine via Reciprocal Rank Fusion (`MRR = 1.0000`, `Recall@10 = 0.3333`, improving recall `+80%` over dense-only retrieval), with in-RAM PII scrubbing and SSE streaming.
- **Cut initial web bundle overhead to zero DuckDB bytes** (`DUCKDB_HITS: 0` on load via Playwright) by lazy-loading `@duckdb/duckdb-wasm` on demand while powering interactive Apache ECharts Louvain skill networks (`204` nodes, `4,506` edges) and stale-role telemetry.
