# TalentPulse Architecture & Engineering Trade-Offs

TalentPulse is an end-to-end job market intelligence platform designed to operate at **`$0/month` infrastructure cost** while maintaining strict statistical honesty, zero PII persistence, and clean separation between daily batch analytics and low-memory live inference.

---

## 1. End-to-End System Topology

```mermaid
flowchart TB
    subgraph Ingestion ["1. Daily Batch Ingestion (GitHub Actions Cron · Zero Cost)"]
        Boards["Public ATS & Aggregator Feeds (8 Live + Adzuna Optional)\nGreenhouse · Lever · Ashby · SmartRecruiters · Recruitee · Workable\nHimalayas · Remotive · Adzuna (Optional) · Frankfurter/ECB FX"]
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

    subgraph ML ["3. Offline ML, Graph & Hybrid RAG Prep"]
        SalaryML["LightGBM vs Ridge (GroupKFold by company)\nQuantile Baselines (p10-p90) + SHAP"]
        SkillGraph["NPMI Co-occurrence Graph\n+ Louvain Communities"]
        Embeddings["Sentence-Transformer Embeddings\n+ Canonical Skill Matrix"]
        Dbt --> SalaryML
        Dbt --> SkillGraph
        Dbt --> Embeddings
        SalaryML --> NextState
    end

    subgraph Publish ["4. Aggregated Public Exports (Committed to Git)"]
        GoldJSON["frontend/public/data/*.json\nmart_market_pulse.json · mart_salary_bands.json\nmart_skill_demand.json · mart_skill_graph.json\nmart_company_velocity.json · salary_model.json\nsync_meta.json"]
        PublicDuckDB["frontend/public/data/talentpulse_public.duckdb\n(Aggregated + sanitized explorer subset; NO raw JD text)"]
        Dbt --> GoldJSON
        Dbt --> PublicDuckDB
        SalaryML --> GoldJSON
        SkillGraph --> GoldJSON
    end

    subgraph Serving ["5. Split Production Runtime ($0/mo)"]
        Vercel["Vercel Next.js 16 App Router UI\nStatic Gold Charts + Lazy DuckDB-Wasm Explorer"]
        Render["Render Free Tier FastAPI Container\n(512 MB RAM · /api/salary · /api/ghost · /api/copilot)"]
        GoldJSON --> Vercel
        PublicDuckDB -. "Lazy load on modal click\n(0 bytes on initial page load)" .-> Vercel
        NextState --> Render
        Render <--> |"REST + SSE (with wake-up banner)"| Vercel
    end
```

---

## 2. Storage Layout & Git Privacy Boundaries

| Layer | Location | Committed to Git? | Contents & Purpose |
| :--- | :--- | :--- | :--- |
| **Bronze** | `data/bronze/{source}/{date}/*.parquet` | **No** (`.gitignore`) | Daily fetched postings (with truncated description snippets `<= 2,000` chars where applicable) + daily Frankfurter/ECB FX snapshot. |
| **State & Warehouse** | `data/talentpulse.duckdb`, `data/state/{prev,next}/` | **No** (Private HF Dataset) | Multi-day SCD-like posting history (`first_seen_at`, `last_seen_at`, `repost_count`) needed to track stale/reposted openings without exploding git history. |
| **ML & RAG Artifacts** | `data/artifacts/` | **No** (Private HF Dataset) | Precomputed `float32` job embeddings, TF-IDF/BM25 lexical index metadata, canonical skill binary matrix, and fitted salary model artifact (`LightGBM`). |
| **Gold Aggregates** | `frontend/public/data/*.json` | **Yes** | Pre-aggregated dashboard marts (`mart_market_pulse.json`, `mart_salary_bands.json`, `mart_skill_demand.json`, `mart_skill_graph.json`, `mart_company_velocity.json`, `salary_model.json`, `sync_meta.json`). |
| **Public DuckDB Explorer** | `frontend/public/data/talentpulse_public.duckdb` | **Yes** | Sanitized, lightweight DuckDB file (excluding full raw job description text) lazily fetched by `@duckdb/duckdb-wasm` only when the user opens the SQL Job Explorer drawer. |

### Why Split Private HF Storage from Git?
Storing daily Parquet partitions, multi-day job diffs, and vector embeddings directly in git bloats repository clone times rapidly and leaks copyrighted third-party job descriptions into permanent commit history. Offloading raw state and dense vectors to a **private Hugging Face Dataset** (`100 GB` free storage) keeps the git repo tiny, respects content boundaries, and allows stateless CI runners and Render containers to hydrate cleanly via `HF_TOKEN` and `HF_STATE_REPO`.

