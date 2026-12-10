# TalentPulse Architecture & Engineering Trade-Offs

TalentPulse is an end-to-end job market intelligence platform designed to operate at **`$0/month` infrastructure cost** while maintaining strict statistical honesty, zero PII persistence, and clean separation between daily batch analytics and low-memory live inference.

---

## 1. End-to-End System Topology

```mermaid
flowchart TB
    subgraph Ingestion ["1. Daily Batch Ingestion (GitHub Actions Cron · Zero Cost)"]
        Boards["Public ATS & Aggregator Feeds (10 Live + Adzuna Optional)\nGreenhouse · Lever · Ashby · SmartRecruiters · Recruitee · Workable\nHimalayas · Remotive · Arbeitnow · HN Who is Hiring (Algolia) · Frankfurter/ECB FX"]
        Bronze["Bronze Daily Partitions\ndata/bronze/{source}/{date}/*.parquet\n(Gitignored raw + truncated excerpts)"]
        Boards --> Bronze
    end

    subgraph Warehouse ["2. Medallion Lakehouse (DuckDB + dbt-duckdb)"]
        PrevState["Previous Lifecycle State\n(Private HF Dataset: state/prev/)"]
        Dbt["dbt Build (55 tests PASS)\nBronze -> Silver (Canonical Roles & Skills)\n-> Gold Marts & SCD Lifecycle State"]
        NextState["Updated State & Artifacts\n(Private HF Dataset: state/next/, artifacts/)"]
        Bronze --> Dbt
        PrevState --> Dbt
        Dbt --> NextState
    end

    subgraph ML ["3. Offline ML, Graph, Hype & Hybrid RAG Prep"]
        SalaryML["LightGBM vs Ridge (GroupKFold by company)\nQuantile Baselines (p10-p90) + SHAP"]
        SkillGraph["NPMI Co-occurrence Graph\n+ Louvain Communities"]
        HypeIndex["Hype vs. Hiring Index\nPyPI + npm + GitHub Stars vs. ATS Demand"]
        Embeddings["FastEmbed (BAAI/bge-small-en-v1.5)\n384-dim ONNX CPU Vectors"]
        Dbt --> SalaryML
        Dbt --> SkillGraph
        Dbt --> HypeIndex
        Dbt --> Embeddings
        SalaryML --> NextState
        Embeddings --> NextState
    end

    subgraph Publish ["4. Aggregated Public Exports (Git Below 500 MB; HF Overflow Ready)"]
        GoldJSON["frontend/public/data/*.json\nmart_market_pulse.json · mart_salary_bands.json\nmart_skill_demand.json · mart_skill_graph.json\nmart_hype_vs_hiring.json · mart_company_velocity.json\nsalary_model.json · sync_meta.json"]
        PublicDuckDB["frontend/public/data/jobs.parquet\n(Derived metadata only; zero raw JD text)"]
        Dbt --> GoldJSON
        Dbt --> PublicDuckDB
        SalaryML --> GoldJSON
        SkillGraph --> GoldJSON
        HypeIndex --> GoldJSON
    end

    subgraph Serving ["5. Split Production Runtime & MCP Protocol ($0/mo)"]
        Vercel["Vercel Next.js 16 App Router UI\nStatic Gold Charts · Offer Comparator · Lazy DuckDB-Wasm"]
        Render["Render Free Tier FastAPI + Stdio MCP Server\n(512 MB RAM · REST/SSE + 6 MCP tools via app/services/intelligence.py)"]
        GoldJSON --> Vercel
        PublicDuckDB -. "Lazy load on modal click\n(0 bytes on initial page load)" .-> Vercel
        NextState --> Render
        Render <--> |"REST + SSE (with wake-up pill)"| Vercel
    end
```

---

## 2. Storage Layout, Git Boundaries & 500 MB Archival Policy

| Layer | Location | Committed to Git? | Contents & Purpose |
| :--- | :--- | :--- | :--- |
| **Bronze** | `data/bronze/{source}/{date}/*.parquet` | **No** (`.gitignore`) | Daily fetched postings (with truncated description snippets) + daily Frankfurter/ECB FX snapshot. |
| **State & Warehouse** | `data/talentpulse.duckdb`, `data/state/{prev,next}/` | **No** (Private HF Dataset) | Multi-day SCD-like posting history (`first_seen_at`, `last_seen_at`, `repost_count`) needed to track stale/reposted openings without bloating git history. |
| **ML & RAG Artifacts** | `data/artifacts/` | **No** (Private HF Dataset) | Precomputed `float32` FastEmbed vectors, snippet cache, and fitted salary model artifact (`LightGBM`). |
| **Gold Aggregates** | `frontend/public/data/*.json` | **Yes** (`< 500 MB`) | Pre-aggregated dashboard marts (`mart_market_pulse.json`, `mart_skill_demand.json`, `mart_skill_graph.json`, `mart_hype_vs_hiring.json`, `mart_company_velocity.json`, `salary_model.json`, `sync_meta.json`). |
| **Public DuckDB Explorer** | `frontend/public/data/jobs.parquet` | **Yes** (`< 500 MB`) | Sanitized, lightweight metadata file (zero job description text) lazily queried by `@duckdb/duckdb-wasm` only when opening the Job Explorer drawer. |

