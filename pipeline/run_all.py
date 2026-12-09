"""Single CLI entrypoint for the TalentPulse daily ELT pipeline.

Order of operations:
1. pull_state(): fetch previous Parquet state into data/state/prev/
2. run_ingestion(): fetch job boards -> data/bronze/<source>/<date>/*.parquet
3. dbt build: run stg_jobs -> int_job_history / int_job_descriptions -> mart_market_pulse + tests
4. export_gold(): write frontend/public/data/mart_market_pulse.json and sync_meta.json
5. push_state(): upload data/state/next/ to HF Dataset (or copy next/ -> prev/ locally)
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import httpx

from config.settings import Settings, get_settings
from pipeline.ingestion.run_ingestion import run_ingestion
from pipeline.ingestion.state_store import pull_state, push_state

logger = logging.getLogger(__name__)

DBT_PROJECT_DIR = Path("pipeline/dbt_project")
DEFAULT_PUBLIC_DATA_DIR = Path("frontend/public/data")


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

    dbt_vars = {
        "bronze_glob": bronze_glob,
        "registry_path": registry_path.resolve().as_posix(),
        "state_prev_dir": settings.state_prev_dir.resolve().as_posix(),
        "state_next_dir": settings.state_next_dir.resolve().as_posix(),
        "run_date": run_date,
    }
    env = os.environ.copy()
    env["TP_DUCKDB_PATH"] = settings.duckdb_path.resolve().as_posix()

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

    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    try:
        mart_rows = con.execute(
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

        summary_row = con.execute(
            """
            SELECT
                COUNT(*) AS total_open_jobs,
                COUNT(*) FILTER (WHERE coalesce(remote_flag, false)) AS remote_jobs,
                COUNT(DISTINCT company_domain) AS companies_count,
                CAST(MIN(first_seen_at) AS VARCHAR) AS history_start_date
            FROM int_job_history
            WHERE is_open = true
            """
        ).fetchone()

        role_rows = con.execute(
            """
            SELECT
                role_family,
                COUNT(*) AS open_jobs,
                COUNT(*) FILTER (WHERE coalesce(remote_flag, false)) AS remote_jobs
            FROM int_job_history
            WHERE is_open = true
            GROUP BY role_family
            ORDER BY open_jobs DESC, role_family ASC
            """
        ).fetchall()

        region_rows = con.execute(
            """
            SELECT
                region,
                COUNT(*) AS open_jobs,
                COUNT(*) FILTER (WHERE coalesce(remote_flag, false)) AS remote_jobs
            FROM int_job_history
            WHERE is_open = true
            GROUP BY region
            ORDER BY open_jobs DESC, region ASC
            """
        ).fetchall()
    finally:
        con.close()

    today_series = [
        {
            "metric_date": row[0],
            "role_family": row[1],
            "region": row[2],
            "open_jobs": int(row[3]),
            "remote_jobs": int(row[4]),
            "companies_count": int(row[5]),
        }
        for row in mart_rows
    ]

    # Preserve earlier dates in daily_series while replacing today's date deterministically.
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
    history_start_date = (
        summary_row[3] if summary_row and summary_row[3] else run_date
    )

    pulse_payload = {
        "run_date": run_date,
        "history_start_date": history_start_date,
        "summary": {
            "total_open_jobs": total_open_jobs,
            "remote_jobs": remote_jobs,
            "companies_count": companies_count,
            "by_role_family": [
                {
                    "role_family": r[0],
                    "open_jobs": int(r[1]),
                    "remote_jobs": int(r[2]),
                }
                for r in role_rows
            ],
            "by_region": [
                {
                    "region": r[0],
                    "open_jobs": int(r[1]),
                    "remote_jobs": int(r[2]),
                }
                for r in region_rows
            ],
        },
        "daily_series": daily_series,
    }
    pulse_path.write_text(json.dumps(pulse_payload, indent=2), encoding="utf-8")

    sync_payload = {
        "run_date": run_date,
        "ingested_at": run_meta["ingested_at"],
        "history_start_date": history_start_date,
        "total_bronze_rows": run_meta["total_rows"],
        "total_open_target_jobs": total_open_jobs,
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
    client: httpx.AsyncClient | None = None,
    hf_api: Any | None = None,
) -> dict[str, Any]:
    """Run the full Phase 1 pipeline end-to-end."""
    cfg = settings or get_settings()
    active_date = run_date or datetime.now(tz=UTC).date().isoformat()

    pull_state(settings=cfg, hf_api=hf_api)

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
            run_date=active_date,
            client=client,
        )

    if run_meta.get("total_rows", 0) == 0:
        raise RuntimeError("All ingestion sources returned 0 rows; aborting dbt & state push.")

    bronze_glob = f"{cfg.bronze_dir.resolve().as_posix()}/*/{active_date}/*.parquet"
    run_dbt_build(
        settings=cfg,
        bronze_glob=bronze_glob,
        run_date=active_date,
        registry_path=registry_path,
    )
    export_gold_json(
        settings=cfg,
        run_meta=run_meta,
        public_data_dir=public_data_dir,
    )
    push_state(settings=cfg, hf_api=hf_api)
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
