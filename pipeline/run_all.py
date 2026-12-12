"""Single CLI entrypoint for the TalentPulse daily ELT pipeline.

Order of operations:
1. pull_state(): fetch previous Parquet state into data/state/prev/
2. run_ingestion(): fetch job boards -> data/bronze/<source>/<date>/*.parquet
3. Guardrail check: fail if total_rows == 0 or < 50% of trailing 7-day median
4. dbt build: seeds + stg_jobs -> history/dedupe/salaries -> mart_market_pulse + tests
5. export_gold(): write frontend/public/data/mart_market_pulse.json and sync_meta.json
6. Update daily_totals.parquet and push_state()
"""

from __future__ import annotations

import json
import logging
import os
import statistics
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import httpx

from config.settings import Settings, get_settings
from pipeline.ingestion.board_clients import ATTRIBUTION_REQUIRED
from pipeline.ingestion.run_ingestion import ALL_SOURCES, run_ingestion
from pipeline.ingestion.state_store import (
    pull_artifacts,
    pull_state,
    push_artifacts,
    push_public_gold_exports,
    push_state,
)
from pipeline.ml.embedder import EmbeddingBackend
from pipeline.ml.run_ml import run_ml

logger = logging.getLogger(__name__)

DBT_PROJECT_DIR = Path("pipeline/dbt_project")
DEFAULT_PUBLIC_DATA_DIR = Path("frontend/public/data")


def check_trailing_volume_guardrail(
    prev_totals_path: Path,
    run_date: str,
    total_rows: int,
) -> None:
    """Fail if every source yielded 0 rows or volume drops < 50% of trailing 7d median."""
    if total_rows <= 0:
        raise RuntimeError("All ingestion sources returned 0 rows; aborting dbt & state push.")

    if not prev_totals_path.exists():
        return

    con = duckdb.connect(":memory:")
    try:
        rows = con.execute(
            f"""
            SELECT total_bronze_rows
            FROM read_parquet('{prev_totals_path.as_posix()}')
            WHERE CAST(run_date AS VARCHAR) < ?
              AND total_bronze_rows > 0
            ORDER BY run_date DESC
            LIMIT 7
            """,
            [run_date],
        ).fetchall()
    finally:
        con.close()

    prior_counts = [int(r[0]) for r in rows]
    if not prior_counts:
        return

    median_7d = statistics.median(prior_counts)
    if total_rows < 0.5 * median_7d:
        raise RuntimeError(
            f"Ingestion volume guardrail tripped for {run_date}: "
            f"{total_rows} rows < 50% of trailing 7-day median ({median_7d:.0f})."
        )


def write_updated_daily_totals(
    *,
    prev_totals_path: Path,
    next_totals_path: Path,
    run_date: str,
    total_bronze_rows: int,
    total_open_jobs: int,
) -> None:
    """Persist trailing daily totals into state/next/daily_totals.parquet."""
    next_totals_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            f"""
            COPY (
                WITH prior AS (
                    SELECT
                        CAST(run_date AS DATE) AS run_date,
                        CAST(total_bronze_rows AS BIGINT) AS total_bronze_rows,
                        CAST(total_open_jobs AS BIGINT) AS total_open_jobs
                    FROM read_parquet('{prev_totals_path.as_posix()}')
                    WHERE CAST(run_date AS VARCHAR) <> ?
                ),
                today AS (
                    SELECT
                        CAST(? AS DATE) AS run_date,
                        CAST(? AS BIGINT) AS total_bronze_rows,
                        CAST(? AS BIGINT) AS total_open_jobs
                )
                SELECT * FROM prior
                UNION ALL
                SELECT * FROM today
                ORDER BY run_date ASC
            ) TO '{next_totals_path.as_posix()}' (FORMAT PARQUET)
            """,
            [run_date, run_date, total_bronze_rows, total_open_jobs],
        )
    finally:
        con.close()