### Why Split Private HF Storage from Git + 500 MB Overflow Guardrail
Storing daily Parquet partitions and vector embeddings directly in git bloats repository clone times rapidly and leaks third-party job descriptions into permanent commit history. Offloading raw state and dense vectors to a **private Hugging Face Dataset** (`100 GB` free storage) keeps the git repo small while letting CI runners and Render containers hydrate cleanly via `HF_TOKEN` and `HF_STATE_REPO`.

For long-term scalability (`push_public_gold_exports` in `pipeline/ingestion/state_store.py`), every run measures local `.git` size: once repository history exceeds **`500 MB`** and `HF_PUBLIC_GOLD_REPO` is configured, heavy Gold JSON/Parquet exports offload to a public HF Dataset while **`sync_meta.json` stays committed in git** so daily scheduled cron commits remain alive without repository bloat.

---

## 3. Data Coverage, Disclosure Rates & Regional Bias

A core design rule of TalentPulse is **honest statistical presentation**: sample sizes (`n`), disclosure percentages, and coverage gaps are surfaced directly in API responses and UI cards rather than hidden behind smooth averages.

### Current Baseline Snapshot (`6,095` Active Normalized Postings across `195` Domain Groups / `431` Companies)

| Segment | Open Postings | Salaried Rows (`n`) | Pay Disclosure Rate | Median Annualized Comp (USD) |
| :--- | ---: | ---: | ---: | ---: |
| **All Active Roles** | `6,095` | `3,859` | `63.31%` | `$216,104.00` (`₹19,998,264.16` @ `92.54`) |
| **SWE / Full-Stack** | `3,729` | `2,396` | `64.25%` | `$213,000.00` |
| **AI / ML** | `1,535` | `981` | `63.91%` | `$237,262.50` |
| **Data / Cloud** | `831` | `482` | `58.00%` | `$204,100.00` |
| **Global Market** | `5,636` | `3,841` | `68.15%` | `$216,104.00` |
| **India Market** | `459` | `18` | `3.92%` | **Masked (`n < 30`)** |

### Why India Compensation Is Masked (`MIN_SEGMENT_N = 30`)
Across `459` active India-tagged roles in the current public snapshot, only **`18` postings (`3.92%`) disclose explicit compensation**, whereas **`3,841 / 5,636` (`68.15%`) Global roles disclose compensation** (driven strongly by US state pay-transparency laws such as CA, NY, WA, and CO). Because reporting a median on `n = 18` self-selected rows misleads job seekers, any segment with `n < MIN_SEGMENT_N (30)` automatically returns `null` medians/quantiles with an explicit insufficient-sample badge (`18 < 30`). Global benchmarks are never silently backfilled as India estimates.

---

## 4. Machine Learning & Retrieval Engineering Decisions

### Salary Associative Model: Why `LightGBM` Beat `Ridge` (and Why `R²` Is `0.0745`)
Every model is evaluated using **`GroupKFold` cross-validation grouped by company (`173` company groups across `3,859` salaried rows)** targeting `log(salary_mid_usd)`. Grouping by company prevents data leakage where a tree memorizes a single employer's narrow compensation band across train/test splits.

| Model | `RMSE (log)` | `MAE (log)` | `R² (log)` | `RMSE (USD)` | `MAE (USD)` | Verdict |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| **`Ridge`** (Linear L2) | `0.4826` | `0.3488` | `-0.0047` | `$98,867.51` | `$72,697.67` | Baseline |
| **`LightGBM`** (Selected) | **`0.4632`** | **`0.3308`** | **`0.0745`** | **`$94,279.81`** | **`$68,673.30`** | **Winner** |

- **Why LightGBM Won:** Non-linear interactions between skill bundles (e.g., `Kubernetes` + `Go` or `AI Agents` + `PyTorch`), seniority tiers, and remote indicators reduce log RMSE from `0.4826` to `0.4632` and dollar MAE by `$4,024.37` without leaking employer baselines across folds.
- **Why `R² = 0.0745` Is Explicitly Reported (Not Hidden):** Public ATS and startup job boards omit internal leveling codes (L4 vs L6), RSU/equity grants, hiring-manager budgets, and city-level cost multipliers. Expanding startup coverage via Arbeitnow and HN Who is Hiring (`133 -> 173` company groups) increased inter-company pay dispersion cleanly captured by `GroupKFold`. Every estimate and SHAP partial driver is framed strictly as **"association, not cause"** alongside non-parametric empirical segment quantiles (`p10`, `p25`, `median`, `p75`, `p90`).

