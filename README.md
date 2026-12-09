# TalentPulse — Job Market Intelligence

End-to-end job market analytics platform tracking open engineering, AI/ML, and data roles across India and global remote hubs using public ATS feeds, DuckDB + dbt, and Next.js.

> **Status:** Phase 1 (Thin Vertical Slice) built and verified locally. Full multi-phase roadmap lives in [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md) and [TASKS.md](TASKS.md).

## What Runs Today (Phase 1)

1. **Bronze Ingestion (`dlt` + `httpx`):** Pulls live job boards across 34 verified Greenhouse, Lever, and Ashby employers into partitioned daily Parquet snapshots (`data/bronze/<source>/<date>/`).
2. **State & Medallion Modeling (`DuckDB` + `dbt-duckdb`):**
   - `stg_jobs`: strips HTML, normalizes timestamps, maps role families (`SWE / Full-Stack`, `AI / ML`, `Data / Cloud`) and regions (`India`, `Global`).
   - `int_job_history` & `int_job_descriptions`: tracks `first_seen_at`, `last_seen_at`, `is_open`, and deduplicates descriptions by `content_hash`.
   - `mart_market_pulse`: exports `frontend/public/data/mart_market_pulse.json` and `sync_meta.json`.
3. **Frontend (`Next.js` + `Tailwind` + `shadcn/ui` + `ECharts`):** Renders the Market Pulse dashboard with role/region filtering, volume charts, source health, and sync telemetry.

## Run Locally (Zero API Keys Required)

### 1. Run the ELT Pipeline
```powershell
uv sync
uv run python -m pipeline.run_all
```
*(Without `HF_TOKEN` / `HF_STATE_REPO`, state persists locally between `data/state/next/` and `data/state/prev/`.)*

### 2. Run Tests & Linting
```powershell
uv run ruff check .
uv run pytest -v
```

### 3. Run the Frontend
```powershell
cd frontend
npm ci
npm run dev
```
Open `http://localhost:3000`.
