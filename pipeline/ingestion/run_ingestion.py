"""Daily Bronze ingestion runner across all 6 ATS + 3 job-board sources.

Each source runs in its own try/except block so a single upstream outage
never halts the remaining sources. Per-source counts, registry health, and
FX rate metadata are persisted to <DATA_DIR>/run_meta.json.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import dlt
import httpx

from config.settings import Settings, get_settings
from pipeline.ingestion.ats_clients import (
    SUPPORTED_ATS_SOURCES,
    BoardStatus,
    CompanyEntry,
    fetch_ats_source_detailed,
    load_companies_registry,
)
from pipeline.ingestion.board_clients import (
    BOARD_SOURCES,
    fetch_adzuna,
    fetch_arbeitnow,
    fetch_himalayas,
    fetch_hn_hiring,
    fetch_jooble,
    fetch_remotive,
)
from pipeline.ingestion.check_registry import summarize_board_health
from pipeline.ingestion.enrichment_clients import fetch_fx_rates

logger = logging.getLogger(__name__)

ALL_SOURCES: tuple[str, ...] = (*SUPPORTED_ATS_SOURCES, *BOARD_SOURCES)

BRONZE_DLT_COLUMNS: dict[str, dict[str, str]] = {
    "source": {"data_type": "text"},
    "source_job_id": {"data_type": "text"},
    "company_raw": {"data_type": "text"},
    "company_domain": {"data_type": "text"},
    "region_hint": {"data_type": "text"},
    "title_raw": {"data_type": "text"},
    "location_raw": {"data_type": "text"},
    "remote_flag": {"data_type": "bool"},
    "description_html": {"data_type": "text"},
    "salary_raw": {"data_type": "text"},
    "source_posted_at": {"data_type": "text"},
    "apply_url": {"data_type": "text"},
    "ingested_at": {"data_type": "text"},
    "content_hash": {"data_type": "text"},
}


def _write_source_parquet_via_dlt(
    source: str,
    records: list[dict[str, Any]],
    bronze_dir: Path,
    run_date: str,
    dlt_work_dir: Path,
) -> Path:
    """Write normalized Bronze records as Parquet under data/bronze/<source>/<date>/."""
    source_root = (bronze_dir / source).resolve()
    source_root.mkdir(parents=True, exist_ok=True)
    target_dir = source_root / run_date
    if target_dir.exists():
        shutil.rmtree(target_dir)

    dlt_work_dir.mkdir(parents=True, exist_ok=True)
    destination = dlt.destinations.filesystem(
        bucket_url=source_root.as_uri(),
        layout="{table_name}-{load_id}.{file_id}.{ext}",
        enable_dataset_name_normalization=False,
    )
    pipeline = dlt.pipeline(
        pipeline_name="tp",
        pipelines_dir=str(dlt_work_dir.resolve()),
        destination=destination,
        dataset_name=run_date,
    )

    @dlt.resource(name="postings", write_disposition="replace", columns=BRONZE_DLT_COLUMNS)
    def postings_resource():
        yield records

    load_info = pipeline.run(postings_resource(), loader_file_format="parquet")
    load_info.raise_on_failed_jobs()
    return target_dir


def run_ingestion(
    *,
    settings: Settings | None = None,
    registry_path: Path | str = Path("config/companies_registry.json"),
    sources: tuple[str, ...] = ALL_SOURCES,
    run_date: str | None = None,
    client: httpx.AsyncClient | None = None,
    fx_client: httpx.Client | None = None,
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> dict[str, Any]:
    """Run Bronze ingestion for all enabled sources and write data/run_meta.json."""
    cfg = settings or get_settings()
    cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)

    now_utc = datetime.now(tz=UTC)
    active_date = run_date or now_utc.date().isoformat()
    ingested_at = now_utc.isoformat()

    companies: list[CompanyEntry] = load_companies_registry(registry_path)
    dlt_work_dir = cfg.DATA_DIR / ".dlt_pipelines"

    source_stats: dict[str, dict[str, Any]] = {}
    board_statuses: list[BoardStatus] = []
    total_rows = 0

    async def _ingest_all() -> None:
        nonlocal total_rows
        for source in sources:
            try:
                records: list[dict[str, Any]] = []
                errors: list[str] = []
                skipped = False

                if source in SUPPORTED_ATS_SOURCES:
                    res = await fetch_ats_source_detailed(
                        source,
                        companies,
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                    records = res.records
                    errors = res.errors
                    board_statuses.extend(res.board_statuses)
                elif source == "himalayas":
                    records = await fetch_himalayas(
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                elif source == "remotive":
                    records = await fetch_remotive(
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                elif source == "arbeitnow":
                    records = await fetch_arbeitnow(
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                elif source == "hn_hiring":
                    records = await fetch_hn_hiring(
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                elif source == "adzuna":
                    records, skipped = await fetch_adzuna(
                        cfg,
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                elif source == "jooble":
                    records, skipped = await fetch_jooble(
                        cfg,
                        ingested_at=ingested_at,
                        client=client,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                else:
                    raise ValueError(f"Unknown source: {source}")

                parquet_dir = ""
                if records:
                    out_dir = _write_source_parquet_via_dlt(
                        source,
                        records,
                        cfg.bronze_dir,
                        active_date,
                        dlt_work_dir,
                    )
                    parquet_dir = str(out_dir)

                row_count = len(records)
                total_rows += row_count
                if skipped:
                    status = "skipped"
                elif errors:
                    status = "partial"
                else:
                    status = "ok"

                source_stats[source] = {
                    "status": status,
                    "row_count": row_count,
                    "parquet_dir": parquet_dir,
                    "errors": errors,
                }
            except Exception as exc:
                logger.exception("Ingestion failed for source %s", source)
                source_stats[source] = {
                    "status": "error",
                    "row_count": 0,
                    "parquet_dir": "",
                    "errors": [str(exc)],
                }

    asyncio.run(_ingest_all())

    fx_payload = fetch_fx_rates(
        client=fx_client,
        output_path=cfg.DATA_DIR / "fx_rates.json",
    )

    run_meta = {
        "run_date": active_date,
        "ingested_at": ingested_at,
        "total_rows": total_rows,
        "fx": {
            "source": fx_payload["source"],
            "date": fx_payload["date"],
            "inr_per_usd": fx_payload["rates"].get("INR"),
        },
        "registry_health": summarize_board_health(board_statuses),
        "sources": source_stats,
    }
    meta_path = cfg.DATA_DIR / "run_meta.json"
    meta_path.write_text(json.dumps(run_meta, indent=2), encoding="utf-8")
    return run_meta


def main() -> None:
    """CLI entrypoint for Bronze ingestion across all configured sources."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    meta = run_ingestion()
    logger.info(
        "Ingestion complete for %s: %d total rows across %d sources",
        meta["run_date"],
        meta["total_rows"],
        len(meta["sources"]),
    )


if __name__ == "__main__":
    main()