---

## 3. Data Coverage, Disclosure Rates & Regional Bias

A core design rule of TalentPulse is **honest statistical presentation**: sample sizes (`n`), disclosure percentages, and coverage gaps are surfaced directly in API responses and UI cards rather than hidden behind smooth averages.

### Current Baseline Snapshot (`5,775` Active Normalized Postings across `196`–`200` Companies)

| Segment | Open Postings | Salaried Rows (`n`) | Pay Disclosure Rate | Median Annualized Comp (USD) |
| :--- | ---: | ---: | ---: | ---: |
| **All Active Roles** | `5,775` | `3,812` | `66.01%` | `$217,292.91` (`₹20,108,285.84` @ `92.54`) |
| **SWE / Full-Stack** | `3,579` | `2,374` | `66.33%` | `$213,000.00` |
| **AI / ML** | `1,406` | `958` | `68.14%` | `$238,000.00` |
| **Data / Cloud** | `790` | `480` | `60.76%` | `$205,850.00` |
| **Global Market** | `5,327` | `3,797` | `71.28%` | `$217,550.00` |
| **India Market** | `448` | `15` | `3.35%` | **Masked (`n < 30`)** |

### Why India Compensation Is Masked (`MIN_SEGMENT_N = 30`)
Across `448` active India-tagged roles in the current public ATS snapshot, only **`15` postings (`3.35%`) disclose explicit compensation**, whereas **`3,797 / 5,327` (`71.28%`) Global roles disclose compensation** (driven strongly by US state pay-transparency laws such as CA, NY, WA, and CO). Because reporting a median on `n = 15` noisy, self-selected rows misleads job seekers, any segment with `n < MIN_SEGMENT_N (30)` automatically returns `null` medians/quantiles with an explicit insufficient-sample badge (`15 < 30`). Global benchmarks are never silently backfilled as India estimates.

---

## 4. Machine Learning & Retrieval Engineering Decisions

### Salary Associative Model: Why `LightGBM` Beat `Ridge` (and Why `R²` Is `0.1009`)
Every model is evaluated using **`GroupKFold` cross-validation grouped by company (`133` company groups across `3,812` salaried rows)** targeting `log1p(salary_mid_usd)`. Grouping by company prevents data leakage where a decision tree memorizes a single employer's narrow compensation band across train/test splits.

| Model | `RMSE (log1p)` | `MAE (log1p)` | `R² (log1p)` | `RMSE (USD)` | `MAE (USD)` | Verdict |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- |
| **`Ridge`** (Linear L2) | `0.4620` | `0.3352` | `0.0290` | `$96,402.58` | `$70,702.81` | Baseline |
| **`LightGBM`** (Selected) | **`0.4445`** | **`0.3190`** | **`0.1009`** | **`$92,549.38`** | **`$67,308.36`** | **Winner** |

- **Why LightGBM Won:** Non-linear interactions between skill bundles (e.g., `Kubernetes` + `Go` or `AI Agents` + `Python`), seniority tiers, and remote indicators reduce log RMSE from `0.4620` to `0.4445` and dollar MAE by `$3,394.45` without leaking company identity across folds.
- **Why `R² = 0.1009` Is Explicitly Reported (Not Hidden):** Public ATS JSON endpoints lack internal leveling codes (L4 vs L6), equity/RSU grants, hiring-manager urgency, and sub-national cost-of-labor multipliers. Furthermore, voluntary disclosure introduces selection bias and employer confounding across disclosed boards. Consequently, every salary estimate and SHAP feature driver in TalentPulse is framed as **"association, not cause"** paired with non-parametric empirical segment quantiles (`p10`, `p25`, `median`, `p75`, `p90`).

### Staleness & Repost Monitoring (`mart_company_velocity.json`)
Because ATS APIs do not reliably stamp "ghost job" status, TalentPulse avoids making unverified accusations. Instead, deterministic lifecycle rules compute a `0–100` staleness score combining active open duration (`>= 45` days), `repost_count`, and missing/stale update timestamps, surfacing roles under neutral framing (**"Stale & reposted roles"**: `2,256` fresh, `3,492` watch, `27` stale, mean score `27.98` across `200` companies).

