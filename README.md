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
   - Explicitly surfaces regional pay-disclosure bias (`68.15%` disclosed across `5,636` Global roles vs **`3.92%`** across `459` India roles) and **masks any slice with `n < 30`** instead of fabricating averages from sparse listings.
   - Evaluates salary predictors under **company-grouped cross-validation (`GroupKFold` by `company_domain`)** so tree models cannot cheat by memorizing a single employer's pay band.
2. **Real Lakehouse Separation & `$0/mo` Budget Engineering:**
   - Git stores only lightweight aggregated JSON marts and a sanitized, text-stripped explorer table (`jobs.parquet`), with automated `500 MB` git-size archival overflow into `HF_PUBLIC_GOLD_REPO`. Copyrighted descriptions stay out of git and public bundles.
   - Semantic retrieval uses **`FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-dim ONNX CPU)** rather than heavy PyTorch images, fitting comfortably inside Render Free Tier's `512 MB RAM` ceiling.
3. **Hype vs. Hiring Radar, Offer Percentile Benchmark, Lazy DuckDB-Wasm & MCP Server:**
   - **Hype vs. Hiring Matrix:** Correlates live ATS demand against open-source velocity (`pypistats.org` + `api.npmjs.org` 30-day installs + GitHub stars) to separate **Silent Workhorses** from **Early Hype**.
   - **Offer Percentile Comparator (`/salary`):** Benchmarks real job offers in **Dollars (`$`) or Rupees (`₹ / LPA`)** against empirical `P10–P90` disclosures with one-click copyable negotiation briefs.
   - **Model Context Protocol (`talentpulse-mcp`):** Exposes all 6 intelligence capabilities cleanly to Claude Desktop, Cursor, or Antigravity via stdio (`uv run talentpulse-mcp`) with zero duplicated business logic.
   - **Zero-Hit Explorer & Privacy Copilot:** Initial load hits **`0` DuckDB requests** (`DUCKDB_HITS: 0`); clicking **Explore All Open Jobs** loads DuckDB-Wasm lazily. Resume uploads/pastes are scrubbed in RAM (`name`, `email`, `phone`, `url`, `address` including Indian `(+91)` / `Road` / `Ward` formats & social handles), inspectable via **View scrubbed text**, filterable by **Target Level**, linked directly to `/salary` and `/skills`, and runnable offline or via any local OpenAI-compatible **Open LLM** (`LLM_BASE_URL` e.g. Ollama).

---

## Architecture

```mermaid
flowchart LR
    A["10 Live ATS & Hiring Feeds\nGreenhouse · Ashby · Lever · Arbeitnow\nHimalayas · SmartRecruiters · HN Algolia\nRecruitee · Remotive · Workable + FX"] -->|Daily ELT| B["DuckDB + dbt Lakehouse\nBronze -> Silver -> Gold\n(55 dbt checks)"]
    B -->|SCD Lifecycle & Vectors| C["Private HF Dataset\nRaw Parquet + Embeddings\n(Zero full-JD leaks in git)"]
    B -->|GroupKFold ML + NPMI + Hype| D["Git Gold Exports (<500 MB)\nfrontend/public/data/*.json\n+ sanitized jobs.parquet"]
    C --> E["FastAPI & MCP Services\nRender 512MB REST + SSE · stdio MCP Server\nLightGBM · Offer Quantiles · Hybrid RRF · PII Scrub"]
    D --> F["Next.js 16 UI (Vercel)\n5 Tabs · Apache ECharts\nLazy DuckDB-Wasm Explorer"]
    E <-->|REST + SSE| F