### Staleness & Hype Telemetry (`mart_company_velocity.json`, `mart_hype_vs_hiring.json`)
- **Stale & Reposted Roles:** Deterministic lifecycle rules score `0–100` using active duration, `repost_count`, edit counts, salary disclosure absence, and skill specificity (`2,578` fresh, `3,489` watch, `28` stale; mean score `26.92` across `431` employers) without accusing companies of fake hiring.
- **Hype vs. Hiring Index (`pipeline/ml/hype_vs_hiring.py`):** Correlates open-source adoption (`pypistats.org` + `api.npmjs.org` 30-day downloads and `api.github.com` stargazers, optionally authenticated via `GITHUB_TOKEN`) with live ATS job volume across `32` curated developer skills (`28` plotted above non-null OSS threshold across `Core Standard`, `Silent Workhorse`, `Early Hype`, and `Niche Specialist`).

### Hybrid Skill Graph & Resume RAG (`tests/eval_rag.py`)
Resume-to-job matching combines **three complementary signals via Reciprocal Rank Fusion (RRF)**:
1. **Dense Semantic Similarity:** `FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-dimensional ONNX CPU vectors without PyTorch) scored via normalized cosine matrix multiplication.
2. **BM25 Lexical Retrieval (`bm25s`):** Exact keyword matching for framework names, acronyms, and versioned tech.
3. **Structured Skill Cosine:** Binary overlap against `236` canonical skills (`135` frequent skills modeled in ML; `207` connected in the NPMI graph across `4,598` edges and `4` Louvain communities).

Evaluated across `27` golden persona-to-role test pairs over a `500`-job frozen snapshot:

| Retrieval Mode | `Recall@10` | `MRR` | Notes |
| :--- | ---: | ---: | :--- |
| Dense Only | `0.1852` | `1.0000` | High precision top-1, weaker multi-role recall |
| BM25 Only | `0.2963` | `0.8333` | Misses synonym matches (`k8s` vs `Kubernetes`) |
| **Hybrid RRF (Production)** | **`0.3333`** | **`1.0000`** | **Best combined Recall@10 & top-rank precision** |

- **Zero PII Persistence:** Before running any LLM call or returning analysis, `pii_redactor.py` strips emails, phone numbers, URLs/LinkedIn links, street addresses, and detected candidate names from both resume text and follow-up messages in RAM.
- **Zero-Key Template Fallback:** When `LLM_API_KEY` is unset, `llm_client.py` switches seamlessly to deterministic SSE streaming grounded in the retrieved roles and matched/missing skills.
- **Shared Service Core for FastAPI & MCP (`backend/app/services/intelligence.py`, `backend/app/mcp_server.py`):** All query, salary simulation, offer percentile interpolation (`benchmark_job_offer`), staleness, and Hybrid RRF resume matching helpers live once in `intelligence.py` and serve both REST/SSE routes and 6 read-only MCP stdio tools (`uv run talentpulse-mcp`), logging strictly to `stderr` so JSON-RPC frames remain uncorrupted.

---

## 5. `$0/mo` Runtime Constraints & Frontend Performance Trade-Offs

1. **Render Free Tier (`512 MB RAM`) + Cold Starts:**
   - Hosting semantic inference alongside `duckdb` and `LightGBM` inside `512 MB` requires avoiding heavy `torch` dependencies: `FastEmbed` runs `BAAI/bge-small-en-v1.5` cleanly via ONNX Runtime on CPU, paired with `--workers 1`, `float32` normalized embedding matrices, lazy artifact hydration, and request limits (`MAX_BODY_BYTES = 2 MB`, `MAX_PDF_PAGES = 10`, `slowapi` rate limiting).
   - Because Render Free spins down after idle periods, `BackendStatusBanner.tsx` pings `/api/health` on interactive pages and displays a friendly progress/retry banner (*"Waking up the backend (about 1–2 min)…"*) while static Gold dashboards load instantly from Vercel's CDN.
2. **Zero-Hit Lazy DuckDB-Wasm Loading:**
   - `lib/duckdb.ts` imports `@duckdb/duckdb-wasm` dynamically **only inside the client click handler** of `JobExplorerPanel.tsx`, verified by Playwright E2E assertions (`DUCKDB_HITS: 0` on initial page load).

---

## 6. Data Rights & Licensing Boundaries

- **No Full Job Descriptions in Public Git or DuckDB:** Publicly hosted files contain only aggregated counts, normalized taxonomy tags, statistical quantiles, salaries, company names, and outbound listing links. Full text never enters version control.
- **Third-Party Attributions:**
  - **O\*NET 31.0:** U.S. Department of Labor, Employment and Training Administration (CC BY 4.0) — occupational alignment.
  - **ESCO:** European Commission — skill classification alignment.
  - **Himalayas, Remotive, Arbeitnow, Hacker News (Algolia), Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Workable:** Public ATS & hiring feeds credited in `AttributionFooter.tsx` and `sync_meta.json`, linking back to original postings.
  - **Frankfurter / ECB:** Free reference exchange rates used solely for daily USD/INR reporting (`1 USD = 92.54 INR` on `2026-12-08`).