### Hybrid Skill Graph & Resume RAG (`tests/eval_rag.py`)
Resume-to-job matching combines **three complementary signals via Reciprocal Rank Fusion (RRF)**:
1. **Dense Semantic Similarity:** `FastEmbed` (`BAAI/bge-small-en-v1.5`, 384-dimensional ONNX CPU vectors without PyTorch) scored via normalized cosine matrix multiplication.
2. **BM25 Lexical Retrieval (`bm25s`):** Exact keyword matching for framework names, acronyms, and versioned tech.
3. **Structured Skill Cosine:** Binary overlap against `234` canonical skills (`135` frequent skills modeled in ML; `204` connected in the NPMI graph) aligned with an O*NET 31.0 / ESCO taxonomy.

Evaluated across `27` golden persona-to-role test pairs over a `500`-job frozen snapshot:

| Retrieval Mode | `Recall@10` | `MRR` | Notes |
| :--- | ---: | ---: | :--- |
| Dense Only | `0.1852` | `1.0000` | High precision top-1, weaker multi-role recall |
| BM25 Only | `0.2963` | `0.8333` | Misses synonym matches (`k8s` vs `Kubernetes`) |
| **Hybrid RRF (Production)** | **`0.3333`** | **`1.0000`** | **Best combined Recall@10 & top-rank precision** |

- **Zero PII Persistence:** Before running any LLM call or returning analysis, `pii_redactor.py` strips emails, phone numbers, URLs/LinkedIn links, street addresses, and detected candidate names from both resume text and follow-up user messages in memory, returning transparency counts (`emails`, `phones`, `links`, `addresses`, `names`) to the UI.
- **Zero-Key Template Fallback:** When `LLM_API_KEY` is unset, `llm_client.py` switches seamlessly to deterministic SSE streaming grounded in the retrieved roles and matched/missing skills.

---

## 5. `$0/mo` Runtime Constraints & Frontend Performance Trade-Offs

1. **Render Free Tier (`512 MB RAM`) + Cold Starts:**
   - Hosting semantic inference alongside `duckdb` and `LightGBM` inside `512 MB` requires avoiding heavy `torch` dependencies: `FastEmbed` runs `BAAI/bge-small-en-v1.5` cleanly via ONNX Runtime on CPU, paired with `--workers 1`, `float32` normalized embedding matrices, lazy artifact hydration, and request limits (`MAX_BODY_BYTES = 2 MB`, `MAX_PDF_PAGES = 10`, `slowapi` rate limiting).
   - Because Render Free spins down after `15` minutes of idle traffic, `BackendStatusBanner.tsx` pings `/api/health` on interactive pages and displays a friendly retry/progress banner (*"Waking up the backend (about 1–2 min)…"*) while static Gold dashboards remain instant from Vercel's CDN.
2. **Zero-Hit Lazy DuckDB-Wasm Loading:**
   - Shipping `@duckdb/duckdb-wasm` in the main Next.js bundle would degrade First Contentful Paint by several megabytes. `lib/duckdb.ts` imports DuckDB-Wasm dynamically **only inside the client click handler** of `JobExplorerPanel.tsx`, verified by Playwright E2E assertions (`FIRST_LOAD_SCRIPTS: 11`, `DUCKDB_HITS: 0` on initial page load).
3. **Interactive Charting Stability:**
   - Static tables, KPIs, and interactive Apache ECharts graphs (market pulse bars, salary boxplots + SHAP waterfalls, Louvain constellation network, staleness matrices) all load cleanly in light/dark themes with URL-synced filter state (`role`, `region`, `remote`).

---

## 6. Data Rights & Licensing Boundaries

- **No Full Job Descriptions in Public Git or DuckDB:** Publicly hosted files contain only aggregated counts, normalized taxonomy tags, statistical quantiles, salaries, company names, and outbound ATS links. Full text never enters version control.
- **Third-Party Attributions:**
  - **O\*NET 31.0:** U.S. Department of Labor / Employment and Training Administration (CC BY 4.0) — occupational alignment.
  - **ESCO:** European Commission — multilingual skill & occupation classification alignment.
  - **Himalayas, Remotive, Greenhouse, Lever, Ashby, SmartRecruiters, Recruitee, Workable:** Public ATS & remote job board feeds credited in `AttributionFooter.tsx` and `sync_meta.json`, linking back to original posting URLs.
  - **Frankfurter / ECB:** Free reference exchange rates used solely for daily USD/INR reporting (`1 USD = 92.54 INR` on `2026-12-08`).