def run_dbt_build(
    *,
    settings: Settings,
    bronze_glob: str,
    run_date: str,
    registry_path: Path = Path("config/companies_registry.json"),
    dbt_project_dir: Path = DBT_PROJECT_DIR,
) -> None:
    """Execute `dbt build` against DuckDB with resolved path vars."""
    settings.state_next_dir.mkdir(parents=True, exist_ok=True)
    settings.duckdb_path.parent.mkdir(parents=True, exist_ok=True)

    fx_path = settings.DATA_DIR / "fx_rates.json"
    dbt_vars = {
        "bronze_glob": bronze_glob,
        "registry_path": registry_path.resolve().as_posix(),
        "state_prev_dir": settings.state_prev_dir.resolve().as_posix(),
        "state_next_dir": settings.state_next_dir.resolve().as_posix(),
        "fx_rates_path": fx_path.resolve().as_posix(),
        "min_segment_n": settings.MIN_SEGMENT_N,
        "run_date": run_date,
    }
    env = os.environ.copy()
    env["TP_DUCKDB_PATH"] = settings.duckdb_path.resolve().as_posix()
    env["TP_FX_RATES_PATH"] = fx_path.resolve().as_posix()

    cmd = [
        sys.executable,
        "-m",
        "dbt.cli.main",
        "build",
        "--project-dir",
        str(dbt_project_dir.resolve()),
        "--profiles-dir",
        str(dbt_project_dir.resolve()),
        "--vars",
        json.dumps(dbt_vars),
    ]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        logger.error("dbt build failed:\n%s\n%s", result.stdout, result.stderr)
        raise RuntimeError(f"dbt build failed with exit code {result.returncode}")
    logger.info("dbt build succeeded")


def _table_has_column(con: duckdb.DuckDBPyConnection, table_name: str, column: str) -> bool:
    cols = {row[0] for row in con.execute(f"DESCRIBE SELECT * FROM {table_name}").fetchall()}
    return column in cols