```

Deep dive on storage boundaries, employer confounding, archival policy, and `$0/mo` memory constraints: **[`docs/architecture.md`](docs/architecture.md)**.

---

## Verified Metrics

Every number below is measured directly from committed outputs (`frontend/public/data/*.json`, `salary_model.json`, `tests/eval_rag.py`, and CI checks):

| Metric Area | Measured Value | Evidence Source |
| :--- | :--- | :--- |
| **Ingestion Volume** | **`18,350` Bronze rows** across `10` active public sources (`120/123` ATS boards healthy) | [`sync_meta.json`](frontend/public/data/sync_meta.json) |
| **Normalized Active Roles** | **`6,095` open roles** (`1,899` remote) across `431` companies (`236` skills) | [`mart_market_pulse.json`](frontend/public/data/mart_market_pulse.json) |
| **Compensation Disclosure** | **`3,859` salaried rows (`63.31%`)** · Global `68.15%` vs India `3.92%` (`n=18`, masked) | [`mart_market_pulse.json`](frontend/public/data/mart_market_pulse.json) |
| **Disclosed Median Comp** | **`$216,104.00 USD`** (`₹19,998,264.16 INR` at `1 USD = ₹92.54` ECB/Frankfurter) | [`mart_market_pulse.json`](frontend/public/data/mart_market_pulse.json) |
| **Salary Model (`GroupKFold`)** | **`LightGBM` selected** (`RMSE_log = 0.4632`, `MAE = $68,673.30`, `R² = 0.0745`) over `Ridge` (`RMSE_log = 0.4826`, `R² = -0.0047`) on `173` company groups | [`salary_model.json`](frontend/public/data/salary_model.json) |
| **Skill Graph & Hype Index** | **`207` nodes · `4,598` NPMI edges · `4` communities** (`Python`: `2,796` / `45.87%`) · **`32` Hype vs. Hiring skills** (`28` plotted live) | [`mart_skill_graph.json`](frontend/public/data/mart_skill_graph.json) |
| **Velocity & Staleness** | **`2,578` fresh · `3,489` watch · `28` stale** (`avg_staleness_score = 26.92`) | [`mart_company_velocity.json`](frontend/public/data/mart_company_velocity.json) |
| **Hybrid RAG Evaluation** | **Hybrid RRF `MRR = 1.0000`, `Recall@10 = 0.3333`** vs Dense (`0.1852`) & BM25 (`0.2963`) on `500` jobs / `27` pairs | [`tests/eval_rag.py`](tests/eval_rag.py) |
| **Test Suites & Bundle** | **`55` dbt tests PASS** · **`45` pytest PASS (incl. 6 MCP tools)** · **Lazy DuckDB-Wasm `DUCKDB_HITS: 0`** | CI + Playwright E2E |

---

## Product Tour

| Market Pulse (`/` + Lazy DuckDB Explorer) | Salary Studio (`/salary` + LightGBM SHAP) |
| :---: | :---: |
| ![Market Pulse](docs/assets/market_pulse.png) | ![Salary Simulator](docs/assets/salary_simulator.png) |
| **Skill Constellation (`/skills` + Louvain Graph)** | **Hype vs. Hiring Matrix (`/skills`)** |
| ![Skill Constellation](docs/assets/skill_constellation.png) | ![Hype vs. Hiring Matrix](docs/assets/hype_vs_hiring.png) |
| **Velocity & Stale Roles (`/velocity`)** | **Resume Copilot (`/copilot` + PII Scrub SSE)** |
| ![Velocity Radar](docs/assets/velocity_radar.png) | ![Resume Copilot](docs/assets/resume_copilot.png) |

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
Open **[`http://localhost:3000`](http://localhost:3000)** — all 5 pages, live LightGBM salary simulation, **Dollars ↔ Rupees Offer Percentile Comparator**, JD staleness checker, Hype vs. Hiring explorer, lazy SQL Job Explorer, and SSE Resume Copilot work locally without any API keys.

*(Optional)* Connect a **free local Open-Weight LLM** (e.g. **Ollama** with `qwen2.5:7b` or `llama3.2:3b`) without an API key by starting the FastAPI backend with `LLM_BASE_URL=http://localhost:11434/v1` and `LLM_MODEL=qwen2.5:7b` (falls back automatically to the grounded `Offline coach` if unreachable).

### 3. Connect TalentPulse as an MCP Server (Claude Desktop / Cursor / Codex)
Expose all 6 read-only tools (`get_market_overview`, `search_open_jobs`, `simulate_salary`, `compare_job_offer`, `check_posting_staleness`, `match_resume_hybrid`) and 2 resources over stdio:

```json
{
  "mcpServers": {
    "talentpulse": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/job-market-intelligence", "run", "talentpulse-mcp"]
    }
  }
}
```

### 4. Re-Run the Daily ELT + ML + Verification Pipeline (Optional)
```bash
# Re-ingest 10 public ATS/board feeds -> dbt build -> ML, Hype & embeddings -> Gold exports
uv run python -m pipeline.run_all

# Code quality, tests & RAG benchmark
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
- **Himalayas** (`himalayas.app`), **Remotive** (`remotive.com`), **Arbeitnow** (`arbeitnow.com`), & **Hacker News / Algolia** (`news.ycombinator.com`): Public job feeds credited across exports and UI footers with direct source links.
- **Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Workable:** Public ATS board endpoints queried respectfully.
- **Frankfurter / European Central Bank:** Reference USD/INR exchange rates.

---

## Resume-Ready Bullet Points

- **Architected an end-to-end `$0/month` job market lakehouse** (`DuckDB`, `dbt-duckdb`, Python, `Next.js 16`, `FastAPI`), ingesting `18,350` multi-source ATS & community postings (`10` live feeds, `120/123` boards healthy) into `6,095` deduplicated roles with `55` automated dbt quality checks and zero copyrighted text leakage in git.
- **Engineered a leakage-safe compensation simulator & offer benchmark** (`LightGBM` vs `Ridge` under `GroupKFold` across `173` company groups / `3,859` disclosed rows, reducing log RMSE to `0.4632` vs `0.4826`), enforcing `MIN_SEGMENT_N = 30` sample masking, USD ↔ INR/LPA offer percentile interpolation, and SHAP partial associations.
- **Built a multi-surface Hybrid RAG & MCP Career Platform** fusing `FastEmbed` (`BAAI/bge-small-en-v1.5` ONNX CPU), `bm25s`, and O\*NET/ESCO skill-cosine via Reciprocal Rank Fusion (`MRR = 1.0000`, `Recall@10 = 0.3333`), exposed over both FastAPI SSE streaming and a 6-tool **Model Context Protocol (`mcp`)** server with in-RAM PII scrubbing.
- **Cut initial web bundle overhead to zero DuckDB bytes** (`DUCKDB_HITS: 0` via Playwright E2E) by lazy-loading `@duckdb/duckdb-wasm` on demand while rendering interactive Apache ECharts Louvain skill networks (`207` nodes, `4,598` edges) and a live PyPI/npm/GitHub **Hype vs. Hiring** matrix.
