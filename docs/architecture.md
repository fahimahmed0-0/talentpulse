# TalentPulse Architecture & Methodology Notes

## 1. Storage & Data Isolation

| Layer | Location | Committed to Git? | Contents |
|---|---|---|---|
| **Bronze** | `data/bronze/<source>/<YYYY-MM-DD>/*.parquet` | No (`/data/` ignored) | Raw normalized snapshots written by `dlt` |
| **State (`prev/` & `next/`)** | Private Hugging Face Dataset (`HF_STATE_REPO`), or `data/state/` locally | No | `job_history.parquet`, `job_descriptions.parquet` (deduped by `content_hash`), `daily_totals.parquet` |
| **Gold Exports** | `frontend/public/data/*.json` | Yes (committed by daily cron) | Derived aggregates (`mart_market_pulse.json`, `sync_meta.json`) with **zero full JD text** |

Reading state from `data/state/prev/` and writing updated state to `data/state/next/` prevents DuckDB read/write corruption when `dbt build` merges history within a single run.

---

## 2. Ingestion, Reliability & Data Rights

- **ATS & Board APIs (9 Sources):**
  - **6 Direct ATS JSON Feeds:** Greenhouse (`?content=true&pay_transparency=true`), Lever (`?mode=json`), Ashby (`?includeCompensation=true`), SmartRecruiters, Workable, and Recruitee across **123 verified company boards** (`config/companies_registry.json`).
  - **3 Job-Board Feeds:** Himalayas (cursor-paginated), Remotive (queried **once per day**), and Adzuna IN/US (skipped cleanly when `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` are unset).
- **Fault Isolation & Volume Guardrail:** Each source executes inside its own `try/except`. The pipeline fails only if **all** sources yield `0` rows or total Bronze volume drops below **50% of the trailing 7-day median** (`daily_totals.parquet`).
- **Registry Health (`check_registry.py`):** Flags 404 (`dead_tokens`) and 0-target-job (`zero_job_tokens`) company boards in `sync_meta.json`.
- **Data Rights & Attribution:** Public exports store derived metrics, `apply_url`, and source attributions (`Himalayas`, `Remotive`). Full job descriptions stay private in `job_descriptions.parquet`.

---

## 3. Silver Normalization, Deduplication & Reposts

- **Seed-Driven Classification (`stg_jobs`):** Maps titles to 3 target role families (`SWE / Full-Stack`, `AI / ML`, `Data / Cloud`) and 6 seniority tiers + `unknown`; normalizes city aliases (`Bangalore -> Bengaluru`, `Gurgaon -> Gurugram`); classifies `work_mode` (`remote`, `hybrid`, `onsite`) and `remote_eligible_india` (`true`, `false`, `unknown`).
- **Cross-Source Deduplication (`int_deduped_jobs`):** Computes `cross_source_key` from normalized company name, title, and location. When an identical posting appears on both a direct ATS and a job board, **the direct ATS row wins**. Separate concurrent openings at the same employer remain distinct jobs.
- **Lifecycle & Reposts (`int_job_history`):** Tracks `first_seen_at` (using earlier `source_posted_at` when available), `last_seen_at`, `closed_at`, `days_open`, `edit_count`, and `repost_count` (new `source_job_id` sharing a `cross_source_key` within 60 days of a previous close).

---

## 4. Compensation Extraction, FX & Regional Disclosure Reality

- **Parser Priority (`int_salaries_fx`):**
  1. Structured compensation JSON (Greenhouse `pay_input_ranges` in cents, Lever `salaryRange`, Ashby `summaryComponents` / tier summaries, Recruitee `salary`, Himalayas `min/maxSalary`, Adzuna `salary_min/max`). **Adzuna rows flagged `salary_is_predicted=true` are dropped.**
  2. Regex text fallback (`12-18 LPA`, `₹15,00,000`, `$120k-$150k`, hourly `×2080`, monthly `×12`) rejecting funding/stipend/`401(k)` false positives.
- **FX & Bounds:** Converts source currencies using live **Frankfurter (ECB) daily rates** (`1 USD = 92.54 INR` on `2026-12-08`, falling back to `fx_fallback.csv` when offline). All figures are **nominal FX, not PPP**, and enforce annualized bounds `[$3,000, $1,500,000]` USD.
- **Minimum Sample Guardrail:** Segments with `n_salaries < MIN_SEGMENT_N` (`30`) are masked (`null` in JSON, *"not enough data"* in UI).

### Measured Salary Disclosure Rates (Live Baseline: `2026-12-09`)

From **6,017 open target postings** across **8 active sources** (Adzuna skipped locally):

| Region | Open Target Roles | Disclosed Salaries (`n`) | Disclosure Rate | Structured vs. Text Parsed | Notes |
|---|---:|---:|---:|---:|---|
| **Global** | 5,563 | 3,970 | **71.36%** | 3,020 structured / 950 parsed | Driven by US/EU pay-transparency laws on Greenhouse/Ashby/Lever |
| **India** | 454 | 15 | **3.30%** | 15 structured / 0 parsed | **Masked (`< 30`)** in Gold marts; Indian ATS postings rarely state pay |

**Coverage & Skew Caveats:**
1. *India sample composition:* India coverage reflects global product companies' Indian engineering centers plus VC-funded tech startups on public ATS platforms—not the broader domestic IT services market.
2. *Multi-country global listings:* Roughly 6 of the 15 disclosed "India" rows are multi-country postings (`United States | ... | India`) carrying a USD compensation range, while the rest reflect India-specific INR ranges (e.g., Coinbase India, Waymo India, Anyscale Bengaluru). Masking medians below `n = 30` prevents small-sample distortion.