def export_gold_json(
    *,
    settings: Settings,
    run_meta: dict[str, Any],
    public_data_dir: Path = DEFAULT_PUBLIC_DATA_DIR,
) -> tuple[Path, Path]:
    """Export mart_market_pulse.json and sync_meta.json for the frontend."""
    public_data_dir.mkdir(parents=True, exist_ok=True)
    pulse_path = public_data_dir / "mart_market_pulse.json"
    sync_path = public_data_dir / "sync_meta.json"
    min_n = settings.MIN_SEGMENT_N

    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    try:
        has_salary_cols = _table_has_column(con, "mart_market_pulse", "n_salaries")
        deduped_exists = (
            con.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_name = 'int_deduped_jobs'"
            ).fetchone()[0]
            > 0
        )
        base_jobs_table = "int_deduped_jobs" if deduped_exists else "int_job_history"

        if has_salary_cols:
            mart_rows = con.execute(
                """
                SELECT
                    CAST(metric_date AS VARCHAR) AS metric_date,
                    role_family,
                    region,
                    CAST(open_jobs AS BIGINT) AS open_jobs,
                    CAST(remote_jobs AS BIGINT) AS remote_jobs,
                    CAST(companies_count AS BIGINT) AS companies_count,
                    CAST(n_salaries AS BIGINT) AS n_salaries,
                    CAST(disclosure_rate AS DOUBLE) AS disclosure_rate,
                    CAST(median_salary_usd AS DOUBLE) AS median_salary_usd,
                    CAST(median_salary_inr AS DOUBLE) AS median_salary_inr,
                    CAST(remote_eligible_india_share AS DOUBLE) AS remote_eligible_india_share
                FROM mart_market_pulse
                ORDER BY metric_date ASC, role_family ASC, region ASC
                """
            ).fetchall()
        else:
            raw_rows = con.execute(
                """
                SELECT
                    CAST(metric_date AS VARCHAR) AS metric_date,
                    role_family,
                    region,
                    CAST(open_jobs AS BIGINT) AS open_jobs,
                    CAST(remote_jobs AS BIGINT) AS remote_jobs,
                    CAST(companies_count AS BIGINT) AS companies_count
                FROM mart_market_pulse
                ORDER BY metric_date ASC, role_family ASC, region ASC
                """
            ).fetchall()
            mart_rows = [(*r, 0, 0.0, None, None, 0.0) for r in raw_rows]

        salaries_exists = (
            con.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_name = 'int_salaries_fx'"
            ).fetchone()[0]
            > 0
        )
        if salaries_exists:
            summary_row = con.execute(
                f"""
                SELECT
                    COUNT(*) AS total_open_jobs,
                    COUNT(*) FILTER (WHERE coalesce(j.remote_flag, false)) AS remote_jobs,
                    COUNT(DISTINCT nullif(j.company_domain, '')) AS companies_count,
                    CAST(MIN(j.first_seen_at) AS VARCHAR) AS history_start_date,
                    COUNT(s.salary_mid_usd) AS n_salaries,
                    MEDIAN(s.salary_mid_usd) AS median_salary_usd,
                    MEDIAN(s.salary_mid_inr) AS median_salary_inr
                FROM {base_jobs_table} AS j
                LEFT JOIN int_salaries_fx AS s
                    ON j.source = s.source AND j.source_job_id = s.source_job_id
                WHERE j.is_open = true
                """
            ).fetchone()
            role_rows = con.execute(
                f"""
                SELECT
                    j.role_family,
                    COUNT(*) AS open_jobs,
                    COUNT(*) FILTER (WHERE coalesce(j.remote_flag, false)) AS remote_jobs,
                    COUNT(DISTINCT nullif(j.company_domain, '')) AS companies_count,
                    COUNT(s.salary_mid_usd) AS n_salaries,
                    MEDIAN(s.salary_mid_usd) AS median_salary_usd,
                    MEDIAN(s.salary_mid_inr) AS median_salary_inr
                FROM {base_jobs_table} AS j
                LEFT JOIN int_salaries_fx AS s
                    ON j.source = s.source AND j.source_job_id = s.source_job_id
                WHERE j.is_open = true
                GROUP BY j.role_family
                ORDER BY open_jobs DESC, j.role_family ASC
                """
            ).fetchall()
            region_rows = con.execute(
                f"""
                SELECT
                    j.region,
                    COUNT(*) AS open_jobs,
                    COUNT(*) FILTER (WHERE coalesce(j.remote_flag, false)) AS remote_jobs,
                    COUNT(DISTINCT nullif(j.company_domain, '')) AS companies_count,
                    COUNT(s.salary_mid_usd) AS n_salaries,
                    MEDIAN(s.salary_mid_usd) AS median_salary_usd,
                    MEDIAN(s.salary_mid_inr) AS median_salary_inr
                FROM {base_jobs_table} AS j
                LEFT JOIN int_salaries_fx AS s
                    ON j.source = s.source AND j.source_job_id = s.source_job_id
                WHERE j.is_open = true
                GROUP BY j.region
                ORDER BY open_jobs DESC, j.region ASC
                """
            ).fetchall()
            role_region_rows = con.execute(
                f"""
                SELECT
                    j.role_family,
                    j.region,
                    COUNT(*) AS open_jobs,
                    COUNT(*) FILTER (WHERE coalesce(j.remote_flag, false)) AS remote_jobs,
                    COUNT(DISTINCT nullif(j.company_domain, '')) AS companies_count,
                    COUNT(s.salary_mid_usd) AS n_salaries,
                    MEDIAN(s.salary_mid_usd) AS median_salary_usd,
                    MEDIAN(s.salary_mid_inr) AS median_salary_inr
                FROM {base_jobs_table} AS j
                LEFT JOIN int_salaries_fx AS s
                    ON j.source = s.source AND j.source_job_id = s.source_job_id
                WHERE j.is_open = true
                GROUP BY j.role_family, j.region
                ORDER BY j.role_family ASC, j.region ASC
                """
            ).fetchall()
        else:
            row_s = con.execute(
                f"""
                SELECT
                    COUNT(*),
                    COUNT(*) FILTER (WHERE coalesce(remote_flag, false)),
                    COUNT(DISTINCT nullif(company_domain, '')),
                    CAST(MIN(first_seen_at) AS VARCHAR)
                FROM {base_jobs_table}
                WHERE is_open = true
                """
            ).fetchone()
            summary_row = (*row_s, 0, None, None) if row_s else None
            role_rows = [
                (*r, 0, None, None)
                for r in con.execute(
                    f"""
                    SELECT role_family, COUNT(*),
                        COUNT(*) FILTER (WHERE coalesce(remote_flag, false)),
                        COUNT(DISTINCT nullif(company_domain, ''))
                    FROM {base_jobs_table} WHERE is_open = true
                    GROUP BY role_family ORDER BY 2 DESC, 1 ASC
                    """
                ).fetchall()
            ]
            region_rows = [
                (*r, 0, None, None)
                for r in con.execute(
                    f"""
                    SELECT region, COUNT(*),
                        COUNT(*) FILTER (WHERE coalesce(remote_flag, false)),
                        COUNT(DISTINCT nullif(company_domain, ''))
                    FROM {base_jobs_table} WHERE is_open = true
                    GROUP BY region ORDER BY 2 DESC, 1 ASC
                    """
                ).fetchall()
            ]
            role_region_rows = [
                (*r, 0, None, None)
                for r in con.execute(
                    f"""
                    SELECT role_family, region, COUNT(*),
                        COUNT(*) FILTER (WHERE coalesce(remote_flag, false)),
                        COUNT(DISTINCT nullif(company_domain, ''))
                    FROM {base_jobs_table} WHERE is_open = true
                    GROUP BY role_family, region ORDER BY 1 ASC, 2 ASC
                    """
                ).fetchall()
            ]
    finally:
        con.close()

    def _masked_med(val: Any, n_sal: int) -> float | None:
        if val is None or n_sal < min_n:
            return None
        return round(float(val), 2)

    today_series = [
        {
            "metric_date": row[0],
            "role_family": row[1],
            "region": row[2],
            "open_jobs": int(row[3]),
            "remote_jobs": int(row[4]),
            "companies_count": int(row[5]),
            "n_salaries": int(row[6]),
            "disclosure_rate": round(float(row[7] or 0.0), 4),
            "median_salary_usd": _masked_med(row[8], int(row[6])),
            "median_salary_inr": _masked_med(row[9], int(row[6])),
            "remote_eligible_india_share": round(float(row[10] or 0.0), 4),
        }
        for row in mart_rows
    ]

    existing_series: list[dict[str, Any]] = []
    if pulse_path.exists():
        try:
            existing_payload = json.loads(pulse_path.read_text(encoding="utf-8"))
            existing_series = existing_payload.get("daily_series", [])
        except json.JSONDecodeError:
            existing_series = []

    run_date = run_meta["run_date"]
    merged_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in existing_series:
        if item.get("metric_date") != run_date:
            key = (item["metric_date"], item["role_family"], item["region"])
            merged_by_key[key] = item
    for item in today_series:
        key = (item["metric_date"], item["role_family"], item["region"])
        merged_by_key[key] = item

    daily_series = [merged_by_key[k] for k in sorted(merged_by_key)]

    total_open_jobs = int(summary_row[0] or 0) if summary_row else 0
    remote_jobs = int(summary_row[1] or 0) if summary_row else 0
    companies_count = int(summary_row[2] or 0) if summary_row else 0
    total_n_sal = int(summary_row[4] or 0) if summary_row else 0

    prev_totals_path = settings.state_prev_dir / "daily_totals.parquet"
    history_start_date = run_date
    if prev_totals_path.exists():
        con_hist = duckdb.connect(":memory:")
        try:
            min_row = con_hist.execute(
                f"SELECT CAST(MIN(run_date) AS VARCHAR) "
                f"FROM read_parquet('{prev_totals_path.as_posix()}')"
            ).fetchone()
            if min_row and min_row[0]:
                history_start_date = min(str(min_row[0]), run_date)
        finally:
            con_hist.close()

    pulse_payload = {
        "run_date": run_date,
        "history_start_date": history_start_date,
        "min_segment_n": min_n,
        "summary": {
            "total_open_jobs": total_open_jobs,
            "remote_jobs": remote_jobs,
            "companies_count": companies_count,
            "n_salaries": total_n_sal,
            "disclosure_rate": (
                round(total_n_sal / total_open_jobs, 4) if total_open_jobs else 0.0
            ),
            "median_salary_usd": _masked_med(summary_row[5] if summary_row else None, total_n_sal),
            "median_salary_inr": _masked_med(summary_row[6] if summary_row else None, total_n_sal),
            "by_role_family": [
                {
                    "role_family": r[0],
                    "open_jobs": int(r[1]),
                    "remote_jobs": int(r[2]),
                    "companies_count": int(r[3]),
                    "n_salaries": int(r[4]),
                    "disclosure_rate": round(int(r[4]) / int(r[1]), 4) if int(r[1]) else 0.0,
                    "median_salary_usd": _masked_med(r[5], int(r[4])),
                    "median_salary_inr": _masked_med(r[6], int(r[4])),
                }
                for r in role_rows
            ],
            "by_region": [
                {
                    "region": r[0],
                    "open_jobs": int(r[1]),
                    "remote_jobs": int(r[2]),
                    "companies_count": int(r[3]),
                    "n_salaries": int(r[4]),
                    "disclosure_rate": round(int(r[4]) / int(r[1]), 4) if int(r[1]) else 0.0,
                    "median_salary_usd": _masked_med(r[5], int(r[4])),
                    "median_salary_inr": _masked_med(r[6], int(r[4])),
                }
                for r in region_rows
            ],
            "by_role_region": [
                {
                    "role_family": r[0],
                    "region": r[1],
                    "open_jobs": int(r[2]),
                    "remote_jobs": int(r[3]),
                    "companies_count": int(r[4]),
                    "n_salaries": int(r[5]),
                    "disclosure_rate": round(int(r[5]) / int(r[2]), 4) if int(r[2]) else 0.0,
                    "median_salary_usd": _masked_med(r[6], int(r[5])),
                    "median_salary_inr": _masked_med(r[7], int(r[5])),
                }
                for r in role_region_rows
            ],
        },
        "daily_series": daily_series,
    }
    pulse_path.write_text(json.dumps(pulse_payload, indent=2), encoding="utf-8")

    active_attributions = [
        ATTRIBUTION_REQUIRED[src]
        for src in ATTRIBUTION_REQUIRED
        if run_meta.get("sources", {}).get(src, {}).get("row_count", 0) > 0
    ]

    sync_payload = {
        "run_date": run_date,
        "ingested_at": run_meta["ingested_at"],
        "history_start_date": history_start_date,
        "total_bronze_rows": run_meta["total_rows"],
        "total_open_target_jobs": total_open_jobs,
        "fx": run_meta.get("fx"),
        "registry_health": run_meta.get("registry_health"),
        "attributions": active_attributions,
        "sources": {
            name: {
                "status": info["status"],
                "row_count": info["row_count"],
                "error_count": len(info.get("errors", [])),
            }
            for name, info in run_meta["sources"].items()
        },
    }
    sync_path.write_text(json.dumps(sync_payload, indent=2), encoding="utf-8")
    return pulse_path, sync_path


def run_all(
    *,
    settings: Settings | None = None,
    registry_path: Path = Path("config/companies_registry.json"),
    public_data_dir: Path = DEFAULT_PUBLIC_DATA_DIR,
    run_date: str | None = None,
    skip_ingest: bool = False,
    sources: tuple[str, ...] = ALL_SOURCES,
    client: httpx.AsyncClient | None = None,
    fx_client: httpx.Client | None = None,
    hf_api: Any | None = None,
    run_ml_stage: bool = True,
    skip_embeddings: bool = False,
    embedding_backend: EmbeddingBackend | None = None,
) -> dict[str, Any]:
    """Run the full daily ELT + ML pipeline end-to-end."""
    cfg = settings or get_settings()
    active_date = run_date or datetime.now(tz=UTC).date().isoformat()

    pull_state(settings=cfg, hf_api=hf_api)
    if run_ml_stage:
        pull_artifacts(settings=cfg, hf_api=hf_api)

    if skip_ingest:
        meta_path = cfg.DATA_DIR / "run_meta.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"skip_ingest=True but {meta_path} not found")
        run_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        active_date = run_meta["run_date"]
    else:
        run_meta = run_ingestion(
            settings=cfg,
            registry_path=registry_path,
            sources=sources,
            run_date=active_date,
            client=client,
            fx_client=fx_client,
        )

    check_trailing_volume_guardrail(
        cfg.state_prev_dir / "daily_totals.parquet",
        active_date,
        int(run_meta.get("total_rows", 0)),
    )

    bronze_glob = f"{cfg.bronze_dir.resolve().as_posix()}/*/{active_date}/*.parquet"
    run_dbt_build(
        settings=cfg,
        bronze_glob=bronze_glob,
        run_date=active_date,
        registry_path=registry_path,
    )
    _, sync_path = export_gold_json(
        settings=cfg,
        run_meta=run_meta,
        public_data_dir=public_data_dir,
    )
    sync_payload = json.loads(sync_path.read_text(encoding="utf-8"))
    write_updated_daily_totals(
        prev_totals_path=cfg.state_prev_dir / "daily_totals.parquet",
        next_totals_path=cfg.state_next_dir / "daily_totals.parquet",
        run_date=active_date,
        total_bronze_rows=int(run_meta["total_rows"]),
        total_open_jobs=int(sync_payload["total_open_target_jobs"]),
    )
    push_state(settings=cfg, hf_api=hf_api)

    if run_ml_stage:
        ml_summary = run_ml(
            settings=cfg,
            public_data_dir=public_data_dir,
            skip_embeddings=skip_embeddings,
            embedding_backend=embedding_backend,
        )
        run_meta["ml_summary"] = ml_summary
        push_artifacts(settings=cfg, hf_api=hf_api)

    run_meta["git_archive_check"] = push_public_gold_exports(
        settings=cfg,
        public_data_dir=public_data_dir,
        hf_api=hf_api,
    )
    return run_meta


def main() -> None:
    """CLI entrypoint for full daily ELT orchestration."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    meta = run_all()
    logger.info("Pipeline completed cleanly for %s", meta["run_date"])


if __name__ == "__main__":
    main()
